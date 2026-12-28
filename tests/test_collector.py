from datetime import UTC, datetime, timedelta

import pytest

from sentinel import collector as module
from sentinel.collector import Collector, changed_projects, read_index, save_index
from sentinel.pypi import FeedItem

NOW = datetime.now(UTC)


def project(name: str, **versions: datetime) -> dict:
    file = {"size": 1, "packagetype": "sdist", "digests": {"sha256": "x"}}
    return {
        "info": {"name": name},
        "last_serial": 1,
        "releases": {
            v.replace("v", ""): [{**file, "upload_time_iso_8601": t.isoformat()}]
            for v, t in versions.items()
        },
    }


class FakePyPI:
    def __init__(self):
        self.feed, self.projects, self.listing, self.statuses = [], {}, {}, {}

    def recent_releases(self):
        return self.feed

    def project(self, name):
        return self.projects.get(name)

    def project_status(self, name):
        return self.statuses.get(name, ("removed", 0))

    def index(self):
        return self.listing


class FakePublisher:
    def __init__(self):
        self.sent, self.broken = [], False

    def send(self, topic, key, value):
        self.sent.append(value)

    def flush(self):
        if self.broken:
            raise RuntimeError("Kafka is down")


@pytest.fixture
def collector(tmp_path):
    path = tmp_path / "index.json.gz"
    save_index(path, NOW - timedelta(hours=5), {"old": 1, "gone": 1})
    return Collector(FakePyPI(), FakePublisher(), path)


def reconcile(collector):
    collector.start_reconcile()
    while collector.pending:
        collector.reconcile_one()
    collector.finish_reconcile()


def test_changed_projects_finds_new_changed_and_gone():
    before = {"same": 1, "changed": 1, "gone": 1}
    after = {"same": 1, "changed": 2, "new": 3}
    assert changed_projects(before, after) == ["changed", "new", "gone"]


def test_feed_sends_each_release_once(collector):
    collector.pypi.feed = [FeedItem("demo", "1", NOW)]
    collector.pypi.projects["demo"] = project("demo", v1=NOW)
    assert collector.poll_feed() == 1
    assert collector.poll_feed() == 0


def test_feed_retries_a_release_the_cache_does_not_show_yet(collector):
    collector.pypi.feed = [FeedItem("demo", "2", NOW)]
    collector.pypi.projects["demo"] = project("demo", v1=NOW)
    assert collector.poll_feed() == 0
    collector.pypi.projects["demo"] = project("demo", v1=NOW, v2=NOW)
    assert collector.poll_feed() == 1


def test_reconcile_recovers_releases_missed_while_offline(collector):
    collector.pypi.listing = {"old": 2, "gone": 1}
    collector.pypi.projects["old"] = project(
        "old", v1=NOW - timedelta(days=9), v2=NOW - timedelta(hours=3), v3=NOW - timedelta(hours=1)
    )
    reconcile(collector)
    assert [m.version for m in collector.publisher.sent] == ["2", "3"]


def test_reconcile_reports_a_quarantined_project(collector):
    collector.pypi.listing = {"old": 1}
    collector.pypi.statuses["gone"] = ("quarantined", 9)
    reconcile(collector)
    assert [(m.project, m.status) for m in collector.publisher.sent] == [("gone", "quarantined")]


def test_crash_before_kafka_confirms_keeps_the_old_index(collector):
    collector.pypi.listing = {"old": 2, "gone": 1}
    collector.pypi.projects["old"] = project("old", v2=NOW)
    collector.publisher.broken = True
    with pytest.raises(RuntimeError):
        reconcile(collector)
    assert read_index(collector.state_path)[1] == {"old": 1, "gone": 1}


def test_reconcile_finds_a_release_older_than_a_stale_index(collector):
    """The saved index was 5 hours old, but its cached contents were older still."""
    collector.pypi.listing = {"old": 2, "gone": 1}
    collector.pypi.projects["old"] = project("old", v2=NOW - timedelta(hours=7))
    collector.pypi.projects["gone"] = project("gone")
    reconcile(collector)
    assert [m.version for m in collector.publisher.sent] == ["2"]


def test_restart_continues_a_long_catch_up(collector, monkeypatch):
    monkeypatch.setattr(module, "CHECKPOINT", 1)
    collector.pypi.listing = {"old": 1, "gone": 1, "a": 5, "b": 6, "c": 7}
    collector.start_reconcile()
    collector.reconcile_one()
    collector.reconcile_one()

    restarted = Collector(collector.pypi, FakePublisher(), collector.state_path)
    collector.pypi.listing["a"] = 9  # changed again while we were down, so check it again
    restarted.start_reconcile()
    assert [name for name, _ in restarted.pending] == ["a", "c"]
    while restarted.pending:
        restarted.reconcile_one()
    restarted.finish_reconcile()
    assert not restarted.progress_path.exists()


def test_progress_is_not_noted_when_kafka_is_down(collector, monkeypatch):
    monkeypatch.setattr(module, "CHECKPOINT", 1)
    collector.pypi.listing = {"old": 1, "gone": 1, "a": 5}
    collector.publisher.broken = True
    collector.start_reconcile()
    with pytest.raises(RuntimeError):
        collector.reconcile_one()
    assert not collector.progress_path.exists()
