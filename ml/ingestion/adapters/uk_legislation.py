"""UK legislation adapter (legislation.gov.uk).

Free, Open Government Licence, no key. robots.txt asks for 5 seconds between requests.

A "catalog" source: it watches a list of laws and re-ingests one only when it has been amended.
- Change check: each law's small Atom feed (/<id>/data.feed, ~4 KB) gives the date of the
  latest revised XML. That date is the item's mark.
- Full text: /<id>/data.xml (Crown Legislation Markup Language), up to ~6 MB, generated slowly
  by the site, hence a long timeout. Text is taken from Title/Text elements in document order;
  editorial commentary (amendment footnotes) is left out.
"""
from __future__ import annotations

import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date

from defusedxml import ElementTree as SafeET

from ..base import SkipItem, SourceAdapter, UpdateItem
from ..http import PoliteClient
from ..models import RegulationDocument

log = logging.getLogger(__name__)

BASE_URL = "https://www.legislation.gov.uk"
ATOM = "{http://www.w3.org/2005/Atom}"
RDF_VALUE = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}value"
DEFAULT_MAX_CHARS = 1_500_000
XML_TIMEOUT = 300.0


@dataclass(frozen=True)
class WatchedLaw:
    path: str        # legislation.gov.uk id, e.g. "ukpga/2018/12"
    short_title: str


WATCHED_LAWS = (
    WatchedLaw("ukpga/2018/12", "Data Protection Act 2018"),
    WatchedLaw("eur/2016/679", "UK GDPR"),
    WatchedLaw("uksi/2003/2426", "Privacy and Electronic Communications Regulations 2003 (PECR)"),
    WatchedLaw("ukpga/2025/18", "Data (Use and Access) Act 2025"),
    WatchedLaw("uksi/2018/506", "Network and Information Systems Regulations 2018"),
)

REGULATOR_BY_TYPE = {
    "ukpga": "UK Parliament",
    "uksi": "UK Government (statutory instrument)",
    "eur": "UK Parliament (assimilated EU law)",
}

# Elements whose text is not part of the law itself.
_SKIPPED_ELEMENTS = {"Commentaries", "Metadata", "CommentaryRef", "Footnotes", "Contents"}
_BODY_ELEMENTS = {"Primary", "Secondary", "EURetained"}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def latest_xml_date(feed_xml: str | bytes) -> str | None:
    """Date of the newest XML entry in a law's Atom feed, e.g. "2026-09-30"."""
    root = SafeET.fromstring(feed_xml)
    dates = []
    for entry in root.iter(f"{ATOM}entry"):
        formats = [el.text for el in entry.iter(RDF_VALUE)]
        updated = entry.findtext(f"{ATOM}updated")
        if "application/xml" in formats and updated:
            dates.append(updated[:10])
    return max(dates) if dates else None


def extract_text(xml: str | bytes) -> tuple[str, dict[str, str | None]]:
    """Plain text of a law from its CLML XML, plus its metadata (title, modified, valid)."""
    root = SafeET.fromstring(xml)
    metadata = {"title": None, "modified": None, "valid": None}
    for element in root.iter():
        name = _local(element.tag)
        if name in metadata and metadata[name] is None and element.text:
            metadata[name] = element.text.strip()

    body = next((child for child in root if _local(child.tag) in _BODY_ELEMENTS), None)
    if body is None:
        return "", metadata

    lines: list[str] = []
    number = ""

    def walk(element) -> None:
        nonlocal number
        name = _local(element.tag)
        if name in _SKIPPED_ELEMENTS:
            return
        if name == "Pnumber":
            # Section/paragraph number, attached to the start of the next line of text.
            number = " ".join("".join(element.itertext()).split()) + " "
            return
        if name in ("Title", "Text"):
            text = " ".join("".join(element.itertext()).split())
            if text:
                lines.append(number + text)
                number = ""
            return
        for child in element:
            walk(child)

    walk(body)
    return "\n".join(lines), metadata


class UKLegislationAdapter(SourceAdapter):
    name = "uk_legislation"
    jurisdiction = "UK"
    description = "UK data protection laws on legislation.gov.uk (DPA 2018, UK GDPR, PECR, DUAA 2025, NIS)"
    tracking = "catalog"

    def __init__(
        self,
        http: PoliteClient,
        laws: tuple[WatchedLaw, ...] = WATCHED_LAWS,
        max_chars: int = DEFAULT_MAX_CHARS,
    ) -> None:
        self.http = http
        self.laws = laws
        self.max_chars = max_chars

    def list_updates(self, since: date) -> Iterator[UpdateItem]:
        for law in self.laws:
            feed = self.http.get(f"{BASE_URL}/{law.path}/data.feed").content
            modified = latest_xml_date(feed)
            if modified is None:
                log.warning("%s: no XML entry in feed; it will be re-checked every run", law.path)
            yield UpdateItem(
                external_id=law.path,
                title=law.short_title,
                published=_parse_date(modified),
                mark=modified,
                data={"law": law},
            )

    def fetch(self, item: UpdateItem) -> bytes:
        return self.http.get(f"{BASE_URL}/{item.external_id}/data.xml", timeout=XML_TIMEOUT).content

    def normalize(self, item: UpdateItem, raw: str | bytes) -> RegulationDocument:
        text, metadata = extract_text(raw)
        if not text:
            raise SkipItem("no legislation text found in the XML")
        if len(text) > self.max_chars:
            raise SkipItem(f"text is {len(text):,} characters, above the {self.max_chars:,} limit")

        law: WatchedLaw = item.data["law"]
        kind = law.path.split("/", 1)[0]
        official = metadata["title"]
        title = law.short_title if not official or official == law.short_title else f"{law.short_title}: {official}"
        return RegulationDocument(
            source=self.name,
            external_id=law.path,
            title=title[:2000],
            text=text,
            jurisdiction=self.jurisdiction,
            regulator=REGULATOR_BY_TYPE.get(kind, "UK Parliament"),
            source_url=f"{BASE_URL}/{law.path}",
            language="en",
            # The date of this revised version, and the date from which it is valid.
            published_at=_parse_date(metadata["modified"]) or item.published,
            effective_at=_parse_date(metadata["valid"]),
        )
