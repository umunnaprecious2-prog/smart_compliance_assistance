"""Shared test helpers: a fake network so tests never call real servers."""
from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from ingestion.http import PoliteClient

FIXTURES = Path(__file__).parent / "fixtures"


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def fixture_json(name: str) -> dict:
    return json.loads(fixture_text(name))


class FakeWeb:
    """Maps URLs (without query string) to responses, and records every request."""

    def __init__(self, robots: str = "User-Agent: *\nDisallow: /documents/search\n") -> None:
        self.routes: dict[str, httpx.Response | list[httpx.Response]] = {}
        self.requests: list[httpx.Request] = []
        self.robots = robots

    def add(self, url: str, response: httpx.Response | list[httpx.Response]) -> None:
        self.routes[url] = response

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        url = str(request.url.copy_with(query=None))
        if url.endswith("/robots.txt"):
            return httpx.Response(200, text=self.robots)
        route = self.routes.get(url)
        if route is None:
            return httpx.Response(404, text="not found")
        if isinstance(route, list):
            return route.pop(0) if len(route) > 1 else route[0]
        return route

    def client(self) -> PoliteClient:
        return PoliteClient(min_interval=0, transport=httpx.MockTransport(self.handler))


@pytest.fixture
def web() -> FakeWeb:
    return FakeWeb()
