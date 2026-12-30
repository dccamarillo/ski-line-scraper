"""The polite HTTP client every Source fetches through.

Politeness is enforced here, centrally, from each Source's `FetchPolicy`:
- a minimum gap between the end of one request and the start of the next, per Source
- a denylist of URL patterns that are never requested
- a browser-like User-Agent (some Sources block bot User-Agents)
- retries with growing waits for transient failures (network errors, 408, 429, 5xx), so
  one blip doesn't end a crawl that takes days; only when every retry fails does the
  error propagate

The network (`Transport`) and time (`Clock`) are injected so tests can script them.
"""

import logging
import time
from collections.abc import Mapping
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Protocol
from urllib.parse import urlsplit

import httpx

log = logging.getLogger(__name__)

BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes


class Transport(Protocol):
    def get(self, url: str, headers: Mapping[str, str]) -> Response: ...


class Clock(Protocol):
    def monotonic(self) -> float: ...

    def sleep(self, seconds: float) -> None: ...


@dataclass(frozen=True)
class FetchPolicy:
    """How politely to treat one Source.

    `denylist` holds glob patterns matched against ``host + path`` plus ``?query`` when
    there is one, e.g. ``www.powderproject.com/ajax*`` or ``*?format=json*``.
    """

    min_gap: float
    denylist: tuple[str, ...] = ()

    def denies(self, url: str) -> bool:
        parts = urlsplit(url)
        target = parts.netloc + parts.path + (f"?{parts.query}" if parts.query else "")
        return any(fnmatchcase(target, pattern) for pattern in self.denylist)


class FetchError(Exception):
    pass


class HttpStatusError(FetchError):
    """The server answered with a non-2xx status."""

    def __init__(self, source: str, url: str, status: int) -> None:
        super().__init__(f"{source}: HTTP {status} for {url}")
        self.url = url
        self.status = status

    @property
    def permanent(self) -> bool:
        """A client error that asking again won't fix (404, 410, 403, ...), unlike
        timeouts (408), rate limiting (429) and server errors (5xx)."""
        return 400 <= self.status < 500 and self.status not in (408, 429)


class DeniedPathError(FetchError):
    """A Source asked for a URL its policy forbids. Nothing was requested."""


# Seconds to wait before each retry of a transiently failing request: about 50 minutes
# in total, long enough to ride out a dropped connection or a short outage.
RETRY_WAITS: tuple[float, ...] = (60.0, 300.0, 900.0, 1800.0)


def _is_transient(error: FetchError) -> bool:
    if isinstance(error, HttpStatusError):
        return not error.permanent
    return not isinstance(error, DeniedPathError)


class PoliteClient:
    def __init__(
        self,
        transport: Transport,
        clock: Clock,
        user_agent: str = BROWSER_USER_AGENT,
        retry_waits: tuple[float, ...] = RETRY_WAITS,
    ) -> None:
        self._transport = transport
        self._clock = clock
        self._headers = {"User-Agent": user_agent}
        self._retry_waits = retry_waits
        self._last_request_end: dict[str, float] = {}

    def get(self, source: str, policy: FetchPolicy, url: str) -> bytes:
        """GET `url` for `source`, waiting out its minimum gap first and retrying
        transient failures.

        Raises `HttpStatusError` on a non-2xx status that is permanent or outlasts the
        retries, and `FetchError` on a network failure that outlasts them."""
        if policy.denies(url):
            raise DeniedPathError(f"{source}: refusing to request denylisted URL {url}")
        for wait in self._retry_waits:
            try:
                return self._get_once(source, policy, url)
            except FetchError as e:
                if not _is_transient(e):
                    raise
                log.warning("%s: %s; retrying in %.0f s", source, e, wait)
                self._clock.sleep(wait)
        return self._get_once(source, policy, url)

    def _get_once(self, source: str, policy: FetchPolicy, url: str) -> bytes:
        last = self._last_request_end.get(source)
        if last is not None:
            wait = last + policy.min_gap - self._clock.monotonic()
            if wait > 0:
                self._clock.sleep(wait)
        try:
            response = self._transport.get(url, self._headers)
        finally:
            self._last_request_end[source] = self._clock.monotonic()
        if not 200 <= response.status < 300:
            raise HttpStatusError(source, url, response.status)
        return response.body


class HttpxTransport:
    """The real network. Follows redirects; times out after 60 s."""

    def __init__(self) -> None:
        self._client = httpx.Client(follow_redirects=True, timeout=60.0)

    def get(self, url: str, headers: Mapping[str, str]) -> Response:
        try:
            response = self._client.get(url, headers=dict(headers))
        except httpx.HTTPError as e:
            raise FetchError(f"request to {url} failed: {e}") from e
        return Response(response.status_code, response.content)


class SystemClock:
    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)
