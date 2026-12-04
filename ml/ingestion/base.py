"""The interface every source adapter implements. Adding a jurisdiction = writing one adapter."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from typing import Any, ClassVar

from .models import RegulationDocument


@dataclass(frozen=True)
class UpdateItem:
    """One entry from a source's listing, before its full text is downloaded."""

    external_id: str
    published: date
    title: str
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

    @abstractmethod
    def list_updates(self, since: date) -> Iterator[UpdateItem]:
        """Yield items published on or after `since`, oldest first."""

    @abstractmethod
    def fetch(self, item: UpdateItem) -> str:
        """Download the item's raw content (HTML, XML, JSON or text)."""

    @abstractmethod
    def normalize(self, item: UpdateItem, raw: str) -> RegulationDocument:
        """Convert raw content into the standard RegulationDocument format."""
