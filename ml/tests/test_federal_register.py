from datetime import date

import httpx
import pytest

from ingestion.adapters.us_federal_register import API_URL, FederalRegisterAdapter, clean_raw_text
from ingestion.base import SkipItem
from ingestion.http import RobotsDisallowed

from .conftest import FakeWeb, fixture_json, fixture_text

PAGE2_URL = "https://www.federalregister.gov/api/v1/documents.json"  # same path, different query
RAW_URL = "https://www.federalregister.gov/documents/full_text/text/2026/11/16/2026-23286.txt"


def setup_listing(web: FakeWeb) -> None:
    # Both pages share a path; the fake returns them in order.
    web.add(API_URL, [httpx.Response(200, json=fixture_json("fr_page1.json")),
                      httpx.Response(200, json=fixture_json("fr_page2.json"))])


def test_clean_raw_text_strips_wrapper_markers_and_entities():
    text = clean_raw_text(fixture_text("fr_raw_text.txt"))

    assert text.startswith("[Federal Register Volume 91")
    assert "<pre>" not in text and "<a href" not in text and "</html>" not in text
    assert "[[Page" not in text
    assert 'notice & an opt-out' in text
    assert 'clear "privacy notice"' in text
    assert "\n\n\n" not in text


def test_clean_raw_text_removes_null_bytes_but_keeps_line_breaks():
    # Real rules (e.g. 2026-23429) contained null bytes, which PostgreSQL rejects.
    text = clean_raw_text("<pre>Section 1.\x00 Covered\tentities\x07 must\nnotify.</pre>")

    assert text == "Section 1. Covered\tentities must\nnotify."


def test_list_updates_follows_pagination_oldest_first(web):
    setup_listing(web)
    adapter = FederalRegisterAdapter(web.client())

    items = list(adapter.list_updates(date(2026, 11, 1)))

    assert [i.external_id for i in items] == ["2026-23286", "2026-23400", "2026-23429"]
    assert [i.published for i in items] == sorted(i.published for i in items)


def test_list_updates_sends_topic_type_and_date_filters(web):
    setup_listing(web)
    adapter = FederalRegisterAdapter(web.client())

    list(adapter.list_updates(date(2026, 11, 1)))

    first = next(r for r in web.requests if r.url.path.endswith("documents.json"))
    params = first.url.params
    assert params.get_list("conditions[topics][]") == ["privacy", "computer-technology"]
    assert params.get_list("conditions[type][]") == ["RULE"]
    assert params["conditions[publication_date][gte]"] == "2026-11-01"
    assert params["order"] == "oldest"
    # The second page uses next_page_url as given, not the original parameters.
    second = [r for r in web.requests if r.url.path.endswith("documents.json")][1]
    assert second.url.params["page"] == "2"


def test_normalize_builds_standard_document(web):
    setup_listing(web)
    web.add(RAW_URL, httpx.Response(200, text=fixture_text("fr_raw_text.txt")))
    adapter = FederalRegisterAdapter(web.client())
    item = next(iter(adapter.list_updates(date(2026, 11, 1))))

    doc = adapter.normalize(item, adapter.fetch(item))

    assert doc.source == "us_federal_register"
    assert doc.external_id == "2026-23286"
    assert doc.jurisdiction == "US"
    assert doc.regulator == "National Credit Union Administration"
    assert doc.published_at == date(2026, 11, 16)
    assert doc.effective_at == date(2027, 1, 1)
    assert doc.source_url.startswith("https://www.federalregister.gov/documents/2026/11/16/")
    assert "Annual privacy notice" in doc.text


def test_normalize_joins_multiple_agencies_and_handles_missing_effective_date(web):
    setup_listing(web)
    adapter = FederalRegisterAdapter(web.client())
    items = list(adapter.list_updates(date(2026, 11, 1)))

    sim_swap = adapter.normalize(items[1], "<pre>Some rule text</pre>")
    hipaa = adapter.normalize(items[2], "<pre>Some rule text</pre>")

    assert sim_swap.effective_at is None
    assert hipaa.regulator == "Health and Human Services Department, Office of the Secretary"


def test_oversized_document_is_skipped(web):
    setup_listing(web)
    adapter = FederalRegisterAdapter(web.client(), max_chars=50)
    item = next(iter(adapter.list_updates(date(2026, 11, 1))))

    with pytest.raises(SkipItem, match="above the 50 limit"):
        adapter.normalize(item, fixture_text("fr_raw_text.txt"))


def test_robots_txt_is_respected():
    web = FakeWeb(robots="User-Agent: *\nDisallow: /api/\n")
    web.add(API_URL, httpx.Response(200, json=fixture_json("fr_page1.json")))
    adapter = FederalRegisterAdapter(web.client())

    with pytest.raises(RobotsDisallowed):
        list(adapter.list_updates(date(2026, 11, 1)))
    assert not any(r.url.path.endswith("documents.json") for r in web.requests)


def test_server_errors_are_retried(web, monkeypatch):
    # Skip the real backoff delay.
    monkeypatch.setattr("time.sleep", lambda _: None)
    web.add(RAW_URL, [httpx.Response(503), httpx.Response(200, text="<pre>ok text</pre>")])
    client = web.client()

    assert client.get(RAW_URL).text == "<pre>ok text</pre>"
    assert sum(1 for r in web.requests if str(r.url) == RAW_URL) == 2
