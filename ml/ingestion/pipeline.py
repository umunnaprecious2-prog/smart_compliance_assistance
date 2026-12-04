"""Runs one source end to end: list → fetch → normalize → send, saving progress as it goes."""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone

from .base import SkipItem, SourceAdapter, UpdateItem
from .client import AppClient
from .state import SourceState, StateStore

log = logging.getLogger(__name__)


@dataclass
class RunReport:
    source: str
    since: date
    started_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    finished_at: datetime | None = None
    found: int = 0
    already_done: int = 0
    new: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0
    failed: int = 0
    dry_run: bool = False
    catalog: bool = False
    errors: list[str] = field(default_factory=list)
    skips: list[str] = field(default_factory=list)

    def summary(self) -> str:
        scope = "" if self.catalog else f" since {self.since}"
        if self.dry_run:
            return (f"{self.source} (dry run){scope}: {self.found} found, "
                    f"{self.already_done} already done, {self.skipped} would be skipped, "
                    f"{self.failed} failed")
        return (f"{self.source}{scope}: {self.found} found, {self.new} new, "
                f"{self.updated} updated, {self.unchanged} unchanged, {self.already_done} already done, "
                f"{self.skipped} skipped, {self.failed} failed")

    def to_api_payload(self) -> dict:
        data = asdict(self)
        return {
            "source": self.source,
            "since": self.since.isoformat(),
            "startedAt": self.started_at.isoformat(),
            "finishedAt": (self.finished_at or datetime.now(timezone.utc)).isoformat(),
            **{key: data[key] for key in ("found", "new", "updated", "unchanged", "skipped", "failed")},
            "alreadyDone": self.already_done,
            "errors": self.errors,
            "skips": self.skips,
        }


def _is_done(adapter: SourceAdapter, state: SourceState, item: UpdateItem) -> bool:
    if adapter.tracking == "catalog":
        return state.mark_matches(item.external_id, item.mark)
    return item.published is not None and state.already_done(item.published, item.external_id)


def run_source(
    adapter: SourceAdapter,
    app: AppClient | None,
    store: StateStore,
    since: date,
    limit: int | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> RunReport:
    """Process the source's items.

    Stream sources: progress only moves forward while every item so far has succeeded, so a
    failed item is retried on the next run. Items after a failure are still processed; the app
    reports them as unchanged next time.

    Catalog sources: each document's mark is saved when it is processed without error, so only
    failed or changed documents are handled on the next run.

    force: ignore saved progress and re-check everything (the app still skips unchanged text).
    """
    if not dry_run and app is None:
        raise ValueError("an AppClient is required unless dry_run is set")

    state = store.load(adapter.name)
    report = RunReport(source=adapter.name, since=since, dry_run=dry_run, catalog=adapter.tracking == "catalog")
    blocked = False  # stream sources: set after the first failure, freezing progress

    for item in adapter.list_updates(since):
        if limit is not None and report.found >= limit:
            break
        report.found += 1
        when = f" ({item.published})" if item.published else ""
        label = f"{item.external_id}{when} {item.title[:70]}"

        if not force and _is_done(adapter, state, item):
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

        if dry_run:
            continue
        if adapter.tracking == "catalog":
            state.set_mark(item.external_id, item.mark)
            store.save(adapter.name, state)
        elif not blocked and item.published is not None:
            state.advance(item.published, item.external_id)
            store.save(adapter.name, state)

    report.finished_at = datetime.now(timezone.utc)
    return report
