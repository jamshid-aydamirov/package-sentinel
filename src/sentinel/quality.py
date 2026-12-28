"""Data quality checks. Each one is a query that returns a number and the limit it must meet."""

from dataclasses import dataclass
from datetime import UTC, datetime

from .db import connect


@dataclass(frozen=True)
class Check:
    name: str
    sql: str
    minimum: float | None = None
    maximum: float | None = None

    def passes(self, value: float) -> bool:
        # NaN (no data) fails both comparisons, which is what we want.
        above = self.minimum is None or value >= self.minimum
        below = self.maximum is None or value <= self.maximum
        return above and below

    @property
    def expectation(self) -> str:
        parts = []
        if self.minimum is not None:
            parts.append(f">= {self.minimum:g}")
        if self.maximum is not None:
            parts.append(f"<= {self.maximum:g}")
        return " and ".join(parts)


CHECKS = [
    Check(
        "history: holes between batches",
        """SELECT countIf(from_serial != previous) FROM (
             SELECT from_serial, lagInFrame(to_serial, 1, from_serial)
               OVER (ORDER BY from_serial ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS previous
             FROM ops.history_batches FINAL)""",
        maximum=0,
    ),
    Check(
        "history: rows missing after load",
        """SELECT abs((SELECT toInt64(sum(rows)) FROM ops.history_batches FINAL)
                    - (SELECT toInt64(count()) FROM raw.pypi_events FINAL))""",
        maximum=0,
    ),
    Check(
        "history: duplicate serials",
        "SELECT count() - groupBitmap(serial) FROM raw.pypi_events FINAL",
        maximum=0,
    ),
    Check(
        "history: % of events not understood",
        "SELECT 100 * countIf(event_type = 'other') / count() FROM raw.pypi_events",
        maximum=0.5,
    ),
    Check(
        "live: minutes since last release arrived",
        "SELECT dateDiff('second', max(observed_at), now64(3)) / 60 FROM raw.release_snapshots",
        maximum=15,
    ),
    Check(
        "live: median seconds from upload to capture",
        """SELECT quantileExact(0.5)(dateDiff('second', uploaded_at, observed_at))
           FROM raw.release_snapshots FINAL
           WHERE source = 'feed' AND observed_at > now() - INTERVAL 1 DAY""",
        maximum=300,
    ),
    Check(
        "live: releases dated in the future",
        "SELECT countIf(uploaded_at > observed_at + INTERVAL 5 MINUTE) FROM raw.release_snapshots",
        maximum=0,
    ),
    Check(
        "reference: malicious packages known",
        "SELECT uniqExact(project) FROM raw.malicious_packages",
        minimum=10_000,
    ),
    Check(
        "reference: popular packages listed",
        "SELECT uniqExact(project) FROM raw.popular_packages",
        minimum=10_000,
    ),
]


def run() -> bool:
    db = connect()
    run_at = datetime.now(UTC)
    results = []
    for check in CHECKS:
        value = float(db.query(check.sql).result_rows[0][0])
        results.append([run_at, check.name, check.passes(value), value, check.expectation])
        mark = "PASS" if results[-1][2] else "FAIL"
        print(f"{mark}  {check.name:<46} {value:>12,.2f}   expected {check.expectation}")
    columns = ["run_at", "check_name", "passed", "observed", "expectation"]
    db.insert("ops.quality_results", results, column_names=columns)
    return all(r[2] for r in results)
