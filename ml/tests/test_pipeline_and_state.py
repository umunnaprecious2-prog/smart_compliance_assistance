from datetime import date

import pytest

from ingestion.base import SkipItem, SourceAdapter, UpdateItem
from ingestion.client import AppError, IngestResult
from ingestion.models import RegulationDocument
from ingestion.pipeline import run_source
from ingestion.state import SourceState, StateStore


class FakeAdapter(SourceAdapter):
    name = "fake_source"
    jurisdiction = "US"

    def __init__(self, items, skip_ids=(), broken_ids=()):
        self.items = items
        self.skip_ids = set(skip_ids)
        self.broken_ids = set(broken_ids)
        self.fetched = []

    def list_updates(self, since):
        return iter([i for i in self.items if i.published >= since])

    def fetch(self, item):
        self.fetched.append(item.external_id)
        if item.external_id in self.broken_ids:
            raise ConnectionError("network down")
        return f"text of {item.external_id}"

    def normalize(self, item, raw):
        if item.external_id in self.skip_ids:
            raise SkipItem("too large")
        return RegulationDocument(
            source=self.name, external_id=item.external_id, title=item.title, text=raw,
            jurisdiction="US", source_url=f"https://example.gov/{item.external_id}",
            published_at=item.published,
        )


class FakeApp:
    def __init__(self, statuses=None, failing_ids=()):
        self.statuses = statuses or {}
        self.failing_ids = set(failing_ids)
        self.sent = []

    def send(self, document):
        self.sent.append(document.external_id)
        if document.external_id in self.failing_ids:
            raise AppError("app returned 502: Embedding failed")
        return IngestResult(self.statuses.get(document.external_id, "new"), 1, 1, 3)


def item(external_id, day):
    return UpdateItem(external_id=external_id, published=date(2026, 11, day), title=f"Rule {external_id}")


ITEMS = [item("A", 1), item("B", 2), item("C", 2), item("D", 3)]


def test_counts_each_outcome(tmp_path):
    store = StateStore(tmp_path)
    app = FakeApp(statuses={"B": "updated", "C": "unchanged"})

    report = run_source(FakeAdapter(ITEMS, skip_ids={"D"}), app, store, date(2026, 11, 1))

    assert (report.found, report.new, report.updated, report.unchanged, report.skipped, report.failed) == (4, 1, 1, 1, 1, 0)
    assert app.sent == ["A", "B", "C"]


def test_second_run_does_not_redownload(tmp_path):
    store = StateStore(tmp_path)
    run_source(FakeAdapter(ITEMS), FakeApp(), store, date(2026, 11, 1))

    adapter = FakeAdapter(ITEMS)
    state = store.load("fake_source")
    report = run_source(adapter, FakeApp(), store, state.last_published)

    assert state.last_published == date(2026, 11, 3)
    assert report.already_done == 1  # D, published on the watermark date
    assert adapter.fetched == []


def test_failure_freezes_progress_so_the_item_is_retried(tmp_path):
    store = StateStore(tmp_path)
    app = FakeApp(failing_ids={"B"})

    report = run_source(FakeAdapter(ITEMS), app, store, date(2026, 11, 1))

    # Items after the failure are still sent, but progress stops at A.
    assert report.failed == 1 and app.sent == ["A", "B", "C", "D"]
    state = store.load("fake_source")
    assert state.last_published == date(2026, 11, 1) and state.seen_on_last_date == {"A"}

    retry_adapter = FakeAdapter(ITEMS)
    run_source(retry_adapter, FakeApp(), store, state.last_published)
    assert retry_adapter.fetched == ["B", "C", "D"]


def test_fetch_errors_are_reported_not_raised(tmp_path):
    report = run_source(FakeAdapter(ITEMS, broken_ids={"A"}), FakeApp(), StateStore(tmp_path), date(2026, 11, 1))

    assert report.failed == 1 and "network down" in report.errors[0]
    assert report.new == 3


def test_dry_run_sends_and_saves_nothing(tmp_path):
    store = StateStore(tmp_path)

    report = run_source(FakeAdapter(ITEMS), None, store, date(2026, 11, 1), dry_run=True)

    assert report.found == 4 and report.new == 0
    assert store.load("fake_source").last_published is None


def test_limit_stops_early(tmp_path):
    app = FakeApp()
    report = run_source(FakeAdapter(ITEMS), app, StateStore(tmp_path), date(2026, 11, 1), limit=2)

    assert report.found == 2 and app.sent == ["A", "B"]


