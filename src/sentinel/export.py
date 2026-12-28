"""Writes the small tables that Power BI reads.

Only packages on the public OpenSSF malicious list are written by name. A quarantine or a
high score is not proof, so quarantined packages keep their date and hours, but not their name.
"""

import csv
import logging
from pathlib import Path

from .db import connect

log = logging.getLogger(__name__)

TABLES = {
    "daily": """
        SELECT toDate(r.created_at) AS date, r.band AS band, count() AS new_packages,
               sum(r.is_bad) AS bad_packages, sum(r.is_reported_malicious) AS reported_malicious
        FROM marts.fct_package_risk AS r GROUP BY date, band ORDER BY date, band""",
    "unseen_test": """
        SELECT month, band, packages, bad_packages, reported_malicious, accounts, bad_accounts
        FROM marts.fct_detection_quality ORDER BY month, band""",
    "confirmed_bad": """
        SELECT if(r.is_reported_malicious, r.project, '(name withheld)') AS package,
               toDate(r.created_at) AS date, r.score AS score,
               if(w.band = '', 'not in test', w.band) AS band_at_the_time,
               if(r.is_reported_malicious, r.reasons, '') AS reasons,
               if(r.is_reported_malicious, 'Reported malicious', 'Quarantined by PyPI') AS outcome,
               round(dateDiff('second', l.first_release_at, r.taken_down_at) / 3600, 2) AS hours_online,
               if(r.is_reported_malicious, r.imitates, '') AS imitates
        FROM marts.fct_package_risk AS r
        INNER JOIN intermediate.int_launches AS l
          ON r.project = l.project AND r.created_serial = l.created_serial
        LEFT JOIN ml.walk_forward AS w
          ON r.project = w.project AND r.created_serial = w.created_serial
        WHERE r.is_bad ORDER BY date, package, hours_online, score""",
    "scorecard": """
        SELECT splitByChar(':', bucket)[1] AS signal, splitByChar(':', bucket)[2] AS bucket_name, points
        FROM ml.scorecard ORDER BY points DESC""",
}


def run(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    db = connect()
    for name, sql in TABLES.items():
        result = db.query(sql)
        with (folder / f"{name}.csv").open("w", newline="", encoding="utf-8") as file:
            writer = csv.writer(file)
            writer.writerow(result.column_names)
            writer.writerows(result.result_rows)
        log.info("%s.csv: %s rows", name, len(result.result_rows))
