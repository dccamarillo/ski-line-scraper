"""`fetch`: download what each Source publishes into the raw cache.

Cache policy, enforced by `FetchSession`:
- index resources (listings such as sitemaps or Backcountry Recon's Index.kml) are
  downloaded again on every run, so new Routes are discovered;
- item resources (one Route or page each) are downloaded only when not yet cached, so
  an interrupted fetch resumes where it stopped;
- with refresh, item resources are downloaded again even when cached;
- an item that fails permanently (a 4xx status other than 408 or 429) is skipped and
  recorded in the cache (see `cache`), logged, and not retried until a refresh; `build`
  treats it as absent and lists it in the report. Any other failure, or any failure of
  an index resource, aborts the fetch (run it again to resume).
"""

import logging
from collections.abc import Sequence

from ski_line_scraper.cache import SourceCache
from ski_line_scraper.config import Config
from ski_line_scraper.http import Clock, FetchPolicy, HttpStatusError, PoliteClient, Transport
from ski_line_scraper.sources import Source, all_sources

log = logging.getLogger(__name__)


class UnknownSourceError(Exception):
    """`fetch --refresh <source>` named a Source that does not exist."""


class FetchSession:
    """What a Source's `fetch` step uses to download, scoped to that Source."""

    def __init__(
        self,
        source: str,
        policy: FetchPolicy,
        client: PoliteClient,
        cache: SourceCache,
        refresh: bool = False,
    ) -> None:
        self._source = source
        self._refresh = refresh
        self._policy = policy
        self._client = client
        self._cache = cache

    def index(self, url: str, key: str) -> bytes:
        """Download an index resource (always), cache it under `key`, return its body."""
        return self._download(url, key)

    def item(self, url: str, key: str) -> bytes | None:
        """Return the cached item under `key`, downloading it first if it is missing.

        When refreshing, download it again even if it is cached. Return None for an item
        that failed permanently, now or on an earlier run (see the module docstring).
        """
        if not self._refresh:
            if self._cache.has(key):
                return self._cache.read(key)
            if self._cache.failure(key) is not None:
                return None
        try:
            return self._download(url, key)
        except HttpStatusError as e:
            if not e.permanent:
                raise
            log.warning("%s: skipped %s: HTTP %d", self._source, url, e.status)
            self._cache.record_failure(key, f"HTTP {e.status} for {url}")
            return None

    def _download(self, url: str, key: str) -> bytes:
        log.info("%s: GET %s", self._source, url)
        body = self._client.get(self._source, self._policy, url)
        self._cache.write(key, body)
        return body


def run_fetch(
    config: Config,
    transport: Transport,
    clock: Clock,
    sources: Sequence[Source] | None = None,
    refresh: bool | str = False,
) -> None:
    """Fetch every Source.

    `refresh` re-downloads cached items too: `True` for every Source, or a Source name
    for that Source only.
    """
    sources = all_sources() if sources is None else sources
    names = [source.name for source in sources]
    if isinstance(refresh, str) and refresh not in names:
        raise UnknownSourceError(f"unknown Source {refresh!r}; known Sources: {', '.join(names)}")
    client = PoliteClient(transport, clock)
    for source in sources:
        cache = SourceCache(config.cache_dir, source.name)
        refreshing = refresh is True or refresh == source.name
        source.fetch(FetchSession(source.name, source.policy, client, cache, refreshing))
        if failures := cache.failures():
            log.warning(
                "%s: %d items failed permanently and are skipped "
                "(`ski-lines fetch --refresh %s` retries them):\n%s",
                source.name,
                len(failures),
                source.name,
                "\n".join(f"  - {key}: {reason}" for key, reason in failures),
            )
