"""Registry of available source adapters, keyed by name."""
from __future__ import annotations

from ..base import SourceAdapter
from .eu_cellar import EUCellarAdapter
from .ng_ndpc import NDPCAdapter
from .uk_legislation import UKLegislationAdapter
from .us_federal_register import FederalRegisterAdapter

ADAPTERS: dict[str, type[SourceAdapter]] = {
    adapter.name: adapter
    for adapter in (FederalRegisterAdapter, UKLegislationAdapter, EUCellarAdapter, NDPCAdapter)
}
