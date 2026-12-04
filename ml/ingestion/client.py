"""Sends normalized regulations to the Node app's admin API."""
from __future__ import annotations

from dataclasses import dataclass

import httpx

from .models import RegulationDocument


class AppError(Exception):
    """The app rejected or failed to store a regulation."""


@dataclass(frozen=True)
class IngestResult:
    status: str  # "new" | "updated" | "unchanged"
    document_id: int
    version: int
    chunk_count: int | None = None


class AppClient:
    def __init__(
        self,
        base_url: str,
        admin_key: str,
        timeout: float = 600.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not admin_key:
            raise ValueError("ADMIN_API_KEY is not set; the app will reject ingestion requests")
        # Large regulations take a while to embed, hence the long timeout.
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"x-admin-key": admin_key},
            timeout=timeout,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> AppClient:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def send(self, document: RegulationDocument) -> IngestResult:
        try:
            response = self._client.post("/api/admin/regulations", json=document.to_api_payload())
        except httpx.HTTPError as error:
            raise AppError(f"could not reach the app: {error}") from error

        if response.status_code not in (200, 201):
            try:
                body = response.json()
                message = body.get("error", "")
                if body.get("details"):
                    message += f": {'; '.join(body['details'])}"
            except ValueError:
                message = response.text[:200]
            raise AppError(f"app returned {response.status_code}: {message}")

        body = response.json()
        return IngestResult(
            status=body["status"],
            document_id=body["documentId"],
            version=body["version"],
            chunk_count=body.get("chunkCount"),
        )
