"""Nigeria Data Protection Commission (NDPC) adapter: web scraping, no API.

The Resources page (https://ndpc.gov.ng/resources/) shows each publication in a "flipbook" viewer
(the DearFlip WordPress plugin). Every publication is a <div class="_df_thumb" id="df_N"> whose text
is the title, and the PDF address sits in a script block: window.option_df_N = {"source": "..."}.
robots.txt only disallows /wp-admin/.

A "catalog" source: each flipbook entry keeps its id when NDPC replaces the PDF, so the id is the
external id and the PDF URL is the mark; a replaced file becomes a new version.

Not everything on the page is regulation. Annual reports, journals, drafts and translations are
skipped with a reason, which also makes them labeled examples for the Phase 8 relevance model.
"""
from __future__ import annotations

import io
import json
import logging
import re
from collections.abc import Iterator
from datetime import date
from urllib.parse import unquote, urlparse

from bs4 import BeautifulSoup
from pypdf import PdfReader

from ..base import SkipItem, SourceAdapter, UpdateItem
from ..http import PoliteClient
from ..models import RegulationDocument

log = logging.getLogger(__name__)

RESOURCES_URL = "https://ndpc.gov.ng/resources/"
MIN_TEXT_CHARS = 500
DEFAULT_MAX_CHARS = 1_500_000

# (pattern on title + file name, reason). Checked in order; the first match skips the item.
EXCLUDE_RULES = (
    (re.compile(r"yoruba|hausa|igbo", re.I), "translation; the English version is ingested"),
    (re.compile(r"annual.?report|performance.?report|\breport\b|-report", re.I), "report, not regulation"),
    (re.compile(r"journal", re.I), "journal, not regulation"),
    (re.compile(r"bulletin", re.I), "bulletin, not regulation"),
    (re.compile(r"white.?paper", re.I), "white paper, not regulation"),
    (re.compile(r"draft", re.I), "draft, superseded"),
    (re.compile(r"\bbill\b|_bill", re.I), "bill, superseded by the Act"),
    (re.compile(r"roadmap|\bsrap\b", re.I), "strategy document, not regulation"),
    (re.compile(r"digital.?economy.?policy", re.I), "national policy, not an NDPC regulation"),
)

# Titles the page does not give clearly (the GAID's viewer is labelled "Open Book").
TITLE_OVERRIDES = {
    "NDP-ACT-GAID-2025-MARCH-20TH.pdf":
        "Nigeria Data Protection Act General Application and Implementation Directive (GAID) 2025",
}
_PLACEHOLDER_TITLES = {"", "open book", "read more", "view"}
_UPLOAD_DATE = re.compile(r"/uploads/(\d{4})/(\d{2})/")
_WHITESPACE = re.compile(r"[ \t ]+")
_BLANK_LINES = re.compile(r"\n{3,}")


def _file_name(url: str) -> str:
    return unquote(urlparse(url).path.rsplit("/", 1)[-1])


def _title_from_file(url: str) -> str:
    stem = _file_name(url).rsplit(".", 1)[0]
    return " ".join(re.split(r"[-_]+", stem)).strip()


def parse_resources_page(page_html: str) -> list[dict]:
    """Find every flipbook publication: id, title and PDF URL."""
    soup = BeautifulSoup(page_html, "html.parser")
    publications = []
    for thumb in soup.select("div._df_thumb[id]"):
        flipbook_id = thumb["id"]
        match = re.search(rf"window\.option_{re.escape(flipbook_id)}\s*=\s*(\{{.*?\}});", page_html, re.S)
        if not match:
            log.warning("No viewer settings for %s; skipped", flipbook_id)
            continue
        try:
            source = json.loads(match.group(1)).get("source")
        except json.JSONDecodeError:
            log.warning("Unreadable viewer settings for %s; skipped", flipbook_id)
            continue
        if not source or not source.lower().endswith(".pdf"):
            continue

        title = " ".join(thumb.get_text(" ").split())
        if title.lower() in _PLACEHOLDER_TITLES:
            title = TITLE_OVERRIDES.get(_file_name(source)) or _title_from_file(source)
        publications.append({"id": flipbook_id, "title": title, "url": source})
    return publications


def upload_date(url: str) -> date | None:
    """WordPress stores uploads under /uploads/YYYY/MM/; the month is the publication month."""
    match = _UPLOAD_DATE.search(url)
    return date(int(match.group(1)), int(match.group(2)), 1) if match else None


def exclusion_reason(title: str, url: str) -> str | None:
    haystack = f"{title} {_file_name(url)}"
    for pattern, reason in EXCLUDE_RULES:
        if pattern.search(haystack):
            return reason
    return None


def pdf_text(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    pages = [(page.extract_text() or "") for page in reader.pages]
    lines = [_WHITESPACE.sub(" ", line).strip() for line in "\n".join(pages).splitlines()]
    return _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()


class NDPCAdapter(SourceAdapter):
    name = "ng_ndpc"
    jurisdiction = "NG"
    description = "Nigeria Data Protection Commission publications (NDPA 2023, GAID 2025, guidance notices)"
    tracking = "catalog"

    def __init__(self, http: PoliteClient, max_chars: int = DEFAULT_MAX_CHARS) -> None:
        self.http = http
        self.max_chars = max_chars

    def list_updates(self, since: date) -> Iterator[UpdateItem]:
        page = self.http.get(RESOURCES_URL).text
        publications = parse_resources_page(page)
        log.info("NDPC resources page: %d publications", len(publications))
        for publication in publications:
            yield UpdateItem(
                external_id=publication["id"],
                title=publication["title"],
                published=upload_date(publication["url"]),
                mark=publication["url"],
                data=publication,
            )

    def fetch(self, item: UpdateItem) -> bytes:
        # Check exclusions before downloading, so skipped files are never fetched.
        reason = exclusion_reason(item.title, item.data["url"])
        if reason:
            raise SkipItem(reason)
        return self.http.get(item.data["url"], timeout=180).content

    def normalize(self, item: UpdateItem, raw: str | bytes) -> RegulationDocument:
        data = raw if isinstance(raw, bytes) else raw.encode()
        try:
            text = pdf_text(data)
        except Exception as error:  # pypdf raises many error types for damaged files
            raise SkipItem(f"could not read the PDF: {error}") from error
        if len(text) < MIN_TEXT_CHARS:
            raise SkipItem("no text layer (probably a scanned PDF); needs OCR")
        if len(text) > self.max_chars:
            raise SkipItem(f"text is {len(text):,} characters, above the {self.max_chars:,} limit")

        return RegulationDocument(
            source=self.name,
            external_id=item.external_id,
            title=item.title,
            text=text,
            jurisdiction=self.jurisdiction,
            regulator="Nigeria Data Protection Commission",
            source_url=item.data["url"],
            language="en",
            published_at=item.published,
        )
