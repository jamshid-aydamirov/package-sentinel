from datetime import UTC, datetime, timedelta

import pytest
from openpyxl import Workbook, load_workbook

from sentinel.report import judge, read_names, write_report

NOW = datetime(2026, 12, 28, tzinfo=UTC)


def facts(**changes) -> dict:
    base = {
        "project": "demo",
        "releases": 40,
        "first_release_at": NOW - timedelta(days=2000),
        "last_release_at": NOW - timedelta(days=20),
        "days_before_last_release": 30,
        "last_owner_change_at": NOW - timedelta(days=2000),
        "is_quarantined": False,
        "is_removed": False,
        "popularity_rank": 0,
        "downloads_30d": 0,
        "is_reported_malicious": False,
        "osv_id": "",
        "band": "",
        "reasons": "",
    }
    return base | changes


@pytest.mark.parametrize(
    ("changes", "imitates", "decision"),
    [
        ({}, None, "OK"),
        ({"is_quarantined": True}, None, "BLOCK"),
        ({"is_reported_malicious": True, "osv_id": "MAL-1"}, None, "BLOCK"),
        # A popular package with one bad version must not be blocked outright.
        ({"is_reported_malicious": True, "popularity_rank": 50}, None, "REVIEW"),
        ({"is_removed": True}, None, "BLOCK"),
        ({"band": "critical"}, None, "REVIEW"),
        ({}, "requests", "REVIEW"),
        ({"popularity_rank": 9}, "requests", "OK"),
        ({"days_before_last_release": 1500}, None, "REVIEW"),
        ({"last_owner_change_at": NOW - timedelta(days=5)}, None, "WATCH"),
        ({"last_release_at": NOW - timedelta(days=1500)}, None, "WATCH"),
    ],
)
def test_decisions(changes, imitates, decision):
    assert judge("demo", facts(**changes), imitates, NOW).decision == decision


def test_unknown_name_suggests_the_real_one():
    finding = judge("reqeusts", None, "requests", NOW)
    assert finding.decision == "BLOCK" and "Did you mean requests?" in finding.reason


def test_names_are_read_from_requirements(tmp_path):
    path = tmp_path / "requirements.txt"
    path.write_text("# tools\n-r base.txt\nFlask>=2,<4\nuvicorn[standard]==0.3\n\nflask\n")
    assert read_names(path) == ["flask", "uvicorn"]


def test_names_are_read_from_excel(tmp_path):
    book = Workbook()
    for value in ("Package", "Pandas", "scikit_learn"):
        book.active.append([value, "ignored"])
    book.save(tmp_path / "list.xlsx")
    assert read_names(tmp_path / "list.xlsx") == ["pandas", "scikit-learn"]


def test_report_opens_and_lists_every_package(tmp_path):
    findings = [judge("demo", facts(), None, NOW), judge("ghost", None, None, NOW)]
    write_report(findings, tmp_path / "out.xlsx")
    sheet = load_workbook(tmp_path / "out.xlsx")["Packages"]
    assert [sheet.cell(r, 1).value for r in (2, 3)] == ["demo", "ghost"]
