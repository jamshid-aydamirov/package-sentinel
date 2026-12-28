from datetime import UTC, datetime

import numpy as np
from scipy.sparse import csr_matrix

from sentinel.scorecard import Packages, learn, month_starts, owner_weights


def make(count: int, bad_known_at: float) -> Packages:
    """Half the packages carry a suspicious bucket, and most of those are bad."""
    suspicious = np.arange(count) % 2 == 1
    matrix = csr_matrix(np.column_stack([~suspicious, suspicious]).astype(float))
    bad = suspicious & (np.arange(count) % 10 != 1)
    return Packages(
        keys=[(f"p{i}", i) for i in range(count)],
        owners=np.array([f"o{i}" for i in range(count)]),
        created=np.arange(count, dtype=float),
        known_bad=np.where(bad, bad_known_at, np.inf),
        matrix=matrix,
        buckets=["files:both", "files:source only"],
    )


def test_suspicious_bucket_gets_more_points():
    points, limits = learn(make(400, bad_known_at=450), as_of=500)
    assert points[1] > 0 > points[0]
    assert limits["critical"] >= limits["high"] >= limits["elevated"]


def test_packages_found_bad_later_do_not_teach():
    """One early case is needed to train at all; the rest only become known at 600."""
    data = make(400, bad_known_at=600)
    data.known_bad[0] = 10
    points, _ = learn(data, as_of=500)
    assert points[1] <= 0


def test_mass_uploader_counts_once():
    weights = owner_weights(np.array(["bulk"] * 100 + ["single"]))
    assert np.isclose(weights[:100].sum(), 1)
    assert weights[100] == 1


def test_months_cross_the_year_end():
    months = month_starts(datetime(2025, 11, 1, tzinfo=UTC), datetime(2026, 1, 9, tzinfo=UTC))
    assert [m.month for m in months] == [11, 12, 1]
