"""Checks a company's own package list and writes an Excel risk report."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .db import connect
from .models import normalize

NAME = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)")

FACTS = """
SELECT * FROM (
  SELECT project, releases, first_release_at, last_release_at, days_before_last_release,
         last_owner_change_at, is_quarantined, is_removed, popularity_rank, downloads_30d,
         is_reported_malicious, osv_id, all_versions_malicious
  FROM marts.dim_project WHERE project IN {names:Array(String)}
) AS d
LEFT JOIN (
  SELECT project, argMax(band, created_serial) AS band, argMax(score, created_serial) AS score,
         argMax(reasons, created_serial) AS reasons
  FROM marts.fct_package_risk WHERE project IN {names:Array(String)} GROUP BY project
) AS r ON d.project = r.project
"""

LOOKALIKES = """
SELECT n.name, argMin(p.project, p.rank), min(p.rank)
FROM (SELECT arrayJoin({names:Array(String)}) AS name) AS n
CROSS JOIN (SELECT project, rank, squashed FROM staging.stg_popular WHERE rank <= 5000) AS p
WHERE n.name != p.project AND length(p.squashed) >= 5
  AND damerauLevenshteinDistance(replaceAll(n.name, '-', ''), p.squashed) <= 1
GROUP BY n.name
"""


@dataclass
class Finding:
    package: str
    decision: str
    reason: str
    facts: dict


def read_names(path: Path) -> list[str]:
    """Read package names from Excel (first column) or a requirements.txt style file."""
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        sheet = load_workbook(path, read_only=True).active
        cells = [str(row[0]) for row in sheet.iter_rows(values_only=True) if row and row[0]]
        if cells and cells[0].strip().lower() in ("package", "packages", "name", "paket"):
            cells = cells[1:]
    else:
        lines = path.read_text("utf-8").splitlines()
        cells = [line for line in lines if not line.lstrip().startswith(("#", "-"))]
    found = [match.group(1) for cell in cells if (match := NAME.match(cell))]
    return list(dict.fromkeys(normalize(name) for name in found))


def judge(package: str, facts: dict | None, imitates: str | None, now: datetime) -> Finding:
    """The most serious reason wins."""
    popular = bool(facts and facts["popularity_rank"])
    if facts and facts["is_quarantined"]:
        return Finding(package, "BLOCK", "Quarantined by PyPI", facts)
    if facts and facts["is_reported_malicious"] and not popular:
        return Finding(package, "BLOCK", f"Reported as malicious ({facts['osv_id']})", facts)
    if facts is None or facts["is_removed"]:
        reason = (
            "Not on PyPI at the last refresh. Anybody could register this name and publish to it"
        )
        if imitates:
            reason += f". Did you mean {imitates}?"
        return Finding(package, "BLOCK", reason, facts or {})
    if facts["is_reported_malicious"]:
        reason = f"Some versions were malicious ({facts['osv_id']}). Check your version"
        return Finding(package, "REVIEW", reason, facts)
    if facts["band"] in ("critical", "high"):
        return Finding(package, "REVIEW", f"High risk score: {facts['reasons']}", facts)
    if imitates and not popular:
        return Finding(package, "REVIEW", f"Name is one typing mistake from {imitates}", facts)
    recent = (now - facts["last_release_at"]).days <= 90
    if facts["days_before_last_release"] >= 730 and recent:
        years = facts["days_before_last_release"] / 365
        return Finding(package, "REVIEW", f"New release after {years:.1f} years of silence", facts)
    if (now - facts["last_owner_change_at"]).days <= 90 and (
        now - facts["first_release_at"]
    ).days > 365:
        return Finding(package, "WATCH", "Its owners changed in the last 90 days", facts)
    if (now - facts["last_release_at"]).days > 1095:
        return Finding(package, "WATCH", "No release for more than 3 years", facts)
    return Finding(package, "OK", "No warning signs in public records", facts)


def check(names: list[str]) -> list[Finding]:
    db = connect()
    result = db.query(FACTS, parameters={"names": names})
    columns = [c.removeprefix("d.").removeprefix("r.") for c in result.column_names]
    facts: dict[str, dict] = {}
    for row in result.result_rows:
        record: dict = {}
        for column, value in zip(columns, row, strict=True):
            record.setdefault(column, value)  # the second "project" column is a join key
        facts[record["project"]] = record
    lookalikes = {r[0]: r[1] for r in db.query(LOOKALIKES, parameters={"names": names}).result_rows}
    now = datetime.now(UTC)
    findings = [judge(n, facts.get(n), lookalikes.get(n), now) for n in names]
    order = ["BLOCK", "REVIEW", "WATCH", "OK"]
    return sorted(findings, key=lambda f: (order.index(f.decision), f.package))


COLOURS = {"BLOCK": "F8D7DA", "REVIEW": "FFE8CC", "WATCH": "FFF6CC", "OK": "DDF3E0"}
MEANING = {
    "BLOCK": "Do not install. Remove it if it is already installed.",
    "REVIEW": "A person should look before the next install or upgrade.",
    "WATCH": "Fine today, but keep an eye on it.",
    "OK": "Nothing unusual in public records. This is not a guarantee.",
}
COLUMNS = [
    ("Package", 28),
    ("Decision", 12),
    ("Reason", 74),
    ("Popularity rank", 12),
    ("Downloads, 30 days", 16),
    ("Releases", 11),
    ("First release", 14),
    ("Latest release", 14),
    ("PyPI page", 46),
]


def write_report(findings: list[Finding], output: Path) -> None:
    book = Workbook()
    summary, details = book.active, book.create_sheet("Packages")
    summary.title = "Summary"
    head = Font(bold=True, color="FFFFFF")
    dark = PatternFill("solid", fgColor="1F3A5F")

    details.append([title for title, _ in COLUMNS])
    for finding in findings:
        facts = finding.facts
        day = {k: facts[k].date() for k in ("first_release_at", "last_release_at") if k in facts}
        details.append(
            [
                finding.package,
                finding.decision,
                finding.reason,
                facts.get("popularity_rank") or None,
                facts.get("downloads_30d") or None,
                facts.get("releases"),
                day.get("first_release_at"),
                day.get("last_release_at"),
                f"https://pypi.org/project/{finding.package}/" if facts else None,
            ]
        )
    for index, (_, width) in enumerate(COLUMNS, 1):
        details.column_dimensions[get_column_letter(index)].width = width
        details.cell(1, index).font = head
        details.cell(1, index).fill = dark
        details.cell(1, index).alignment = Alignment(wrap_text=True, vertical="center")
    last = len(findings) + 1
    for row in details.iter_rows(min_row=2, max_row=last):
        row[2].alignment = Alignment(wrap_text=True, vertical="top")
        row[3].number_format = row[4].number_format = row[5].number_format = "#,##0"
        row[6].number_format = row[7].number_format = "yyyy-mm-dd"
    details.freeze_panes = "B2"
    details.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{last}"

    summary["A1"] = "Package risk report"
    summary["A1"].font = Font(bold=True, size=16)
    summary["A2"] = f"Checked {datetime.now(UTC):%Y-%m-%d %H:%M} UTC against public PyPI records"
    summary.append([])
    summary.append(["Decision", "Packages", "What to do"])
    for cell in summary[4]:
        cell.font, cell.fill = head, dark
    for decision, meaning in MEANING.items():
        row = summary.max_row + 1
        summary.append([decision, f"=COUNTIF(Packages!B2:B{last},A{row})", meaning])
        summary.cell(row, 1).fill = PatternFill("solid", fgColor=COLOURS[decision])
    summary.append(["Total", "=SUM(B5:B8)", None])
    summary.cell(9, 1).font = summary.cell(9, 2).font = Font(bold=True)
    for column, width in {"A": 14, "B": 12, "C": 66}.items():
        summary.column_dimensions[column].width = width
    for decision, colour in COLOURS.items():
        details.conditional_formatting.add(
            f"B2:B{last}",
            CellIsRule(
                operator="equal",
                formula=[f'"{decision}"'],
                fill=PatternFill("solid", bgColor=colour, fgColor=colour),
            ),
        )
    book.save(output)


def run(packages: Path, output: Path) -> None:
    findings = check(read_names(packages))
    write_report(findings, output)
    for finding in findings:
        print(f"{finding.decision:<7} {finding.package:<28} {finding.reason}")
    print(f"\nSaved {output}")
