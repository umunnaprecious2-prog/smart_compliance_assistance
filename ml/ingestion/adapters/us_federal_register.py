"""US Federal Register adapter.

API docs: https://www.federalregister.gov/developers/documentation/api/v1
Free, no API key. Final rules are listed through /api/v1/documents.json and their full text
is downloaded from each document's raw_text_url (plain text wrapped in a <pre> tag).
"""
from __future__ import annotations

import html
import logging
import re
from collections.abc import Iterator
from datetime import date

from ..base import SkipItem, SourceAdapter, UpdateItem
from ..http import PoliteClient
from ..models import RegulationDocument

log = logging.getLogger(__name__)

API_URL = "https://www.federalregister.gov/api/v1/documents.json"

# Official Federal Register topic tags. Searching the free-text term "privacy" matched every rule
# that merely mentions privacy (7,000+); topic tags are far more precise. "security-measures" is
# deliberately excluded: it mostly tags Coast Guard waterway safety zones.
DEFAULT_TOPICS = ("privacy", "computer-technology")
DEFAULT_TYPES = ("RULE",)  # final rules; "PRORULE" would add proposed rules

# Some rules (e.g. annual Medicare payment rules) are several megabytes of text. Above this size
# the item is skipped and reported, to keep embedding time and cost predictable.
DEFAULT_MAX_CHARS = 1_500_000

FIELDS = (
    "document_number",
    "title",
    "type",
    "publication_date",
    "effective_on",
    "html_url",
    "raw_text_url",
    "agencies",
)

_PRE_BLOCK = re.compile(r"<pre>(.*)</pre>", re.DOTALL | re.IGNORECASE)
_TAG = re.compile(r"<[^>]+>")
_PAGE_MARKER = re.compile(r"^\s*\[\[Page \d+\]\]\s*$", re.MULTILINE)
_BLANK_LINES = re.compile(r"\n{3,}")
# Some Federal Register texts contain null bytes, which PostgreSQL cannot store.
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_raw_text(raw: str) -> str:
    """Turn the raw_text_url response into plain text: strip the HTML wrapper and links,
    decode entities, and drop page markers like [[Page 77659]]."""
    match = _PRE_BLOCK.search(raw)
    body = match.group(1) if match else raw
    body = _TAG.sub("", body)
    body = html.unescape(body)
    body = _CONTROL_CHARS.sub("", body)
    body = _PAGE_MARKER.sub("", body)
    body = "\n".join(line.rstrip() for line in body.splitlines())
    return _BLANK_LINES.sub("\n\n", body).strip()


def _agency_names(agencies: list[dict]) -> str | None:
    names = []
    for agency in agencies or []:
        name = agency.get("name") or agency.get("raw_name")
        if name and name not in names:
            names.append(name)
    return ", ".join(names) or None


def _parse_date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


class FederalRegisterAdapter(SourceAdapter):
    name = "us_federal_register"
    jurisdiction = "US"
    description = "US Federal Register final rules tagged privacy or computer technology"

    def __init__(
        self,
        http: PoliteClient,
        topics: tuple[str, ...] = DEFAULT_TOPICS,
        doc_types: tuple[str, ...] = DEFAULT_TYPES,
        max_chars: int = DEFAULT_MAX_CHARS,
        page_size: int = 100,
    ) -> None:
        self.http = http
        self.topics = topics
        self.doc_types = doc_types
        self.max_chars = max_chars
        self.page_size = page_size

    def _query_params(self, since: date) -> list[tuple[str, str]]:
        params: list[tuple[str, str]] = [
            ("per_page", str(self.page_size)),
            ("order", "oldest"),  # oldest first, so progress can be saved as we go
            ("conditions[publication_date][gte]", since.isoformat()),
        ]
        params += [("conditions[type][]", t) for t in self.doc_types]
        params += [("conditions[topics][]", t) for t in self.topics]
        params += [("fields[]", f) for f in FIELDS]
        return params

    def list_updates(self, since: date) -> Iterator[UpdateItem]:
        url: str | None = API_URL
        params: list[tuple[str, str]] | None = self._query_params(since)
        page = 0

        while url:
            page += 1
            data = self.http.get(url, params=params).json()
            if page == 1:
                log.info("Federal Register: %s matching documents since %s", data.get("count", 0), since)

            for result in data.get("results", []):
                yield UpdateItem(
                    external_id=result["document_number"],
                    published=date.fromisoformat(result["publication_date"]),
                    title=result["title"],
                    data=result,
                )

            # next_page_url already contains every query parameter.
            url = data.get("next_page_url")
            params = None

    def fetch(self, item: UpdateItem) -> str:
        raw_text_url = item.data.get("raw_text_url")
        if not raw_text_url:
            raise SkipItem("no full text available")
        return self.http.get(raw_text_url).text

    def normalize(self, item: UpdateItem, raw: str) -> RegulationDocument:
        text = clean_raw_text(raw)
        if len(text) > self.max_chars:
            raise SkipItem(f"text is {len(text):,} characters, above the {self.max_chars:,} limit")
        if not text:
            raise SkipItem("full text is empty")

        data = item.data
        return RegulationDocument(
            source=self.name,
            external_id=item.external_id,
            title=item.title,
            text=text,
            jurisdiction=self.jurisdiction,
            regulator=_agency_names(data.get("agencies", [])),
            source_url=data.get("html_url") or data["raw_text_url"],
            language="en",
            published_at=item.published,
            effective_at=_parse_date(data.get("effective_on")),
        )
