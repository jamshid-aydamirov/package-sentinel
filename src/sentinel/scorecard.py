"""Learns the points that dbt uses to score packages, and grades them honestly.

The scorecard is a logistic regression over named buckets, like a credit score:
every 20 points doubles the odds that a package turns out bad. SQL adds up the
points, so anybody can see why a package was flagged.

Grading is "walk-forward". For each month, the scorecard learns only from what
was publicly known before that month began, and is then tested on that month.
"""

import logging
import math
from dataclasses import dataclass
from datetime import UTC, datetime

import numpy as np
from scipy.sparse import csr_matrix
from sklearn.linear_model import LogisticRegression

from .db import connect

log = logging.getLogger(__name__)

POINTS_TO_DOUBLE_ODDS = 20
FACTOR = POINTS_TO_DOUBLE_ODDS / math.log(2)
# Share of new packages each band should contain. Fixed on training data only.
BANDS = {"critical": 0.005, "high": 0.02, "elevated": 0.10}

QUERY = """
SELECT s.project, s.created_serial, s.owner, s.created_at, s.signals, l.known_bad_at
FROM intermediate.int_signals AS s
INNER JOIN intermediate.int_labels AS l
  ON s.project = l.project AND s.created_serial = l.created_serial
ORDER BY s.created_serial
"""


@dataclass
class Packages:
    keys: list[tuple[str, int]]
    owners: np.ndarray
    created: np.ndarray
    known_bad: np.ndarray  # infinity when never found bad
    matrix: csr_matrix
    buckets: list[str]


def fetch() -> Packages:
    rows = connect().query(QUERY).result_rows
    index: dict[str, int] = {}
    columns = [index.setdefault(b, len(index)) for r in rows for b in r[4]]
    width = len(rows[0][4])
    matrix = csr_matrix(
        (np.ones(len(columns)), columns, np.arange(0, len(columns) + 1, width)),
        shape=(len(rows), len(index)),
    )
    return Packages(
        keys=[(r[0], r[1]) for r in rows],
        owners=np.array([r[2] or f"organisation:{r[0]}" for r in rows]),
        created=np.array([r[3].timestamp() for r in rows]),
        known_bad=np.array([r[5].timestamp() if r[5] else np.inf for r in rows]),
        matrix=matrix,
        buckets=list(index),
    )


def owner_weights(owners: np.ndarray) -> np.ndarray:
    """An account that uploads 700 packages counts as one lesson, not 700."""
    _, inverse, counts = np.unique(owners, return_inverse=True, return_counts=True)
    return 1 / counts[inverse]


def learn(data: Packages, as_of: float) -> tuple[np.ndarray, dict[str, int]]:
    """Points per bucket and band limits, using only what was public at `as_of`."""
    seen = data.created < as_of
    bad = data.known_bad[seen] < as_of
    model = LogisticRegression(max_iter=500)
    model.fit(data.matrix[seen], bad, sample_weight=owner_weights(data.owners[seen]))
    points = model.coef_[0] * FACTOR
    # Within each signal the average package gets 0, so points read as "more or less than usual".
    usage = np.asarray(data.matrix[seen].sum(axis=0)).ravel()
    signals = np.array([b.split(":")[0] for b in data.buckets])
    for signal in np.unique(signals):
        members = signals == signal
        points[members] -= np.average(points[members], weights=usage[members] + 1e-9)
    points = np.where(usage > 0, np.rint(points), 0)
    scores = data.matrix[seen] @ points
    limits = {band: int(np.quantile(scores, 1 - share)) + 1 for band, share in BANDS.items()}
    return points, limits


def month_starts(first: datetime, last: datetime) -> list[datetime]:
    months, current = [], first
    while current <= last:
        months.append(current)
        current = current.replace(
            year=current.year + current.month // 12, month=current.month % 12 + 1
        )
    return months


def walk_forward(data: Packages, first: datetime) -> list[list]:
    """Score every package from `first` onward with the scorecard of its own month."""
    now = datetime.fromtimestamp(data.created.max(), UTC)
    starts = month_starts(first, now)
    results = []
    for start, end in zip(starts, [*starts[1:], None], strict=True):
        points, limits = learn(data, start.timestamp())
        chosen = data.created >= start.timestamp()
        if end:
            chosen &= data.created < end.timestamp()
        scores = data.matrix[chosen] @ points
        for position, score in zip(np.flatnonzero(chosen), scores, strict=True):
            band = next((b for b, limit in limits.items() if score >= limit), "low")
            results.append([*data.keys[position], start.date(), int(score), band])
        log.info("%s: scored %s packages", start.strftime("%Y-%m"), len(scores))
    return results


def replace_table(name: str, columns: dict[str, str], order: str, rows: list[list]) -> None:
    """Fill a new table first and swap it in, so readers never see a half-written one."""
    db = connect()
    fields = ", ".join(f"{column} {kind}" for column, kind in columns.items())
    db.command("CREATE DATABASE IF NOT EXISTS ml")
    for table in (name, f"{name}_next"):
        create = "CREATE OR REPLACE TABLE" if table != name else "CREATE TABLE IF NOT EXISTS"
        db.command(f"{create} ml.{table} ({fields}) ENGINE = MergeTree ORDER BY ({order})")
    db.insert(f"ml.{name}_next", rows, column_names=list(columns))
    db.command(f"EXCHANGE TABLES ml.{name} AND ml.{name}_next")
    db.command(f"DROP TABLE ml.{name}_next")


def run(test_from: datetime) -> None:
    data = fetch()
    replace_table(
        "walk_forward",
        {
            "project": "String",
            "created_serial": "UInt64",
            "trained_until": "Date",
            "score": "Int32",
            "band": "LowCardinality(String)",
        },
        "project, created_serial",
        walk_forward(data, test_from),
    )
    points, limits = learn(data, datetime.now(UTC).timestamp())
    replace_table(
        "scorecard",
        {"bucket": "String", "points": "Int32"},
        "bucket",
        [[bucket, int(p)] for bucket, p in zip(data.buckets, points, strict=True)],
    )
    replace_table(
        "bands",
        {"band": "String", "min_score": "Int32"},
        "band",
        [[band, limit] for band, limit in limits.items()],
    )
    log.info("Learned points for %s buckets. Limits: %s", len(data.buckets), limits)
