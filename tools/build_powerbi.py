"""Writes the Power BI project (PBIP) as text files, so the report lives in Git like code.

Run it after changing the report here:  python tools/build_powerbi.py
It also removes the loaded data, so the report opens blank until you open
powerbi/PackageSentinel.pbip in Power BI Desktop, press Refresh and save.
"""

import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "powerbi"
MODEL = ROOT / "PackageSentinel.SemanticModel"
REPORT = ROOT / "PackageSentinel.Report"
SCHEMA = "https://developer.microsoft.com/json-schemas/fabric"
DATA_FOLDER = r"C:\package-sentinel\powerbi\data"

INK, MUTED, BLUE, RED, GREY = "#0B0B0B", "#52514E", "#2A78D6", "#D03B3B", "#B5B4AE"

TYPES = {
    "text": ("string", "type text"),
    "date": ("dateTime", "type date"),
    "int": ("int64", "Int64.Type"),
    "number": ("double", "type number"),
}
TABLES = {
    "Daily": (
        "daily",
        {
            "date": "date",
            "band": "text",
            "new_packages": "int",
            "bad_packages": "int",
            "reported_malicious": "int",
        },
    ),
    "UnseenTest": (
        "unseen_test",
        {
            "month": "date",
            "band": "text",
            "packages": "int",
            "bad_packages": "int",
            "reported_malicious": "int",
            "accounts": "int",
            "bad_accounts": "int",
        },
    ),
    "BadPackages": (
        "confirmed_bad",
        {
            "package": "text",
            "date": "date",
            "score": "int",
            "band_at_the_time": "text",
            "reasons": "text",
            "outcome": "text",
            "hours_online": "number",
            "imitates": "text",
        },
    ),
    "Scorecard": ("scorecard", {"signal": "text", "bucket_name": "text", "points": "int"}),
}
BANDS = {"critical": 1, "high": 2, "elevated": 3, "low": 4, "not in test": 5}
MEASURES = {
    "New packages": ("SUM(Daily[new_packages])", "#,0"),
    "Bad packages": ("SUM(Daily[bad_packages])", "#,0"),
    "Bad share": ("DIVIDE([Bad packages], [New packages])", "0.0%"),
    "Median hours online": ("MEDIAN(BadPackages[hours_online])", "#,0.0"),
    "Online over a day": (
        (
            "DIVIDE(CALCULATE(COUNTROWS(BadPackages), BadPackages[hours_online] >= 24), "
            "CALCULATE(COUNTROWS(BadPackages), NOT ISBLANK(BadPackages[hours_online])))"
        ),
        "0%",
    ),
    "Tested packages": ("SUM(UnseenTest[packages])", "#,0"),
    "Really bad": ("SUM(UnseenTest[bad_packages])", "#,0"),
    "Hit rate": ("DIVIDE([Really bad], [Tested packages])", "0.0%"),
    "Account hit rate": (
        "DIVIDE(SUM(UnseenTest[bad_accounts]), SUM(UnseenTest[accounts]))",
        "0.0%",
    ),
    "Share of all bad found": (
        "DIVIDE([Really bad], CALCULATE([Really bad], REMOVEFILTERS(Band)))",
        "0.0%",
    ),
    "Points": ("SUM(Scorecard[points])", "#,0"),
}


