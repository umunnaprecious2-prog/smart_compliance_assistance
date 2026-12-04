from datetime import date

import httpx
import pytest

from ingestion.adapters import ADAPTERS
from ingestion.adapters.eu_cellar import (
    CONTENT_URL, SPARQL_URL, EUCellarAdapter, WatchedAct, consolidated_prefix, extract_text as eu_text,
    latest_consolidated,
)
from ingestion.adapters.ng_ndpc import (
    RESOURCES_URL, NDPCAdapter, exclusion_reason, parse_resources_page, upload_date,
)
from ingestion.adapters.uk_legislation import (
    BASE_URL, UKLegislationAdapter, WatchedLaw, extract_text as uk_text, latest_xml_date,
)
from ingestion.base import SkipItem

from .conftest import FakeWeb, fixture_json, fixture_text
from .pdf_builder import build_pdf


def test_all_four_sources_are_registered():
    assert set(ADAPTERS) == {"us_federal_register", "uk_legislation", "eu_cellar", "ng_ndpc"}
    assert {a.jurisdiction for a in ADAPTERS.values()} == {"US", "UK", "EU", "NG"}


# ---------------- UK ----------------

def test_uk_feed_date_uses_the_xml_entry_not_pdfs():
    # The PDF entry is newer, but only the XML entry tracks the revised law.
    assert latest_xml_date(fixture_text("uk_feed.xml")) == "2026-09-30"


def test_uk_text_keeps_numbers_and_amendments_but_drops_commentary():
    text, metadata = uk_text(fixture_text("uk_law.xml").encode())

    assert metadata == {"title": "Data Protection Act 2018", "modified": "2026-09-30", "valid": "2026-09-30"}
    assert text.splitlines() == [
        "Data Protection Act 2018",
        "Overview",
        "1 This Act makes provision about the processing of personal data.",
        "2 Most processing of personal data is subject to the UK GDPR.",
    ]
    assert "Word inserted" not in text


def test_uk_adapter_lists_with_mark_and_builds_document(web: FakeWeb):
    law = WatchedLaw("ukpga/2018/12", "Data Protection Act 2018")
    web.add(f"{BASE_URL}/ukpga/2018/12/data.feed", httpx.Response(200, text=fixture_text("uk_feed.xml")))
    web.add(f"{BASE_URL}/ukpga/2018/12/data.xml", httpx.Response(200, text=fixture_text("uk_law.xml")))
    adapter = UKLegislationAdapter(web.client(), laws=(law,))

    [item] = list(adapter.list_updates(date(2026, 1, 1)))
    doc = adapter.normalize(item, adapter.fetch(item))

    assert (item.external_id, item.mark, item.published) == ("ukpga/2018/12", "2026-09-30", date(2026, 9, 30))
    assert doc.jurisdiction == "UK" and doc.regulator == "UK Parliament"
    assert doc.title == "Data Protection Act 2018"
    assert doc.source_url == "https://www.legislation.gov.uk/ukpga/2018/12"
    assert doc.published_at == date(2026, 9, 30) and doc.effective_at == date(2026, 9, 30)


def test_uk_crawl_delay_from_robots_is_applied():
    web = FakeWeb(robots="User-agent: *\nCrawl-delay: 5\n")
    web.add(f"{BASE_URL}/ukpga/2018/12/data.feed", httpx.Response(200, text=fixture_text("uk_feed.xml")))
    client = web.client()

    client.get(f"{BASE_URL}/ukpga/2018/12/data.feed")

    assert client._interval[BASE_URL] == 5.0


def test_uk_rejects_malicious_xml():
    bomb = '<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;">]><Legislation>&b;</Legislation>'
    with pytest.raises(Exception):
        uk_text(bomb.encode())


# ---------------- EU ----------------

def test_eu_consolidated_prefix_and_latest_version():
    assert consolidated_prefix("32024R1689") == "02024R1689"
    with pytest.raises(ValueError):
        consolidated_prefix("02024R1689-20240712")
    assert latest_consolidated(fixture_json("eu_sparql.json")) == ("02024R1689-20260727", date(2026, 7, 27))
    assert latest_consolidated({"results": {"bindings": []}}) is None


def test_eu_text_drops_scripts_and_styles():
    text = eu_text(fixture_text("eu_act.xhtml").encode())

    assert text.startswith("REGULATION (EU) 2024/1689")
    # Paragraphs are separated by blank lines, which the app's chunker splits on.
    assert "Article 5\n\nProhibited AI practices" in text
    assert "\n\n\n" not in text
    assert "tracking" not in text and "margin" not in text


def eu_setup(web: FakeWeb, consolidated_status: int = 200) -> EUCellarAdapter:
    web.add(SPARQL_URL, httpx.Response(200, json=fixture_json("eu_sparql.json")))
    web.add(CONTENT_URL.format(celex="02024R1689-20260727"),
            httpx.Response(consolidated_status, text=fixture_text("eu_act.xhtml") if consolidated_status == 200 else ""))
    web.add(CONTENT_URL.format(celex="32024R1689"), httpx.Response(200, text=fixture_text("eu_act.xhtml")))
    return EUCellarAdapter(web.client(), acts=(WatchedAct("32024R1689", "Artificial Intelligence Act"),))


