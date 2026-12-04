"""The interface every source adapter implements. Adding a jurisdiction = writing one adapter."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from typing import Any, ClassVar, Literal

from .models import RegulationDocument


@dataclass(frozen=True)
class UpdateItem:
    """One entry from a source's listing, before its full content is downloaded."""

    external_id: str
    title: str
    # Publication date. Required for "stream" sources, optional for "catalog" sources.
    published: date | None = None
    # For "catalog" sources: a value that changes whenever the document changes
    # (a modification date, a consolidated-version id, a file URL). Unchanged mark = skip.
    mark: str | None = None
    # Whatever the adapter needs later to fetch and normalize this item.
    data: dict[str, Any] = field(default_factory=dict, compare=False, hash=False)


class SkipItem(Exception):
    """Raised by an adapter to deliberately skip an item (e.g. too large). Not a failure."""


class SourceAdapter(ABC):
    #: Unique name, also used as the "source" field in the app, e.g. "us_federal_register".
    name: ClassVar[str]
    #: Jurisdiction code for documents from this source, e.g. "US".
    jurisdiction: ClassVar[str]
    #: Human-readable description shown by the CLI.
    description: ClassVar[str] = ""
    #: How progress is tracked:
    #: - "stream": a feed of new documents ordered by publication date (e.g. the Federal Register).
    #:   Progress is one date: everything up to it has been processed.
    #: - "catalog": a fixed set of documents that get amended over time (e.g. watched laws).
    #:   Progress is remembered per document through its `mark`.
    tracking: ClassVar[Literal["stream", "catalog"]] = "stream"

    @abstractmethod
    def list_updates(self, since: date) -> Iterator[UpdateItem]:
        """Yield items to consider. Stream sources: published on or after `since`, oldest first.
        Catalog sources may ignore `since` and list every watched document."""

    @abstractmethod
    def fetch(self, item: UpdateItem) -> str | bytes:
        """Download the item's raw content (text, or bytes for files such as PDFs)."""

    @abstractmethod
    def normalize(self, item: UpdateItem, raw: str | bytes) -> RegulationDocument:
        """Convert raw content into the standard RegulationDocument format."""
