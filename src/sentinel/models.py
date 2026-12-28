"""Message contracts. Everything that crosses Kafka is validated against these."""

import re
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field


def normalize(name: str) -> str:
    """PyPI's own rule (PEP 503): Foo_Bar, foo.bar and foo-bar are one project."""
    return re.sub(r"[-_.]+", "-", name).lower()


class ReleaseSnapshot(BaseModel):
    project: str = Field(min_length=1)
    name: str = Field(min_length=1)
    version: str = Field(min_length=1)
    uploaded_at: AwareDatetime
    observed_at: AwareDatetime
    source: Literal["feed", "reconcile"]
    summary: str = ""
    description_length: int = Field(default=0, ge=0)
    author_domain: str = ""
    has_homepage: bool = False
    project_urls: dict[str, str] = {}
    dependencies: list[str] = []
    owners: list[str] = []
    maintainers: list[str] = []
    organization: str = ""
    release_count: int = Field(ge=1)
    first_release_at: AwareDatetime
    previous_release_at: AwareDatetime | None = None
    file_count: int = Field(ge=1)
    total_bytes: int = Field(ge=0)
    has_sdist: bool
    has_wheel: bool
    file_sha256: list[str]
    last_serial: int = Field(ge=0)


class ProjectStatus(BaseModel):
    project: str = Field(min_length=1)
    status: Literal["quarantined", "removed"]
    observed_at: AwareDatetime
    last_serial: int = Field(ge=0)


def _email_domain(*values: str | None) -> str:
    """Keep only the domain: enough to spot throwaway mail, without storing addresses."""
    for value in values:
        match = re.search(r"@([\w.-]+\.\w+)", value or "")
        if match:
            return match.group(1).lower()
    return ""


def _upload_time(files: list[dict]) -> datetime | None:
    times = [datetime.fromisoformat(f["upload_time_iso_8601"]) for f in files]
    return min(times) if times else None


def release_times(payload: dict) -> dict[str, datetime]:
    """First upload time of every release that still has files."""
    times = {v: _upload_time(files) for v, files in payload["releases"].items()}
    return {v: t for v, t in times.items() if t}


def snapshot_from_json(
    payload: dict, version: str, observed_at: datetime, source: str
) -> ReleaseSnapshot | None:
    """Build a snapshot from PyPI's project JSON. None if that release has no files."""
    times = release_times(payload)
    if version not in times:
        return None
    info, files = payload["info"], payload["releases"][version]
    earlier = [t for t in times.values() if t < times[version]]
    ownership = payload.get("ownership") or {}
    roles = ownership.get("roles") or []
    urls = {k: v for k, v in (info.get("project_urls") or {}).items() if v}
    return ReleaseSnapshot(
        project=normalize(info["name"]),
        name=info["name"],
        version=version,
        uploaded_at=times[version],
        observed_at=observed_at,
        source=source,
        summary=info.get("summary") or "",
        description_length=len(info.get("description") or ""),
        author_domain=_email_domain(info.get("author_email"), info.get("maintainer_email")),
        has_homepage=bool(info.get("home_page") or urls),
        project_urls=urls,
        dependencies=info.get("requires_dist") or [],
        owners=[r["user"] for r in roles if r["role"] == "Owner"],
        maintainers=[r["user"] for r in roles if r["role"] == "Maintainer"],
        organization=ownership.get("organization") or "",
        release_count=len(times),
        first_release_at=min(times.values()),
        previous_release_at=max(earlier) if earlier else None,
        file_count=len(files),
        total_bytes=sum(f["size"] for f in files),
        has_sdist=any(f["packagetype"] == "sdist" for f in files),
        has_wheel=any(f["packagetype"] == "bdist_wheel" for f in files),
        file_sha256=[f["digests"]["sha256"] for f in files],
        last_serial=payload["last_serial"],
    )


_ROLE = re.compile(r"^(add|remove|accepted|invite|change) (Owner|Maintainer)\b")


def classify_action(action: str, version: str = "") -> str:
    """Turn PyPI's free-text action into a small set of event types."""
    fixed = {
        "create": "project_created",
        "new release": "release_created",
        "remove project": "project_removed",
        "remove": "release_removed" if version else "project_removed",  # wording before 2018
        "remove release": "release_removed",
        "yank release": "release_yanked",
        "unyank release": "release_unyanked",
        "project quarantined": "project_quarantined",
    }
    if action in fixed:
        return fixed[action]
    if action.startswith("add ") and " file " in action:
        return "file_added"
    if action.startswith(("update", "docupdate", "docdestroy", "add url", "remove url", "rename")):
        return "metadata_updated"
    if action.startswith("remove file"):
        return "file_removed"
    if action.startswith("revoke_invite "):
        return f"{action.split()[1].lower()}_invite_revoked"
    if match := _ROLE.match(action):
        verb = {"add": "added", "remove": "removed", "invite": "invited", "change": "changed"}
        word = match.group(1)
        return f"{match.group(2).lower()}_{verb.get(word, word)}"
    if action.startswith(("project ", "release ")):  # e.g. "release quarantine cleared"
        return action.replace(" ", "_")
    return "other"
