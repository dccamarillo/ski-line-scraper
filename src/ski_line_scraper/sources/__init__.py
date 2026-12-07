"""Sources: the third-party websites the tool collects from.

Every Source implements the `Source` protocol. To add one, write a module here and list
an instance in `ALL_SOURCES`; nothing else in the tool needs to change.
"""

from typing import Protocol

from ski_line_scraper.cache import SourceCache
from ski_line_scraper.model import Shape


class Source(Protocol):
    @property
    def name(self) -> str:
        """Stable slug: the cache directory and the output file name."""
        ...

    @property
    def title(self) -> str:
        """Human name: the CalTopo folder title and the report label."""
        ...

    def parse(self, cache: SourceCache) -> list[Shape]:
        """Turn this Source's cached raw data into Shapes, offline.

        Raises `MissingCacheError` (via `cache.read`) when something has not been fetched.
        """
        ...


def all_sources() -> list[Source]:
    from ski_line_scraper.sources.backcountry_recon import BackcountryRecon

    return [BackcountryRecon()]
