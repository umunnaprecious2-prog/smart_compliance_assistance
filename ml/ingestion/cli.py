"""Command line.

  python -m ingestion sources                         list sources
  python -m ingestion run --source us_federal_register
  python -m ingestion run-all                         every source, as the daily schedule does
  python -m ingestion status                          recent runs from the app's run log
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date, timedelta

from .adapters import ADAPTERS
from .client import AppClient, AppError
from .config import Settings, load_settings
from .http import PoliteClient
from .pipeline import RunReport, run_source
from .state import StateStore

log = logging.getLogger("ingestion")


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("use the format YYYY-MM-DD") from error


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m ingestion", description="Regulation ingestion pipeline")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("sources", help="list available sources")

    run = commands.add_parser("run", help="collect new or changed regulations from one source")
    run.add_argument("--source", required=True, choices=sorted(ADAPTERS))
    run.add_argument("--since", type=_parse_date,
                     help="stream sources: start date (default: saved progress, or the lookback window)")
    run.add_argument("--limit", type=int, help="process at most this many items")
    run.add_argument("--dry-run", action="store_true",
                     help="download and normalize, but do not send anything or save progress")
    run.add_argument("--force", action="store_true",
                     help="ignore saved progress and re-check everything (the app still skips unchanged text)")
    run.add_argument("-v", "--verbose", action="store_true")

    run_all = commands.add_parser("run-all", help="run every source, one after another")
    run_all.add_argument("-v", "--verbose", action="store_true")

    status = commands.add_parser("status", help="show recent runs from the app's run log")
    status.add_argument("--limit", type=int, default=12)
    return parser


def _configure_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
    )
    if not verbose:
        logging.getLogger("httpx").setLevel(logging.WARNING)


def _print_report(report: RunReport) -> None:
    print(report.summary())
    for skip in report.skips:
        print(f"  skipped: {skip}")
    for error in report.errors:
        print(f"  error:   {error}")


def _run_one(name: str, settings: Settings, http: PoliteClient, app: AppClient | None,
             since: date | None = None, limit: int | None = None,
             dry_run: bool = False, force: bool = False) -> RunReport:
    store = StateStore(settings.state_dir)
    state = store.load(name)
    start = since or state.last_published or date.today() - timedelta(days=settings.lookback_days)
    adapter = ADAPTERS[name](http)
    try:
        report = run_source(adapter, app, store, start, limit, dry_run=dry_run, force=force)
    except Exception as error:  # noqa: BLE001 - e.g. the source's listing itself is unreachable
        log.error("%s: run stopped: %s", name, error)
        report = RunReport(source=name, since=start, dry_run=dry_run, catalog=adapter.tracking == "catalog")
        report.failed += 1
        report.errors.append(f"run stopped: {error}")

    # Record the run in the app's log, so unattended failures are visible there too.
    if app is not None and not dry_run:
        try:
            app.record_run(report.to_api_payload())
        except AppError as error:
            log.warning("Could not record the run in the app: %s", error)
    return report


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "sources":
        for name, adapter in sorted(ADAPTERS.items()):
            print(f"{name:22} {adapter.jurisdiction:4} {adapter.tracking:8} {adapter.description}")
        return 0

    settings = load_settings()

    if args.command == "status":
        with AppClient(settings.api_url, settings.admin_key) as app:
            try:
                runs = app.recent_runs(args.limit)
            except AppError as error:
                print(f"Could not read the run log: {error}")
                return 1
        if not runs:
            print("No runs recorded yet.")
        for run in runs:
            print(f"{run['startedAt'][:16].replace('T', ' ')} UTC  {run['source']:20} "
                  f"found {run['found']:3}  new {run['new']:3}  updated {run['updated']:3}  "
                  f"skipped {run['skipped']:3}  failed {run['failed']:3}")
        return 0

    _configure_logging(args.verbose)

    if args.command == "run" and args.dry_run:
        with PoliteClient() as http:
            report = _run_one(args.source, settings, http, None, args.since, args.limit, dry_run=True)
        _print_report(report)
        return 1 if report.failed else 0

    with PoliteClient() as http, AppClient(settings.api_url, settings.admin_key) as app:
        if not app.is_up():
            print(f"The app is not reachable at {settings.api_url}. Start it with 'npm start' and try again.")
            return 2

        if args.command == "run":
            report = _run_one(args.source, settings, http, app, args.since, args.limit, force=args.force)
            _print_report(report)
            return 1 if report.failed else 0

        # run-all
        failed = 0
        for name in sorted(ADAPTERS):
            log.info("=== %s ===", name)
            report = _run_one(name, settings, http, app)
            _print_report(report)
            failed += report.failed
        print(f"All sources finished: {failed} failure(s).")
        return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
