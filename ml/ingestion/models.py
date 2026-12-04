"""The standard format every source is converted into before it is sent to the app."""
from __future__ import annotations

from datetime import date
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator


class RegulationDocument(BaseModel):
    """One regulation, normalized. Mirrors the body of POST /api/admin/regulations."""

    model_config = ConfigDict(frozen=True)

    source: str = Field(pattern=r"^[a-z0-9_]{2,64}$", description="Adapter name, e.g. us_federal_register")
    external_id: str = Field(min_length=1, max_length=200, description="The source's own identifier")
    title: str = Field(min_length=1, max_length=2000)
    text: str = Field(min_length=1)
    jurisdiction: str = Field(pattern=r"^[A-Z]{2,3}(-[A-Z0-9]{1,10})?$", description="e.g. US, UK, EU, NG, US-CA")
    regulator: str | None = Field(default=None, max_length=500)
    source_url: str
    language: str = Field(default="en", pattern=r"^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$")
    published_at: date | None = None
    effective_at: date | None = None

    @field_validator("source_url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        parsed = urlparse(value)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("source_url must be an http(s) URL")
        return value

    @field_validator("title", "text")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("must not be blank")
        return value.strip()

    def to_api_payload(self) -> dict:
        """The JSON body the Node API expects (camelCase, ISO dates)."""
        payload = {
            "source": self.source,
            "externalId": self.external_id,
            "title": self.title,
            "text": self.text,
            "jurisdiction": self.jurisdiction,
            "sourceUrl": self.source_url,
            "language": self.language,
        }
        if self.regulator:
            payload["regulator"] = self.regulator
        if self.published_at:
            payload["publishedAt"] = self.published_at.isoformat()
        if self.effective_at:
            payload["effectiveAt"] = self.effective_at.isoformat()
        return payload
