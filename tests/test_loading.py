import json

from sentinel.config import settings
from sentinel.history import gaps, to_table, with_event_type
from sentinel.quality import Check
from sentinel.reference import parse_report
from sentinel.sink import sort_messages


class FakeMessage:
    def __init__(self, topic: str, value: bytes):
        self._topic, self._value = topic, value

    def topic(self):
        return self._topic

    def value(self):
        return self._value

    def partition(self):
        return 0

    def offset(self):
        return 5


def test_bad_message_is_set_aside_with_its_reason():
    good = {
        "project": "x",
        "status": "removed",
        "observed_at": "2026-01-01T00:00:00Z",
        "last_serial": 1,
    }
    rows, rejected = sort_messages(
        [
            FakeMessage(settings.topic_status, json.dumps(good).encode()),
            FakeMessage(settings.topic_status, b"{broken"),
        ]
    )
    assert len(rows["raw.project_status"]) == 1
    letter = json.loads(rejected[0])
    assert letter["original"] == "{broken" and letter["offset"] == 5 and letter["reason"]


def test_history_rows_are_typed():
    table = with_event_type(to_table([["Foo_Bar", None, 1798332864, "create", 42]]))
    row = table.to_pylist()[0]
    assert (row["project"], row["version"], row["event_type"]) == ("foo-bar", "", "project_created")
    assert row["event_at"].isoformat() == "2026-12-27T00:54:24+00:00"


def test_report_without_optional_fields():
    report = {
        "id": "MAL-1",
        "modified": "2025-03-28T13:05:11Z",
        "database_specific": None,
        "affected": [
            {
                "package": {"ecosystem": "PyPI", "name": "Bad.Pkg"},
                "ranges": [{"events": [{"introduced": "0"}]}],
            },
            {"package": {"ecosystem": "npm", "name": "other"}},
        ],
    }
    [row] = parse_report(report)
    assert row[0] == "bad-pkg" and row[4] is True


def test_check_limits():
    assert Check("x", "", maximum=0).passes(0)
    assert not Check("x", "", maximum=0).passes(1)
    assert not Check("x", "", minimum=1, maximum=5).passes(float("nan"))


def test_gaps_finds_what_is_missing_before_between_and_after():
    assert gaps([(30, 40), (10, 20)], 0, 50) == [(0, 10), (20, 30), (40, 50)]
    assert gaps([(0, 50)], 0, 50) == []
