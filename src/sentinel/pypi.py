"""A polite PyPI client. It reads metadata only and never downloads a package file."""

import logging
import time
import xmlrpc.client
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import NamedTuple

import httpx
from defusedxml import ElementTree
from defusedxml.xmlrpc import monkey_patch

from .config import settings

monkey_patch()
log = logging.getLogger(__name__)

BASE = "https://pypi.org"
INDEX_JSON = "application/vnd.pypi.simple.v1+json"


class FeedItem(NamedTuple):
    name: str
    version: str
    published_at: datetime


class PyPI:
    def __init__(self, requests_per_second: float = settings.requests_per_second) -> None:
        self._http = httpx.Client(
            headers={"User-Agent": settings.user_agent}, timeout=120, follow_redirects=True
        )
        self._gap = 1 / requests_per_second
        self._next_at = 0.0

    def _request(self, method: str, url: str, **kwargs) -> httpx.Response:
        """Send one request, spaced out, retrying temporary failures with growing waits."""
        for attempt in range(6):
            time.sleep(max(0.0, self._next_at - time.monotonic()))
            self._next_at = time.monotonic() + self._gap
            try:
                response = self._http.request(method, url, **kwargs)
                if response.status_code not in (429, 500, 502, 503, 504):
                    return response
                reason = f"HTTP {response.status_code}"
            except httpx.TransportError as error:
                reason = repr(error)
            wait = 2**attempt * 2
            log.warning("%s failed (%s); retrying in %ss", url, reason, wait)
            time.sleep(wait)
        raise RuntimeError(f"PyPI did not answer after 6 attempts: {url}")

    def recent_releases(self) -> list[FeedItem]:
        response = self._request("GET", f"{BASE}/rss/updates.xml")
        response.raise_for_status()
        items = []
        for item in ElementTree.fromstring(response.content).iter("item"):
            name, _, version = item.findtext("title").rpartition(" ")
            items.append(FeedItem(name, version, parsedate_to_datetime(item.findtext("pubDate"))))
        return items

    def project(self, name: str) -> dict | None:
        response = self._request("GET", f"{BASE}/pypi/{name}/json")
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.json()

    def project_status(self, name: str) -> tuple[str, int]:
        """Why a project has no details: (status, last serial)."""
        response = self._request("GET", f"{BASE}/simple/{name}/", headers={"Accept": INDEX_JSON})
        if response.status_code == 404:
            return "removed", 0
        response.raise_for_status()
        body = response.json()
        status = (body.get("project-status") or {}).get("status", "active")
        return status, body["meta"]["_last-serial"]

    def index(self) -> dict[str, int]:
        """Every project and the serial of its latest change."""
        response = self._request("GET", f"{BASE}/simple/", headers={"Accept": INDEX_JSON})
        response.raise_for_status()
        return {p["name"]: p["_last-serial"] for p in response.json()["projects"]}

    def _rpc(self, method: str, *args):
        body = xmlrpc.client.dumps(args, method).encode()
        response = self._request(
            "POST", f"{BASE}/pypi", content=body, headers={"Content-Type": "text/xml"}
        )
        response.raise_for_status()
        return xmlrpc.client.loads(response.content)[0][0]

    def last_serial(self) -> int:
        return self._rpc("changelog_last_serial")

    def events_since(self, serial: int) -> list[list]:
        """Up to 50,000 [name, version, timestamp, action, serial] rows after `serial`."""
        return self._rpc("changelog_since_serial", serial)
