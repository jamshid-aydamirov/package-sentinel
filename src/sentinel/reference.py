"""Loads the two reference lists: known malicious packages and popular packages."""

import json
import logging
import tarfile
import tempfile
from datetime import date, datetime

import httpx

from .config import settings
from .db import connect
from .models import normalize

log = logging.getLogger(__name__)

MALICIOUS = "https://codeload.github.com/ossf/malicious-packages/tar.gz/refs/heads/main"
POPULAR = (
    "https://raw.githubusercontent.com/hugovk/top-pypi-packages/main/top-pypi-packages.min.json"
)
HEADERS = {"User-Agent": settings.user_agent}


def parse_report(report: dict) -> list[list]:
    """One OSV report becomes one row per affected PyPI project."""
    extra = report.get("database_specific") or {}
    sources = sorted({o["source"] for o in extra.get("malicious-packages-origins") or []})
    rows = []
    for affected in report["affected"]:
        if affected["package"]["ecosystem"] != "PyPI":
            continue
        events = [e for r in affected.get("ranges") or [] for e in r["events"]]
        rows.append(
            [
                normalize(affected["package"]["name"]),
                report["id"],
                datetime.fromisoformat(report.get("published") or report["modified"]),
                datetime.fromisoformat(report["modified"]),
                any(e.get("introduced") == "0" for e in events),
                affected.get("versions") or [],
                sources,
                report.get("summary") or "",
            ]
        )
    return rows


def load_malicious() -> int:
    rows = []
    with tempfile.TemporaryFile() as file:
        with httpx.stream("GET", MALICIOUS, headers=HEADERS, timeout=300) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                file.write(chunk)
        file.seek(0)
        # Read straight from the archive; nothing is unpacked to disk.
        with tarfile.open(fileobj=file) as archive:
            for member in archive:
                if "/osv/malicious/pypi/" in member.name and member.name.endswith(".json"):
                    rows += parse_report(json.load(archive.extractfile(member)))
    columns = "project osv_id published_at modified_at all_versions versions sources summary"
    connect().insert("raw.malicious_packages", rows, column_names=columns.split())
    log.info("Loaded %s malicious package reports", len(rows))
    return len(rows)


def load_popular() -> int:
    response = httpx.get(POPULAR, headers=HEADERS, timeout=60)
    response.raise_for_status()
    body = response.json()
    day = date.fromisoformat(body["last_update"][:10])
    rows = [
        [day, rank, normalize(r["project"]), r["download_count"]]
        for rank, r in enumerate(body["rows"], 1)
    ]
    connect().insert(
        "raw.popular_packages",
        rows,
        column_names=["snapshot_date", "rank", "project", "downloads_30d"],
    )
    log.info("Loaded %s popular packages from %s", len(rows), day)
    return len(rows)
