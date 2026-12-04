"""Runs one source end to end: list → fetch → normalize → send, saving progress as it goes."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date

from .base import SkipItem, SourceAdapter
from .client import AppClient
from .state import StateStore

log = logging.getLogger(__name__)


@dataclass
class RunReport:
    source: str
    since: date
    found: int = 0
    already_done: int = 0
    new: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0
    failed: int = 0
    dry_run: bool = False
    errors: list[str] = field(default_factory=list)
    skips: list[str] = field(default_factory=list)

    def summary(self) -> str:
        if self.dry_run:
            return (f"{self.source} (dry run) since {self.since}: {self.found} found, "
                    f"{self.already_done} already done, {self.skipped} would be skipped, "
                    f"{self.failed} failed")
        return (f"{self.source} since {self.since}: {self.found} found, {self.new} new, "
                f"{self.updated} updated, {self.unchanged} unchanged, {self.already_done} already done, "
                f"{self.skipped} skipped, {self.failed} failed")


def run_source(
    adapter: SourceAdapter,
    app: AppClient | None,
    store: StateStore,
    since: date,
    limit: int | None = None,
    dry_run: bool = False,
) -> RunReport:
    """Process items published on or after `since`.

    Progress (the watermark) only moves forward while every item so far has succeeded, so a
    failed item is retried on the next run. Items after a failure are still processed; the app
    reports them as unchanged next time.
    """
    if not dry_run and app is None:
        raise ValueError("an AppClient is required unless dry_run is set")

    state = store.load(adapter.name)
    report = RunReport(source=adapter.name, since=since, dry_run=dry_run)
    blocked = False  # set after the first failure, freezing the watermark

    for item in adapter.list_updates(since):
        if limit is not None and report.found >= limit:
            break
        report.found += 1
        label = f"{item.external_id} ({item.published}) {item.title[:70]}"

        if state.already_done(item.published, item.external_id):
            report.already_done += 1
            continue

        try:
            raw = adapter.fetch(item)
            document = adapter.normalize(item, raw)
            if dry_run:
                log.info("[dry run] %s: %s characters", label, f"{len(document.text):,}")
            else:
                result = app.send(document)
                setattr(report, result.status, getattr(report, result.status) + 1)
                log.info("%s: %s (v%s%s)", label, result.status, result.version,
                         f", {result.chunk_count} chunks" if result.chunk_count else "")
        except SkipItem as reason:
            report.skipped += 1
            report.skips.append(f"{label}: {reason}")
            log.info("Skipped %s: %s", label, reason)
        except Exception as error:  # noqa: BLE001
            # One bad item (network error, app rejection, robots.txt refusal, invalid data)
            # must not stop the rest of the run; it is reported and retried next time.
            report.failed += 1
            report.errors.append(f"{label}: {error}")
            log.error("Failed %s: %s", label, error)
            blocked = True
            continue

        if not blocked and not dry_run:
            state.advance(item.published, item.external_id)
            store.save(adapter.name, state)

    return report