def save(path: Path, body: dict | str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = body if isinstance(body, str) else json.dumps(body, indent=2) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------- data model
def table_tmdl(name: str, source: str, columns: dict[str, str]) -> str:
    lines = [f"table {name}", ""]
    for column, kind in columns.items():
        data_type = TYPES[kind][0]
        lines += [f"\tcolumn {column}", f"\t\tdataType: {data_type}"]
        if kind == "date":
            lines.append("\t\tformatString: yyyy-mm-dd")
        lines += ["\t\tsummarizeBy: none", f"\t\tsourceColumn: {column}", ""]
    changes = ", ".join(f'{{"{c}", {TYPES[k][1]}}}' for c, k in columns.items())
    lines += [
        f"\tpartition {name} = m",
        "\t\tmode: import",
        "\t\tsource =",
        "\t\t\t\tlet",
        (
            f'\t\t\t\t\tSource = Csv.Document(File.Contents(DataFolder & "\\{source}.csv"), '
            '[Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),'
        ),
        "\t\t\t\t\tHeaders = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),",
        f'\t\t\t\t\tTyped = Table.TransformColumnTypes(Headers, {{{changes}}}, "en-US")',
        "\t\t\t\tin",
        "\t\t\t\t\tTyped",
        "",
    ]
    return "\n".join(lines)


def calculated(name: str, columns: list[tuple[str, str, str]], dax: str) -> str:
    lines = [f"table {name}", ""]
    for column, kind, extra in columns:
        lines += [f"\tcolumn {column}", f"\t\tdataType: {kind}", "\t\tsummarizeBy: none"]
        lines += [f"\t\t{extra}"] if extra else []
        lines += ["\t\tisNameInferred", f"\t\tsourceColumn: [{column}]", ""]
    lines += [f"\tpartition {name} = calculated", "\t\tmode: import", f"\t\tsource = {dax}", ""]
    return "\n".join(lines)


def build_model() -> None:
    d = MODEL / "definition"
    save(
        MODEL / "definition.pbism",
        {
            "$schema": f"{SCHEMA}/item/semanticModel/definitionProperties/1.0.0/schema.json",
            "version": "4.2",
            "settings": {},
        },
    )
    save(d / "database.tmdl", "database\n\tcompatibilityLevel: 1600\n")
    names = [*TABLES, "Calendar", "Band", "Metrics"]
    refs = "\n".join(f"ref table {n}" for n in names)
    save(
        d / "model.tmdl",
        "model Model\n\tculture: en-US\n\tdefaultPowerBIDataSourceVersion: powerBI_V3\n"
        "\tsourceQueryCulture: en-US\n\n"
        "annotation __PBI_TimeIntelligenceEnabled = 0\n\n"
        f"{refs}\n",
    )
    save(
        d / "expressions.tmdl",
        f'expression DataFolder = "{DATA_FOLDER}" meta [IsParameterQuery=true, '
        'Type="Text", IsParameterQueryRequired=true]\n',
    )
    for name, (source, columns) in TABLES.items():
        save(d / "tables" / f"{name}.tmdl", table_tmdl(name, source, columns))
    save(
        d / "tables" / "Calendar.tmdl",
        calculated(
            "Calendar",
            [
                ("Date", "dateTime", "formatString: yyyy-mm-dd"),
                ("Month", "dateTime", "formatString: mmm yyyy"),
                ("Year", "int64", ""),
            ],
            'ADDCOLUMNS(CALENDAR(DATE(2024, 12, 1), DATE(2026, 12, 31)), "Month", '
            'DATE(YEAR([Date]), MONTH([Date]), 1), "Year", YEAR([Date]))',
        ),
    )
    rows = ", ".join(f'{{"{band}", {order}}}' for band, order in BANDS.items())
    save(
        d / "tables" / "Band.tmdl",
        calculated(
            "Band",
            [("Band", "string", "sortByColumn: Order"), ("Order", "int64", "isHidden")],
            f'DATATABLE("Band", STRING, "Order", INTEGER, {{{rows}}})',
        ),
    )
    lines = ["table Metrics", ""]
    for name, (dax, pattern) in MEASURES.items():
        lines += [f"\tmeasure '{name}' = {dax}", f"\t\tformatString: {pattern}", ""]
    lines += [
        "\tcolumn Hidden",
        "\t\tdataType: string",
        "\t\tisHidden",
        "\t\tisNameInferred",
        "\t\tsourceColumn: [Hidden]",
        "",
        "\tpartition Metrics = calculated",
        "\t\tmode: import",
        '\t\tsource = ROW("Hidden", "")',
        "",
    ]
    save(d / "tables" / "Metrics.tmdl", "\n".join(lines))
    links = [
        ("Daily.date", "Calendar.Date"),
        ("UnseenTest.month", "Calendar.Date"),
        ("BadPackages.date", "Calendar.Date"),
        ("Daily.band", "Band.Band"),
        ("UnseenTest.band", "Band.Band"),
        ("BadPackages.band_at_the_time", "Band.Band"),
    ]
    save(
        d / "relationships.tmdl",
        "\n".join(
            f"relationship {a.replace('.', '_')}\n\tfromColumn: {a}\n\ttoColumn: {b}\n"
            for a, b in links
        ),
    )


# ---------------------------------------------------------------- report pages
def text(value: str) -> dict:
    return {"expr": {"Literal": {"Value": "'" + value.replace("'", "''") + "'"}}}


def raw(value: str) -> dict:
    return {"expr": {"Literal": {"Value": value}}}


def colour(value: str) -> dict:
    return {"solid": {"color": text(value)}}


def field(ref: str) -> dict:
    """'Metrics.Points' becomes a measure, anything else a column."""
    table, name = ref.split(".", 1)
    kind = "Measure" if table == "Metrics" else "Column"
    return {kind: {"Expression": {"SourceRef": {"Entity": table}}, "Property": name}}


def projection(ref: str, label: str | None = None) -> dict:
    name = ref.split(".", 1)[1]
    result = {"field": field(ref), "queryRef": ref, "nativeQueryRef": label or name}
    if label:
        result["displayName"] = label
    return result


def visual(kind: str, box: tuple, roles: dict, title: str = "", objects=None, sort=None) -> dict:
    x, y, w, h = box
    query: dict = {
        "queryState": {
            role: {
                "projections": [
                    projection(*r) if isinstance(r, tuple) else projection(r) for r in refs
                ]
            }
            for role, refs in roles.items()
        }
    }
    if sort:
        query["sortDefinition"] = {"sort": [{"field": field(sort[0]), "direction": sort[1]}]}
    frame: dict = {"title": [{"properties": {"show": raw("false")}}]}
    if title:
        frame["title"] = [
            {
                "properties": {
                    "show": raw("true"),
                    "text": text(title),
                    "fontSize": raw("12D"),
                    "bold": raw("true"),
                    "fontColor": colour(INK),
                    "titleWrap": raw("true"),
                }
            }
        ]
    return {
        "position": {"x": x, "y": y, "z": 0, "width": w, "height": h, "tabOrder": 0},
        "visual": {
            "visualType": kind,
            "query": query,
            "objects": objects or {},
            "visualContainerObjects": frame,
            "drillFilterOtherVisuals": True,
        },
    }


def words(box: tuple, runs: list[tuple[str, int, bool, str]]) -> dict:
    x, y, w, h = box
    paragraphs = [
        {
            "textRuns": [
                {
                    "value": value,
                    "textStyle": {
                        "fontSize": f"{size}pt",
                        "fontWeight": "bold" if bold else "normal",
                        "color": tone,
                    },
                }
            ]
        }
        for value, size, bold, tone in runs
    ]
    return {
        "position": {"x": x, "y": y, "z": 0, "width": w, "height": h, "tabOrder": 0},
        "visual": {
            "visualType": "textbox",
            "objects": {"general": [{"properties": {"paragraphs": paragraphs}}]},
            "drillFilterOtherVisuals": True,
        },
    }


def card(x: int, measure: str, label: str, tone: str = INK) -> dict:
    return visual(
        "card",
        (x, 104, 296, 112),
        {"Values": [(f"Metrics.{measure}", label)]},
        objects={
            "labels": [
                {
                    "properties": {
                        "color": colour(tone),
                        "fontSize": raw("30D"),
                        "labelDisplayUnits": raw("1D"),
                    }
                }
            ],
            "categoryLabels": [
                {
                    "properties": {
                        "show": raw("true"),
                        "color": colour(MUTED),
                        "fontSize": raw("11D"),
                    }
                }
            ],
        },
    )


def one_colour(tone: str) -> list:
    return [{"properties": {"fill": colour(tone)}}]


QUIET_AXES = {
    "categoryAxis": [{"properties": {"showAxisTitle": raw("false")}}],
    "valueAxis": [{"properties": {"showAxisTitle": raw("false")}}],
}
LABELS = {"labels": [{"properties": {"show": raw("true")}}]}


def pages() -> dict[str, tuple[str, list[dict]]]:
    overview = [
        words(
            (32, 20, 1216, 72),
            [
                (
                    "Dangerous Python packages: how many, and how long do they stay online?",
                    20,
                    True,
                    INK,
                ),
                (
                    "Every package first published on PyPI since December 2024. Bad means quarantined by PyPI or reported malicious to OpenSSF.",
                    11,
                    False,
                    MUTED,
                ),
            ],
        ),
        card(32, "New packages", "New packages"),
        card(339, "Bad packages", "Later found bad", RED),
        card(646, "Median hours online", "Hours online, half of them longer"),
        card(953, "Online over a day", "Stayed online over a day"),
        visual(
            "columnChart",
            (32, 232, 604, 460),
            {"Category": ["Calendar.Month"], "Y": ["Metrics.New packages"]},
            "New packages per month",
            {"dataPoint": one_colour(BLUE), **QUIET_AXES},
        ),
        visual(
            "columnChart",
            (644, 232, 604, 460),
            {"Category": ["Calendar.Month"], "Y": ["Metrics.Bad packages"]},
            "Bad packages per month: attacks come in waves",
            {"dataPoint": one_colour(RED), **QUIET_AXES},
        ),
    ]
    detection = [
        words(
            (32, 20, 1216, 72),
            [
                ("Does the risk score work on packages it has never seen?", 20, True, INK),
                (
                    "Each month of 2026 was scored by rules learned only from earlier months, 10 minutes after the first upload.",
                    11,
                    False,
                    MUTED,
                ),
            ],
        ),
        visual(
            "clusteredBarChart",
            (32, 104, 604, 280),
            {"Category": ["Band.Band"], "Y": ["Metrics.Hit rate"]},
            "Of the packages in each band, how many were really bad?",
            {"dataPoint": one_colour(RED), **QUIET_AXES, **LABELS},
            ("Band.Band", "Ascending"),
        ),
        visual(
            "clusteredBarChart",
            (32, 400, 604, 292),
            {"Category": ["Band.Band"], "Y": ["Metrics.Share of all bad found"]},
            "Of all bad packages, how many landed in each band?",
            {"dataPoint": one_colour(BLUE), **QUIET_AXES, **LABELS},
            ("Band.Band", "Ascending"),
        ),
        visual(
            "tableEx",
            (652, 104, 596, 588),
            {
                "Values": [
                    ("Scorecard.signal", "Signal"),
                    ("Scorecard.bucket_name", "Value"),
                    ("Metrics.Points", "Points"),
                ]
            },
            "What the score looks at (20 points double the odds)",
            sort=("Metrics.Points", "Descending"),
            objects={"total": [{"properties": {"totals": raw("false")}}]},  # Points don't add up.
        ),
    ]
    explorer = [
        words(
            (32, 20, 1216, 72),
            [
                ("Bad packages, one by one", 20, True, INK),
                (
                    "Only packages on the public OpenSSF malicious list are named. A quarantine or a high score is not proof.",
                    11,
                    False,
                    MUTED,
                ),
            ],
        ),
        visual(
            "slicer",
            (32, 104, 240, 200),
            {"Values": [("BadPackages.outcome", "Outcome")]},
            "Outcome",
        ),
        visual(
            "slicer",
            (32, 320, 240, 200),
            {"Values": [("Band.Band", "Band")]},
            "Band given at upload, 2026",
        ),
        visual("slicer", (32, 536, 240, 156), {"Values": [("Calendar.Year", "Year")]}, "Year"),
        visual(
            "tableEx",
            (288, 104, 960, 588),
            {
                "Values": [
                    ("BadPackages.date", "First published"),
                    ("BadPackages.package", "Package"),
                    ("BadPackages.score", "Score"),
                    ("BadPackages.outcome", "Outcome"),
                    ("BadPackages.hours_online", "Hours online"),
                    ("BadPackages.reasons", "Main reasons"),
                ]
            },
            "Newest first",
            sort=("BadPackages.date", "Descending"),
        ),
    ]
    return {
        "overview": ("Overview", overview),
        "detection": ("Detection quality", detection),
        "explorer": ("Explorer", explorer),
    }


def build_report() -> None:
    d = REPORT / "definition"
    save(
        REPORT / "definition.pbir",
        {
            "$schema": f"{SCHEMA}/item/report/definitionProperties/2.0.0/schema.json",
            "version": "4.0",
            "datasetReference": {"byPath": {"path": "../PackageSentinel.SemanticModel"}},
        },
    )
    save(
        d / "version.json",
        {
            "$schema": f"{SCHEMA}/item/report/definition/versionMetadata/1.0.0/schema.json",
            "version": "2.0.0",
        },
    )
    save(
        d / "report.json",
        {
            "$schema": f"{SCHEMA}/item/report/definition/report/1.0.0/schema.json",
            "layoutOptimization": "None",
            "themeCollection": {
                "customTheme": {
                    "name": "Sentinel.json",
                    "reportVersionAtImport": "5.59",
                    "type": "RegisteredResources",
                }
            },
            "resourcePackages": [
                {
                    "name": "RegisteredResources",
                    "type": "RegisteredResources",
                    "items": [
                        {"name": "Sentinel.json", "path": "Sentinel.json", "type": "CustomTheme"}
                    ],
                }
            ],
        },
    )
    save(
        REPORT / "StaticResources" / "RegisteredResources" / "Sentinel.json",
        {
            "name": "Sentinel",
            "dataColors": [BLUE, RED, "#1BAF7A", "#EDA100", "#4A3AA7", GREY],
            "background": "#FFFFFF",
            "foreground": INK,
            "tableAccent": BLUE,
            "textClasses": {
                "label": {"fontFace": "Segoe UI", "color": MUTED},
                "title": {"fontFace": "Segoe UI Semibold", "color": INK},
            },
        },
    )
    built = pages()
    save(
        d / "pages" / "pages.json",
        {
            "$schema": f"{SCHEMA}/item/report/definition/pagesMetadata/1.0.0/schema.json",
            "pageOrder": list(built),
            "activePageName": "overview",
        },
    )
    for name, (title, visuals) in built.items():
        save(
            d / "pages" / name / "page.json",
            {
                "$schema": f"{SCHEMA}/item/report/definition/page/1.0.0/schema.json",
                "name": name,
                "displayName": title,
                "displayOption": "FitToPage",
                "height": 720,
                "width": 1280,
            },
        )
        for number, body in enumerate(visuals, 1):
            key = f"{name}{number:02d}"
            body["position"].update(z=number, tabOrder=number)
            save(
                d / "pages" / name / "visuals" / key / "visual.json",
                {
                    "$schema": f"{SCHEMA}/item/report/definition/visualContainer/1.0.0/schema.json",
                    "name": key,
                    **body,
                },
            )


def main() -> None:
    for folder in (MODEL, REPORT):
        shutil.rmtree(folder, ignore_errors=True)
    build_model()
    build_report()
    save(
        ROOT / "PackageSentinel.pbip",
        {
            "$schema": f"{SCHEMA}/pbip/pbipProperties/1.0.0/schema.json",
            "version": "1.0",
            "artifacts": [{"report": {"path": "PackageSentinel.Report"}}],
            "settings": {"enableAutoRecovery": True},
        },
    )
    print(f"Wrote {ROOT / 'PackageSentinel.pbip'}")
    print("It has no data yet: open it in Power BI Desktop, press Refresh, then save.")


if __name__ == "__main__":
    main()