def test_eu_adapter_uses_latest_consolidated_version(web: FakeWeb):
    adapter = eu_setup(web)

    [item] = list(adapter.list_updates(date(2026, 1, 1)))
    doc = adapter.normalize(item, adapter.fetch(item))

    assert item.mark == "02024R1689-20260727" and item.external_id == "32024R1689"
    assert doc.title == "Artificial Intelligence Act (consolidated 2026-07-27)"
    assert doc.source_url.endswith("CELEX:02024R1689-20260727")
    assert doc.jurisdiction == "EU" and doc.published_at == date(2026, 7, 27)
    sparql = next(r for r in web.requests if str(r.url).startswith(SPARQL_URL))
    assert sparql.headers["Accept"] == "application/sparql-results+json"
    assert "02024R1689" in sparql.url.params["query"]


def test_eu_adapter_falls_back_to_original_when_consolidated_text_is_missing(web: FakeWeb):
    adapter = eu_setup(web, consolidated_status=404)

    [item] = list(adapter.list_updates(date(2026, 1, 1)))
    doc = adapter.normalize(item, adapter.fetch(item))

    assert item.mark == "02024R1689-20260727"  # unchanged, so it is not re-fetched every run
    assert doc.title == "Artificial Intelligence Act"
    assert doc.source_url.endswith("CELEX:32024R1689")
    assert doc.published_at is None


# ---------------- Nigeria ----------------

def test_ndpc_page_parsing_finds_titles_and_pdf_urls():
    publications = parse_resources_page(fixture_text("ndpc_resources.html"))

    assert [p["id"] for p in publications] == ["df_2442", "df_4555", "df_6328"]  # broken entry ignored
    assert publications[0] == {
        "id": "df_2442",
        "title": "NIGERIA DATA PROTECTION ACT, 2023",
        "url": "https://ndpc.gov.ng/wp-content/uploads/2024/03/Nigeria_Data_Protection_Act_2023.pdf",
    }
    # "Open Book" placeholder replaced by the known title.
    assert publications[1]["title"].startswith("Nigeria Data Protection Act General Application")


@pytest.mark.parametrize("title,file,reason", [
    ("NDPC Annual Report 2024", "NDPC-Annual-Report-2024.pdf", "report, not regulation"),
    ("NDP Act, 2023 Yoruba", "Book_NDPAct_Yoruba.pdf", "translation; the English version is ingested"),
    ("NIGERIA DATA PROTECTION BILL, 2022", "Nigeria_Data_Protection_Bill.pdf", "bill, superseded by the Act"),
    ("NIGERIA DATA PROTECTION ACT, 2023", "Nigeria_Data_Protection_Act_2023.pdf", None),
    ("GUIDANCE NOTICE 23", "guidance_notice.pdf", None),
])
def test_ndpc_exclusion_rules(title, file, reason):
    assert exclusion_reason(title, f"https://ndpc.gov.ng/wp-content/uploads/2024/03/{file}") == reason


def test_ndpc_upload_month_is_the_publication_date():
    assert upload_date("https://ndpc.gov.ng/wp-content/uploads/2025/07/x.pdf") == date(2025, 7, 1)
    assert upload_date("https://example.org/x.pdf") is None


def ndpc_setup(web: FakeWeb, pdf: bytes) -> NDPCAdapter:
    web.add(RESOURCES_URL, httpx.Response(200, text=fixture_text("ndpc_resources.html")))
    web.add("https://ndpc.gov.ng/wp-content/uploads/2024/03/Nigeria_Data_Protection_Act_2023.pdf",
            httpx.Response(200, content=pdf, headers={"Content-Type": "application/pdf"}))
    return NDPCAdapter(web.client())


def test_ndpc_adapter_reads_pdf_text(web: FakeWeb):
    lines = ["NIGERIA DATA PROTECTION ACT, 2023", "Part I - Objective and Application"] + [
        f"Section {n}. A data controller shall process personal data lawfully, fairly and transparently." for n in range(1, 10)
    ]
    adapter = ndpc_setup(web, build_pdf(lines))

    item = next(iter(adapter.list_updates(date(2026, 1, 1))))
    doc = adapter.normalize(item, adapter.fetch(item))

    assert doc.jurisdiction == "NG" and doc.regulator == "Nigeria Data Protection Commission"
    assert doc.external_id == "df_2442" and doc.published_at == date(2024, 3, 1)
    assert "Section 9. A data controller shall process personal data lawfully" in doc.text
    assert item.mark == doc.source_url


def test_ndpc_scanned_pdf_is_skipped(web: FakeWeb):
    adapter = ndpc_setup(web, build_pdf(["Scanned"]))
    item = next(iter(adapter.list_updates(date(2026, 1, 1))))

    with pytest.raises(SkipItem, match="no text layer"):
        adapter.normalize(item, adapter.fetch(item))


def test_ndpc_excluded_items_are_never_downloaded(web: FakeWeb):
    adapter = ndpc_setup(web, build_pdf(["x"]))
    report_item = list(adapter.list_updates(date(2026, 1, 1)))[2]

    with pytest.raises(SkipItem, match="report"):
        adapter.fetch(report_item)
    assert not any("Annual-Report" in str(r.url) for r in web.requests)
