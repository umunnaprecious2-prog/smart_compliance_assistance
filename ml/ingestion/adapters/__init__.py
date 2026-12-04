"""Registry of available source adapters, keyed by name."""
from __future__ import annotations

from ..base import SourceAdapter
from .us_federal_register import FederalRegisterAdapter

ADAPTERS: dict[str, type[SourceAdapter]] = {
    FederalRegisterAdapter.name: FederalRegisterAdapter,
}
