from datetime import date

import httpx
import pytest
from pydantic import ValidationError

from ingestion.client import AppClient, AppError
from ingestion.models import RegulationDocument


def make_doc(**overrides) -> RegulationDocument:
    fields = dict(
        source="us_federal_register",
        external_id="2026-23286",
        title="Privacy of Consumer Financial Information",
        text="A credit union must provide an annual privacy notice.",
        jurisdiction="US",
        regulator="National Credit Union Administration",
        source_url="https://www.federalregister.gov/documents/2026/11/16/2026-23286/x",
        published_at=date(2026, 11, 16),
    )
    fields.update(overrides)
    return RegulationDocument(**fields)


def test_payload_uses_the_api_field_names():
    payload = make_doc().to_api_payload()

    assert payload == {
        "source": "us_federal_register",
        "externalId": "2026-23286",
        "title": "Privacy of Consumer Financial Information",
        "text": "A credit union must provide an annual privacy notice.",
        "jurisdiction": "US",
        "regulator": "National Credit Union Administration",
        "sourceUrl": "https://www.federalregister.gov/documents/2026/11/16/2026-23286/x",
        "language": "en",
        "publishedAt": "2026-11-16",
    }


@pytest.mark.parametrize("field,value", [
    ("jurisdiction", "usa"),
    ("source", "Federal Register"),
    ("source_url", "ftp://example.gov/rule"),
    ("text", "   "),
])
def test_invalid_documents_are_rejected(field, value):
    with pytest.raises(ValidationError):
        make_doc(**{field: value})


def app_with(response: httpx.Response, seen: list | None = None) -> AppClient:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return response
    return AppClient("http://app.test", "secret", transport=httpx.MockTransport(handler))


def test_send_posts_with_admin_key_and_parses_result():
    seen = []
    app = app_with(httpx.Response(201, json={"status": "new", "documentId": 7, "version": 1, "chunkCount": 12}), seen)

    result = app.send(make_doc())

    assert (result.status, result.document_id, result.version, result.chunk_count) == ("new", 7, 1, 12)
    assert seen[0].url.path == "/api/admin/regulations"
    assert seen[0].headers["x-admin-key"] == "secret"


def test_send_reports_validation_details():
    app = app_with(httpx.Response(400, json={"error": "Invalid regulation", "details": ["title is required"]}))

    with pytest.raises(AppError, match="400: Invalid regulation: title is required"):
        app.send(make_doc())


def test_send_reports_embedding_failure():
    app = app_with(httpx.Response(502, json={"error": "Embedding failed; nothing was stored. Retry later."}))

    with pytest.raises(AppError, match="502"):
        app.send(make_doc())


def test_missing_admin_key_fails_early():
    with pytest.raises(ValueError, match="ADMIN_API_KEY"):
        AppClient("http://app.test", "")
