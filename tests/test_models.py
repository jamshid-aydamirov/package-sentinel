from datetime import UTC, datetime

import pytest

from sentinel.models import classify_action, normalize, snapshot_from_json

NOW = datetime(2026, 12, 28, tzinfo=UTC)


def make_file(when: str, kind: str = "sdist") -> dict:
    return {
        "upload_time_iso_8601": when,
        "size": 100,
        "packagetype": kind,
        "digests": {"sha256": "abc"},
    }


@pytest.fixture
def payload() -> dict:
    return {
        "info": {
            "name": "Demo_Pkg",
            "summary": None,
            "description": "hello",
            "author_email": "Someone <a.person@Example.com>",
            "project_urls": None,
            "requires_dist": ["httpx"],
        },
        "last_serial": 7,
        "ownership": {"organization": None, "roles": [{"role": "Owner", "user": "someone"}]},
        "releases": {
            "1.0": [make_file("2020-01-01T00:00:00Z")],
            "1.1": [],
            "2.0": [
                make_file("2026-12-27T00:00:05Z", "bdist_wheel"),
                make_file("2026-12-27T00:00:00Z"),
            ],
        },
    }


@pytest.mark.parametrize("name", ["Foo_Bar", "foo.bar", "foo--bar", "FOO-BAR"])
def test_spellings_of_one_project_match(name):
    assert normalize(name) == "foo-bar"


@pytest.mark.parametrize(
    ("action", "expected"),
    [
        ("create", "project_created"),
        ("new release", "release_created"),
        ("add source file x-1.0.tar.gz", "file_added"),
        ("add cp38.cp39 file x-1.0.whl", "file_added"),
        ("remove file x-1.0.tar.gz", "file_removed"),
        ("add Owner alice", "owner_added"),
        ("accepted Maintainer bob", "maintainer_accepted"),
        ("remove Owner carol", "owner_removed"),
        ("revoke_invite Owner dave", "owner_invite_revoked"),
        ("release quarantine cleared", "release_quarantine_cleared"),
        ("project quarantined", "project_quarantined"),
        ("update classifiers", "metadata_updated"),
        ("remove url http://example.com/x.tar.gz", "metadata_updated"),
        ("something PyPI invents later", "other"),
    ],
)
def test_actions_are_classified(action, expected):
    assert classify_action(action) == expected


def test_old_wording_of_remove_depends_on_the_version():
    assert classify_action("remove", "1.0") == "release_removed"
    assert classify_action("remove") == "project_removed"


def test_snapshot_describes_the_release(payload):
    snapshot = snapshot_from_json(payload, "2.0", NOW, "feed")
    assert snapshot.project == "demo-pkg"
    assert snapshot.uploaded_at == datetime(2026, 12, 27, tzinfo=UTC)  # earliest file
    assert snapshot.previous_release_at == datetime(2020, 1, 1, tzinfo=UTC)
    assert snapshot.release_count == 2  # 1.1 has no files
    assert (snapshot.has_sdist, snapshot.has_wheel) == (True, True)
    assert snapshot.owners == ["someone"]


def test_email_address_is_not_kept(payload):
    snapshot = snapshot_from_json(payload, "2.0", NOW, "feed")
    assert snapshot.author_domain == "example.com"
    assert "a.person" not in snapshot.model_dump_json()


def test_release_without_files_gives_nothing(payload):
    assert snapshot_from_json(payload, "1.1", NOW, "feed") is None
    assert snapshot_from_json(payload, "9.9", NOW, "feed") is None
