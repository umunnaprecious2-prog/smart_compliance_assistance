"""European Union adapter, using CELLAR (the EU Publications Office's official repository).

EUR-Lex's website answers automated requests with a JavaScript bot challenge (HTTP 202, empty
body), so it is not scraped. CELLAR is the Publications Office's machine-access service for the
same documents: free, no key, and robots.txt allows it.

A "catalog" source: it watches a list of acts by CELEX number (the EU's official document id).
- Change check: a SPARQL query finds the act's latest consolidated version. Consolidated versions
  have their own CELEX id with the consolidation date, e.g. 02022R2554-20221227. That id is the
  item's mark, so an amendment (a new consolidated version) triggers re-ingestion.
- Full text: https://publications.europa.eu/resource/celex/<id> with an HTML Accept header
  and English language, which redirects to the XHTML document.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date

import httpx
from bs4 import BeautifulSoup

from ..base import SkipItem, SourceAdapter, UpdateItem
from ..http import PoliteClient
from ..models import RegulationDocument

log = logging.getLogger(__name__)

SPARQL_URL = "https://publications.europa.eu/webapi/rdf/sparql"
CONTENT_URL = "https://publications.europa.eu/resource/celex/{celex}"
EURLEX_URL = "https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:{celex}"
DEFAULT_MAX_CHARS = 1_500_000

_CELEX = re.compile(r"^3\d{4}[A-Z]\d{4}$")
_CONSOLIDATED = re.compile(r"^0\d{4}[A-Z]\d{4}-(\d{8})$")
_BLANK_LINES = re.compile(r"\n{3,}")
_SPACES = re.compile(r"[ \t ]+")


@dataclass(frozen=True)
class WatchedAct:
    celex: str        # base act, e.g. "32016R0679"
    short_title: str


WATCHED_ACTS = (
    WatchedAct("32016R0679", "General Data Protection Regulation (GDPR)"),
    WatchedAct("32022L2555", "NIS2 Directive"),
    WatchedAct("32024R1689", "Artificial Intelligence Act"),
    WatchedAct("32023R2854", "Data Act"),
    WatchedAct("32022R0868", "Data Governance Act"),
    WatchedAct("32002L0058", "ePrivacy Directive"),
    WatchedAct("32022R2554", "Digital Operational Resilience Act (DORA)"),
)

CONSOLIDATED_QUERY = """
PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
SELECT ?celex WHERE {{
  ?work a cdm:act_consolidated ;
        cdm:resource_legal_id_celex ?celex .
  FILTER(STRSTARTS(STR(?celex), "{prefix}"))
}}
"""


def consolidated_prefix(celex: str) -> str:
    """Consolidated versions of 32016R0679 are numbered 02016R0679-YYYYMMDD."""
    if not _CELEX.match(celex):
        raise ValueError(f"not a base-act CELEX number: {celex}")
    return "0" + celex[1:]


def latest_consolidated(sparql_json: dict) -> tuple[str, date] | None:
    """Pick the newest consolidated version from SPARQL results."""
    versions = []
    for binding in sparql_json.get("results", {}).get("bindings", []):
        celex = binding.get("celex", {}).get("value", "")
        match = _CONSOLIDATED.match(celex)
        if match:
            stamp = match.group(1)
            versions.append((date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:])), celex))
    if not versions:
        return None
    when, celex = max(versions)
    return celex, when


def extract_text(xhtml: str | bytes) -> str:
    """Readable text of an EU act from its XHTML."""
    soup = BeautifulSoup(xhtml, "html.parser")
    for element in soup(["script", "style", "head"]):
        element.decompose()
    text = soup.get_text("\n")
    lines = [_SPACES.sub(" ", line).strip() for line in text.splitlines()]
    return _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()


class EUCellarAdapter(SourceAdapter):
    name = "eu_cellar"
    jurisdiction = "EU"
    description = "EU data and cyber laws via the Publications Office CELLAR (GDPR, NIS2, AI Act, Data Act...)"
    tracking = "catalog"

    def __init__(
        self,
        http: PoliteClient,
        acts: tuple[WatchedAct, ...] = WATCHED_ACTS,
        max_chars: int = DEFAULT_MAX_CHARS,
    ) -> None:
        self.http = http
        self.acts = acts
        self.max_chars = max_chars

    def list_updates(self, since: date) -> Iterator[UpdateItem]:
        for act in self.acts:
            query = CONSOLIDATED_QUERY.format(prefix=consolidated_prefix(act.celex))
            results = self.http.get(
                SPARQL_URL,
                params={"query": query},
                headers={"Accept": "application/sparql-results+json"},
                timeout=120,
            ).json()
            latest = latest_consolidated(results)
            # No consolidated version yet: use the act as originally published.
            version_celex, version_date = latest if latest else (act.celex, None)
            yield UpdateItem(
                external_id=act.celex,
                title=act.short_title,
                published=version_date,
                mark=version_celex,
                data={"act": act, "version_celex": version_celex},
            )

    def _download(self, celex: str) -> bytes:
        return self.http.get(
            CONTENT_URL.format(celex=celex),
            headers={"Accept": "application/xhtml+xml, text/html;q=0.9", "Accept-Language": "eng"},
            timeout=180,
        ).content

    def fetch(self, item: UpdateItem) -> bytes:
        act: WatchedAct = item.data["act"]
        version_celex: str = item.data["version_celex"]
        try:
            content = self._download(version_celex)
            item.data["fetched_celex"] = version_celex
            return content
        except httpx.HTTPStatusError as error:
            # Some acts are listed with a consolidated version that has no English text in
            # CELLAR (seen for acts never amended, where the consolidation date equals the
            # publication date). The original act is then the current text.
            if error.response.status_code != 404 or version_celex == act.celex:
                raise
            log.info("%s: no text for %s, using the original act", act.short_title, version_celex)
            content = self._download(act.celex)
            item.data["fetched_celex"] = act.celex
            return content

    def normalize(self, item: UpdateItem, raw: str | bytes) -> RegulationDocument:
        text = extract_text(raw)
        if len(text) < 200:
            raise SkipItem("no readable text in the downloaded document")
        if len(text) > self.max_chars:
            raise SkipItem(f"text is {len(text):,} characters, above the {self.max_chars:,} limit")

        act: WatchedAct = item.data["act"]
        fetched_celex: str = item.data.get("fetched_celex", item.data["version_celex"])
        consolidated = fetched_celex != act.celex
        title = act.short_title + (f" (consolidated {item.published.isoformat()})" if consolidated and item.published else "")
        return RegulationDocument(
            source=self.name,
            external_id=act.celex,
            title=title,
            text=text,
            jurisdiction=self.jurisdiction,
            regulator="European Union",
            # EUR-Lex is the human-readable page for the same document.
            source_url=EURLEX_URL.format(celex=fetched_celex),
            language="en",
            published_at=item.published if consolidated else None,
            effective_at=None,
        )
