"""Watches PyPI and publishes every new release to Kafka.

Two sources work together:
  feed       every minute, the 100 newest releases. Fast, but it can miss some
             when we are offline or when a burst pushes releases off the list.
  reconcile  every hour, the full project index compared with our last copy.
             Slower, but it finds everything the feed missed, plus removals.

Our copy of the index is replaced only after Kafka has stored every message, so
a crash at any point repeats some work but never skips any. A long catch-up also notes
its progress, so a restart continues from there instead of starting over.
"""

import gzip
import json
import logging
import time
from collections import deque
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .bus import Publisher, ensure_topics
from .config import settings
from .models import ProjectStatus, normalize, release_times, snapshot_from_json
from .pypi import PyPI

log = logging.getLogger(__name__)

REMEMBER = 50_000
# PyPI serves the index from a cache that can lag, so look back further than our last copy.
# Releases found twice are merged in the database.
OVERLAP = timedelta(hours=24)
CHECKPOINT = 200  # projects between two progress notes


def save_index(path: Path, taken_at: datetime, projects: dict[str, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(path, "wt", encoding="utf-8", compresslevel=3) as file:
        json.dump({"taken_at": taken_at.isoformat(), "projects": projects}, file)


def read_index(path: Path) -> tuple[datetime, dict[str, int]]:
    with gzip.open(path, "rt", encoding="utf-8") as file:
        body = json.load(file)
    return datetime.fromisoformat(body["taken_at"]), body["projects"]


def changed_projects(before: dict[str, int], after: dict[str, int]) -> list[str]:
    """Projects that are new, changed or gone between two copies of the index."""
    changed = [name for name, serial in after.items() if serial > before.get(name, -1)]
    return changed + [name for name in before if name not in after]


class Collector:
    def __init__(self, pypi: PyPI, publisher: Publisher, state_path: Path) -> None:
        self.pypi = pypi
        self.publisher = publisher
        self.state_path = state_path
        # The index lists nearly a million projects, so it stays on disk between runs.
        self.next_path = state_path.with_name("next-" + state_path.name)
        self.progress_path = state_path.with_name("progress.txt")
        self.reconciling = False
        self.done: list[str] = []
        self.listed: dict[str, int] = {}
        self.cutoff = datetime.now(UTC)
        self.pending: deque[tuple[str, int]] = deque()
        self._sent: dict[tuple[str, str], None] = {}

    def _publish_release(self, payload: dict, version: str, source: str) -> bool:
        key = (normalize(payload["info"]["name"]), version)
        if key in self._sent:
            return False
        snapshot = snapshot_from_json(payload, version, datetime.now(UTC), source)
        if snapshot is None:
            return False  # PyPI's cache has not caught up; a later pass will find it.
        self.publisher.send(settings.topic_releases, snapshot.project, snapshot)
        self._sent[key] = None
        if len(self._sent) > REMEMBER:
            del self._sent[next(iter(self._sent))]
        return True

    def poll_feed(self) -> int:
        sent = 0
        for item in self.pypi.recent_releases():
            if (normalize(item.name), item.version) in self._sent:
                continue
            if payload := self.pypi.project(item.name):
                sent += self._publish_release(payload, item.version, "feed")
        self.publisher.flush()
        return sent

    def start_reconcile(self) -> None:
        taken_at = datetime.now(UTC)
        projects = self.pypi.index()
        save_index(self.next_path, taken_at, projects)
        self.reconciling = True
        if not self.state_path.exists():
            log.info("First run: saved an index of %s projects as the baseline", len(projects))
            return
        since, before = read_index(self.state_path)
        self.cutoff = since - OVERLAP
        changed = changed_projects(before, projects)
        self.listed = {name: projects.get(name, 0) for name in changed}
        finished = self._read_progress()
        self.pending.extend(
            (name, before.get(name, 0))
            for name in changed
            if f"{name} {self.listed[name]}" not in finished
        )
        log.info(
            "Reconcile: %s projects changed since %s, %s still to check",
            len(changed),
            since,
            len(self.pending),
        )

    def _read_progress(self) -> set[str]:
        """What an interrupted catch-up already covered, as "name serial" lines."""
        if not self.progress_path.exists():
            return set()
        return set(self.progress_path.read_text("utf-8").splitlines())

    def _save_progress(self) -> None:
        self.publisher.flush()  # Note the work only after Kafka has it.
        with self.progress_path.open("a", encoding="utf-8") as file:
            file.writelines(line + "\n" for line in self.done)
        self.done.clear()

    def reconcile_one(self) -> None:
        name, known_serial = self.pending.popleft()
        self._check_project(name, known_serial)
        self.done.append(f"{name} {self.listed[name]}")
        if len(self.done) >= CHECKPOINT:
            self._save_progress()

    def _check_project(self, name: str, known_serial: int) -> None:
        payload = self.pypi.project(name)
        if payload is None:
            status, serial = self.pypi.project_status(name)
            if status in ("quarantined", "removed"):
                message = ProjectStatus(
                    project=normalize(name),
                    status=status,
                    observed_at=datetime.now(UTC),
                    last_serial=serial or known_serial,
                )
                self.publisher.send(settings.topic_status, message.project, message)
            return
        for version, uploaded_at in release_times(payload).items():
            if uploaded_at >= self.cutoff:
                self._publish_release(payload, version, "reconcile")

    def finish_reconcile(self) -> None:
        self.publisher.flush()
        self.next_path.replace(self.state_path)
        self.progress_path.unlink(missing_ok=True)
        self.done.clear()
        self.reconciling = False
        log.info("Reconcile finished")

    def run(self) -> None:
        next_feed = next_reconcile = 0.0
        while True:
            now = time.monotonic()
            if now >= next_feed:  # The feed always goes first, even during a long catch-up.
                next_feed = now + settings.feed_interval_s
                log.info("Feed: %s new releases", self.poll_feed())
            elif self.pending:
                self.reconcile_one()
            elif self.reconciling:
                self.finish_reconcile()
            elif now >= next_reconcile:
                next_reconcile = now + settings.reconcile_interval_s
                self.start_reconcile()
            else:
                time.sleep(min(next_feed, next_reconcile) - now)


def run() -> None:
    ensure_topics()
    Collector(PyPI(), Publisher(), settings.data_dir / "state" / "index.json.gz").run()
