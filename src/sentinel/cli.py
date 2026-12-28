import argparse
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(prog="sentinel")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="create the database tables")
    history = commands.add_parser("history", help="download past PyPI activity to data/history")
    history.add_argument("--since", type=datetime.fromisoformat, default=datetime(2024, 12, 1))
    commands.add_parser("load-history", help="load data/history into the database")
    commands.add_parser("reference", help="load the malicious and popular package lists")
    commands.add_parser("collect", help="watch PyPI and publish new releases to Kafka")
    commands.add_parser("sink", help="move messages from Kafka into the database")
    commands.add_parser("check", help="run the data quality checks")
    commands.add_parser("train", help="learn the risk scorecard and grade it on unseen months")
    report = commands.add_parser("report", help="check a company's package list (Excel or text)")
    report.add_argument("packages", type=Path)
    report.add_argument("-o", "--output", type=Path, default=Path("risk-report.xlsx"))
    export = commands.add_parser("export", help="write the tables that Power BI reads")
    export.add_argument("-o", "--output", type=Path, default=Path("powerbi/data"))
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    # Imported here so that each command loads only what it needs.
    if args.command == "history":
        from .history import download

        download(args.since.replace(tzinfo=UTC))
    elif args.command == "collect":
        from .collector import run

        run()
    elif args.command == "sink":
        from .db import connect, create_schema
        from .sink import run

        create_schema(connect())
        run()
    elif args.command == "check":
        from .quality import run

        sys.exit(0 if run() else 1)
    elif args.command == "train":
        from .scorecard import run

        run(test_from=datetime(2026, 1, 1, tzinfo=UTC))
    elif args.command == "report":
        from .report import run

        run(args.packages, args.output)
    elif args.command == "export":
        from .export import run

        run(args.output)
    else:
        from .db import connect, create_schema

        create_schema(connect())
        if args.command == "load-history":
            from .history import load

            load()
        elif args.command == "reference":
            from .reference import load_malicious, load_popular

            load_malicious()
            load_popular()
