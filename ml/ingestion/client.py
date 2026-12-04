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

    def _request(self, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            response = self._client.request(method, path, **kwargs)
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
        return response

    def is_up(self) -> bool:
        """True if the app answers; used before unattended runs."""
        try:
            return self._client.get("/api/regulations", params={"limit": 1}, timeout=10).status_code == 200
        except httpx.HTTPError:
            return False

    def record_run(self, run_payload: dict) -> None:
        """Store a run summary in the app's run log."""
        self._request("POST", "/api/admin/ingestion-runs", json=run_payload)

    def recent_runs(self, limit: int = 20) -> list[dict]:
        return self._request("GET", "/api/admin/ingestion-runs", params={"limit": limit}).json()["runs"]

    def send(self, document: RegulationDocument) -> IngestResult:
        response = self._request("POST", "/api/admin/regulations", json=document.to_api_payload())
        body = response.json()
        return IngestResult(
            status=body["status"],
            document_id=body["documentId"],
            version=body["version"],
            chunk_count=body.get("chunkCount"),
        )
