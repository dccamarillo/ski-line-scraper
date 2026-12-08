"""Sources: the third-party websites the tool collects from.

Every Source implements the `Source` protocol. To add one, write a module here and list
an instance in `ALL_SOURCES`; nothing else in the tool needs to change.
"""

from typing import TYPE_CHECKING, Protocol

from ski_line_scraper.cache import SourceCache
from ski_line_scraper.http import FetchPolicy
from ski_line_scraper.model import ParseResult

if TYPE_CHECKING:
    from ski_line_scraper.fetch import FetchSession


class Source(Protocol):
    @property
    def name(self) -> str:
        """Stable slug: the cache directory and the output file name."""
        ...

    @property
    def title(self) -> str:
        """Human name: the CalTopo folder title and the report label."""
        ...

    @property
    def policy(self) -> FetchPolicy:
        """Minimum gap between requests and denylisted URLs, enforced by the HTTP client."""
        ...

    def fetch(self, session: "FetchSession") -> None:
        """Download this Source's raw data through `session`.

        Use `session.index(url, key)` for listings (re-downloaded every run) and
        `session.item(url, key)` for individual Routes or pages (downloaded once). Both
        return the body, so a Source can discover items from what it has fetched.
        """
        ...

    def parse(self, cache: SourceCache) -> ParseResult:
        """Turn this Source's cached raw data into Shapes (plus report notes), offline.

        Every Shape's `key` must be unique within the Source and stable across builds.

        Raises `MissingCacheError` (via `cache.read`) when something has not been fetched.
        """
        ...


def all_sources() -> list[Source]:
    from ski_line_scraper.sources.backcountry_recon import BackcountryRecon
    from ski_line_scraper.sources.front_range_skimo import FrontRangeSkimo
    from ski_line_scraper.sources.powder_project import PowderProject

    return [BackcountryRecon(), PowderProject(), FrontRangeSkimo()]
