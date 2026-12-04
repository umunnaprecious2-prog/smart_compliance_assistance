"""Command line: python -m ingestion run --source us_federal_register"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, timedelta

from .adapters import ADAPTERS
from .client import AppClient
from .config import load_settings
from .http import PoliteClient
from .pipeline import run_source
from .state import StateStore


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("use the format YYYY-MM-DD") from error


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m ingestion", description="Regulation ingestion pipeline")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("sources", help="list available sources")

    run = commands.add_parser("run", help="collect new regulations from a source")
    run.add_argument("--source", required=True, choices=sorted(ADAPTERS))
    run.add_argument("--since", type=_parse_date,
                     help="start date (default: last saved progress, or the lookback window on a first run)")
    run.add_argument("--limit", type=int, help="process at most this many items")
    run.add_argument("--dry-run", action="store_true",
                     help="download and normalize, but do not send anything or save progress")
    run.add_argument("-v", "--verbose", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "sources":
        for name, adapter in sorted(ADAPTERS.items()):
            print(f"{name:24} {adapter.jurisdiction:6} {adapter.description}")
        return 0

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )
    if not args.verbose:
        logging.getLogger("httpx").setLevel(logging.WARNING)

    settings = load_settings()
    store = StateStore(settings.state_dir)
    state = store.load(args.source)
    since = args.since or state.last_published or date.today() - timedelta(days=settings.lookback_days)

    with PoliteClient() as http:
        adapter = ADAPTERS[args.source](http)
        if args.dry_run:
            report = run_source(adapter, None, store, since, args.limit, dry_run=True)
        else:
            with AppClient(settings.api_url, settings.admin_key) as app:
                report = run_source(adapter, app, store, since, args.limit)

    print(report.summary())
    for skip in report.skips:
        print(f"  skipped: {skip}")
    for error in report.errors:
        print(f"  error:   {error}")
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
