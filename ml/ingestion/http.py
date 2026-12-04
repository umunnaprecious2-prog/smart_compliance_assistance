"""A polite HTTP client: honest User-Agent, a pause between requests, retries with backoff,
and a robots.txt check for every host it visits."""
from __future__ import annotations

import logging
import time
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

log = logging.getLogger(__name__)

USER_AGENT = "SmartComplianceAssistant-ingestion/0.1 (regulatory research; polite crawler)"
RETRY_STATUSES = {429, 500, 502, 503, 504}


class RobotsDisallowed(Exception):
    """The site's robots.txt does not allow fetching this URL."""


def _is_retryable(error: BaseException) -> bool:
    if isinstance(error, httpx.TransportError):
        return True
    return isinstance(error, httpx.HTTPStatusError) and error.response.status_code in RETRY_STATUSES


class PoliteClient:
    def __init__(
        self,
        min_interval: float = 1.0,
        timeout: float = 60.0,
        respect_robots: bool = True,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.min_interval = min_interval
        self.respect_robots = respect_robots
        self._last_request = 0.0
        self._robots: dict[str, RobotFileParser | None] = {}
        self._client = httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> PoliteClient:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _wait_turn(self) -> None:
        elapsed = time.monotonic() - self._last_request
        if elapsed < self.min_interval:
            time.sleep(self.min_interval - elapsed)
        self._last_request = time.monotonic()

    def _robots_for(self, url: str) -> RobotFileParser | None:
        parts = urlparse(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin not in self._robots:
            parser = RobotFileParser()
            try:
                self._wait_turn()
                response = self._client.get(f"{origin}/robots.txt")
                # No robots.txt (404) means no restrictions; other errors are treated the same way
                # by most crawlers, but we log them.
                if response.status_code == 200:
                    parser.parse(response.text.splitlines())
                else:
                    parser.parse([])
            except httpx.HTTPError as error:
                log.warning("Could not read robots.txt for %s: %s", origin, error)
                parser = None
            self._robots[origin] = parser
        return self._robots[origin]

    def _check_robots(self, url: str) -> None:
        if not self.respect_robots:
            return
        parser = self._robots_for(url)
        if parser is not None and not parser.can_fetch(USER_AGENT, url):
            raise RobotsDisallowed(f"robots.txt disallows {url}")

    @retry(
        retry=retry_if_exception(_is_retryable),
        wait=wait_exponential(multiplier=2, min=2, max=60),
        stop=stop_after_attempt(4),
        reraise=True,
    )
    def get(self, url: str, params: dict | list | None = None) -> httpx.Response:
        self._check_robots(url)
        self._wait_turn()
        response = self._client.get(url, params=params)
        response.raise_for_status()
        return response
