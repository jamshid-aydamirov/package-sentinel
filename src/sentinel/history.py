"""One-time load of PyPI's public activity log.

PyPI asks new projects not to depend on this API for ongoing work, so it is used
only to fetch the past. The live stream uses the recommended feeds instead.
Each batch is saved as a Parquet file first, so the database can be rebuilt
from disk without asking PyPI again.
"""

import logging
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from .config import settings
from .db import connect
from .models import classify_action, normalize
from .pypi import PyPI

log = logging.getLogger(__name__)

BATCH = 50_000
SCHEMA = pa.schema(
    [
        ("serial", pa.uint64()),
        ("project", pa.string()),
        ("name", pa.string()),
        ("version", pa.string()),
        ("event_at", pa.timestamp("s", tz="UTC")),
        ("detail", pa.string()),
    ]
)


def to_table(events: list[list]) -> pa.Table:
    rows = [
        {
            "serial": serial,
            "project": normalize(name),
            "name": name,
            "version": version or "",
            "event_at": datetime.fromtimestamp(ts, UTC),
            "detail": action,
        }
        for name, version, ts, action, serial in events
    ]
    return pa.Table.from_pylist(rows, schema=SCHEMA)


def with_event_type(table: pa.Table) -> pa.Table:
    """Classified on load, not on download, so a better rule needs no new download."""
    kinds = [
        classify_action(detail, version)
        for detail, version in zip(
            table["detail"].to_pylist(), table["version"].to_pylist(), strict=True
        )
    ]
    return table.append_column("event_type", pa.array(kinds, pa.string()))


def find_serial(pypi: PyPI, since: datetime, last: int) -> int:
    """Binary search for a serial just before `since`."""
    low, high = 0, last
    if since.year < 2007:  # The log starts in 2007.
        return 0
    while high - low > BATCH:
        middle = (low + high) // 2
        events = pypi.events_since(middle)
        if events and events[0][2] < since.timestamp():
            low = middle
        else:
            high = middle
    return low


def _batch_path(folder: Path, start: int, end: int) -> Path:
    return folder / f"events_{start:010d}_{end:010d}.parquet"


def _range(path: Path) -> tuple[int, int]:
    _, start, end = path.stem.split("_")
    return int(start), int(end)


def gaps(done: list[tuple[int, int]], first: int, last: int) -> list[tuple[int, int]]:
    """Serial ranges between `first` and `last` that no saved batch covers."""
    missing, cursor = [], first
    for start, end in sorted(done):
        if start > cursor:
            missing.append((cursor, start))
        cursor = max(cursor, end)
    if cursor < last:
        missing.append((cursor, last))
    return missing


def download(since: datetime) -> None:
    """Save what is missing since a date. Safe to stop, restart or extend further back."""
    folder = settings.data_dir / "history"
    folder.mkdir(parents=True, exist_ok=True)
    pypi = PyPI(requests_per_second=0.5)
    last = pypi.last_serial()
    done = [_range(path) for path in folder.glob("events_*.parquet")]
    for first, stop in gaps(done, find_serial(pypi, since, last), last):
        log.info("Downloading history from serial %s to %s", first, stop)
        cursor = first
        while cursor < stop:
            events = [e for e in pypi.events_since(cursor) if e[4] <= stop]
            # A full window can be empty when PyPI skipped that many serials.
            end = max((e[4] for e in events), default=min(cursor + BATCH, stop))
            path = _batch_path(folder, cursor, end)
            # Write under a temporary name so that a crash never leaves a half-written batch.
            partial = path.with_suffix(".partial")
            pq.write_table(to_table(events), partial, compression="zstd")
            partial.replace(path)
            cursor = end
            log.info("%s events, %.1f%% done", len(events), 100 * (end - first) / (stop - first))


def load() -> int:
    """Load every saved batch that the database does not have yet."""
    db = connect()
    loaded = {r[0] for r in db.query("SELECT from_serial FROM ops.history_batches").result_rows}
    total = 0
    for path in sorted((settings.data_dir / "history").glob("events_*.parquet")):
        start, end = _range(path)
        if start in loaded:
            continue
        table = with_event_type(pq.read_table(path))
        if table.num_rows:
            db.insert_arrow("raw.pypi_events", table)
        db.insert(
            "ops.history_batches",
            [[start, end, table.num_rows]],
            column_names=["from_serial", "to_serial", "rows"],
        )
        total += table.num_rows
    log.info("Loaded %s events", total)
    return total