def test_requires_app_unless_dry_run(tmp_path):
    with pytest.raises(ValueError):
        run_source(FakeAdapter(ITEMS), None, StateStore(tmp_path), date(2026, 11, 1))


class FakeCatalogAdapter(FakeAdapter):
    name = "fake_catalog"
    tracking = "catalog"

    def __init__(self, marks, **kwargs):
        items = [UpdateItem(external_id=i, title=f"Law {i}", mark=m) for i, m in marks.items()]
        super().__init__(items, **kwargs)

    def list_updates(self, since):
        return iter(self.items)  # catalogs list every watched document

    def normalize(self, item, raw):
        if item.external_id in self.skip_ids:
            raise SkipItem("too large")
        return RegulationDocument(
            source=self.name, external_id=item.external_id, title=item.title, text=raw,
            jurisdiction="UK", source_url=f"https://example.gov/{item.external_id}",
        )


def test_catalog_only_refetches_documents_whose_mark_changed(tmp_path):
    store = StateStore(tmp_path)
    run_source(FakeCatalogAdapter({"A": "2026-09-30", "B": "2026-10-01"}), FakeApp(), store, date(2026, 1, 1))

    adapter = FakeCatalogAdapter({"A": "2026-09-30", "B": "2026-11-24"})
    report = run_source(adapter, FakeApp(), store, date(2026, 1, 1))

    assert adapter.fetched == ["B"]
    assert report.already_done == 1 and report.new == 1
    assert store.load("fake_catalog").marks == {"A": "2026-09-30", "B": "2026-11-24"}


def test_catalog_failure_does_not_save_mark_and_does_not_block_others(tmp_path):
    store = StateStore(tmp_path)
    app = FakeApp(failing_ids={"A"})

    report = run_source(FakeCatalogAdapter({"A": "m1", "B": "m1"}), app, store, date(2026, 1, 1))

    assert report.failed == 1 and report.new == 1
    assert store.load("fake_catalog").marks == {"B": "m1"}


def test_catalog_skips_are_remembered(tmp_path):
    store = StateStore(tmp_path)
    run_source(FakeCatalogAdapter({"A": "m1"}, skip_ids={"A"}), FakeApp(), store, date(2026, 1, 1))

    adapter = FakeCatalogAdapter({"A": "m1"}, skip_ids={"A"})
    report = run_source(adapter, FakeApp(), store, date(2026, 1, 1))

    assert report.already_done == 1 and adapter.fetched == []


def test_catalog_without_mark_is_always_checked(tmp_path):
    store = StateStore(tmp_path)
    run_source(FakeCatalogAdapter({"A": None}), FakeApp(), store, date(2026, 1, 1))

    adapter = FakeCatalogAdapter({"A": None})
    run_source(adapter, FakeApp(), store, date(2026, 1, 1))

    assert adapter.fetched == ["A"]


def test_force_rechecks_everything(tmp_path):
    store = StateStore(tmp_path)
    run_source(FakeCatalogAdapter({"A": "m1"}), FakeApp(), store, date(2026, 1, 1))

    adapter = FakeCatalogAdapter({"A": "m1"})
    run_source(adapter, FakeApp(statuses={"A": "unchanged"}), store, date(2026, 1, 1), force=True)

    assert adapter.fetched == ["A"]


def test_run_report_payload_matches_the_app_api(tmp_path):
    report = run_source(FakeAdapter(ITEMS), FakeApp(), StateStore(tmp_path), date(2026, 11, 1))
    payload = report.to_api_payload()

    assert set(payload) == {"source", "since", "startedAt", "finishedAt", "found", "new", "updated",
                            "unchanged", "skipped", "failed", "alreadyDone", "errors", "skips"}
    assert payload["found"] == 4 and payload["since"] == "2026-11-01"


def test_state_round_trip(tmp_path):
    store = StateStore(tmp_path)
    state = SourceState()
    state.advance(date(2026, 11, 2), "B")
    state.advance(date(2026, 11, 2), "C")
    state.set_mark("law-1", "2026-09-30")
    store.save("x", state)

    loaded = store.load("x")
    assert loaded.marks == {"law-1": "2026-09-30"}
    assert loaded.mark_matches("law-1", "2026-09-30") and not loaded.mark_matches("law-1", None)
    assert loaded.last_published == date(2026, 11, 2)
    assert loaded.seen_on_last_date == {"B", "C"}
    assert loaded.already_done(date(2026, 11, 2), "B")
    assert not loaded.already_done(date(2026, 11, 2), "Z")
    assert not loaded.already_done(date(2026, 11, 3), "B")
