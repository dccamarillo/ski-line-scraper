"""Fetch seam: a scripted fake HTTP transport and a fake clock in, cache contents out."""

from pathlib import Path

import pytest

from ski_line_scraper.build import run_build
from ski_line_scraper.cache import SourceCache
from ski_line_scraper.config import load_config
from ski_line_scraper.fetch import FetchSession, UnknownSourceError, run_fetch
from ski_line_scraper.http import DeniedPathError, FetchError, FetchPolicy
from ski_line_scraper.model import ParseResult
from ski_line_scraper.overrides import SourceOverrides
from ski_line_scraper.sources.backcountry_recon import BackcountryRecon
from tests.support import (
    BCR_INDEX_URL,
    FIXTURE_CACHE,
    NETWORK_ERROR,
    FakeClock,
    FakeTransport,
    write_test_config,
)

BCR = "https://www.backcountryrecon.com"
BCR_PAGES = FIXTURE_CACHE / "backcountry-recon" / "pages"


class ListingSource:
    """A minimal Source: its index is a list of item URLs, one per line."""

    name = "listing"
    title = "Listing"
    caveat = ""
    matches_route_text = False
    index_url = "https://listing.example/index.txt"

    def __init__(self, min_gap: float = 0.0, denylist: tuple[str, ...] = ()) -> None:
        self.policy = FetchPolicy(min_gap=min_gap, denylist=denylist)

    def fetch(self, session: FetchSession) -> None:
        index = session.index(self.index_url, "index.txt")
        for url in index.decode().split():
            session.item(url, "items/" + url.rsplit("/", 1)[-1])

    def parse(self, cache: SourceCache, overrides: SourceOverrides) -> ParseResult:
        return ParseResult(shapes=[])


def listing(*items: str, index_url: str = ListingSource.index_url) -> dict[str, bytes]:
    responses = {index_url: "\n".join(items).encode()}
    responses.update({url: f"body of {url}".encode() for url in items})
    return responses


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    write_test_config(tmp_path)
    return tmp_path


def test_fetch_then_build_produces_colorado_backcountry_recon(workdir: Path) -> None:
    clock = FakeClock()
    index_kml = (FIXTURE_CACHE / "backcountry-recon" / "Index.kml").read_bytes()
    pages = {
        f"{BCR}/{path.relative_to(BCR_PAGES).with_suffix('')}/": path.read_bytes()
        for path in BCR_PAGES.rglob("*.html")
    }
    transport = FakeTransport(clock, {BCR_INDEX_URL: index_kml, **pages})
    config = load_config(workdir / "config.toml")

    run_fetch(config, transport, clock, [BackcountryRecon()])
    report = run_build(config, [BackcountryRecon()])

    assert transport.urls == [
        BCR_INDEX_URL,
        f"{BCR}/colorado/loveland-pass/dogleg/",
        f"{BCR}/colorado/elk-mountains/aspen/maroon-bowl/",
        f"{BCR}/wyoming/snake-river-range/teton-pass-south/avalanche-bowl/",
    ]
    assert (workdir / "cache" / "backcountry-recon" / "Index.kml").read_bytes() == index_kml
    assert report.splitlines()[0] == "Colorado / Backcountry Recon: 2 Descent, 1 Hazard, 3 Landmark"


def test_requests_carry_a_browser_user_agent(workdir: Path) -> None:
    clock = FakeClock()
    transport = FakeTransport(clock, {BCR_INDEX_URL: b"<kml/>"})

    run_fetch(load_config(workdir / "config.toml"), transport, clock, [BackcountryRecon()])

    user_agent = transport.log[0].headers["User-Agent"]
    assert user_agent.startswith("Mozilla/5.0")
    assert "Chrome/" in user_agent


def test_index_is_refetched_every_run_and_items_only_once(workdir: Path) -> None:
    clock = FakeClock()
    config = load_config(workdir / "config.toml")
    a, b, c = (f"https://listing.example/{n}" for n in "abc")

    first = FakeTransport(clock, listing(a, b))
    run_fetch(config, first, clock, [ListingSource()])
    second = FakeTransport(clock, listing(a, b, c))
    run_fetch(config, second, clock, [ListingSource()])

    assert first.urls == [ListingSource.index_url, a, b]
    assert second.urls == [ListingSource.index_url, c]
    cached = workdir / "cache" / "listing"
    assert (cached / "index.txt").read_text() == f"{a}\n{b}\n{c}"
    assert (cached / "items" / "c").read_text() == f"body of {c}"


def test_requests_to_one_source_are_spaced_by_its_minimum_gap(workdir: Path) -> None:
    clock = FakeClock()
    transport = FakeTransport(
        clock, listing("https://listing.example/a", "https://listing.example/b")
    )

    run_fetch(load_config(workdir / "config.toml"), transport, clock, [ListingSource(min_gap=60)])

    assert [r.at for r in transport.log] == [1000.0, 1060.0, 1120.0]


def test_denylisted_paths_are_never_requested(workdir: Path) -> None:
    clock = FakeClock()
    allowed = "https://listing.example/trail/1"
    denied = "https://listing.example/ajax/trail/2"
    transport = FakeTransport(clock, listing(allowed, denied))
    source = ListingSource(denylist=("listing.example/ajax*",))

    with pytest.raises(DeniedPathError, match="ajax/trail/2"):
        run_fetch(load_config(workdir / "config.toml"), transport, clock, [source])

    assert denied not in transport.urls
    assert allowed in transport.urls


def test_a_permanently_failing_item_is_skipped_recorded_and_not_retried(
    workdir: Path, caplog: pytest.LogCaptureFixture
) -> None:
    clock = FakeClock()
    config = load_config(workdir / "config.toml")
    gone, kept = "https://listing.example/gone", "https://listing.example/kept"
    published = listing(gone, kept)
    del published[gone]  # the item is listed but answers 404

    first = FakeTransport(clock, published)
    run_fetch(config, first, clock, [ListingSource()])
    second = FakeTransport(clock, published)
    run_fetch(config, second, clock, [ListingSource()])

    assert first.urls == [ListingSource.index_url, gone, kept]
    assert second.urls == [ListingSource.index_url]
    assert not (workdir / "cache" / "listing" / "items" / "gone").exists()
    assert (workdir / "cache" / "listing" / "items" / "kept").exists()
    assert f"listing: skipped {gone}: HTTP 404" in caplog.text


def test_refresh_retries_a_recorded_failed_item(workdir: Path) -> None:
    clock = FakeClock()
    config = load_config(workdir / "config.toml")
    gone = "https://listing.example/gone"
    published = listing(gone)
    run_fetch(
        config,
        FakeTransport(clock, {ListingSource.index_url: gone.encode()}),
        clock,
        [ListingSource()],
    )

    transport = FakeTransport(clock, published)
    run_fetch(config, transport, clock, [ListingSource()], refresh=True)

    assert transport.urls == [ListingSource.index_url, gone]
    assert (workdir / "cache" / "listing" / "items" / "gone").read_text() == f"body of {gone}"


@pytest.mark.parametrize("failure", [NETWORK_ERROR, 408, 429, 500, 503])
def test_a_transient_failure_is_retried_with_backoff_and_the_fetch_carries_on(
    workdir: Path, failure: int
) -> None:
    clock = FakeClock()
    config = load_config(workdir / "config.toml")
    item = "https://listing.example/busy"
    transport = FakeTransport(clock, listing(item), flaky={item: [failure, failure]})

    run_fetch(config, transport, clock, [ListingSource()])

    assert transport.urls == [ListingSource.index_url, item, item, item]
    attempts = [r.at for r in transport.log if r.url == item]
    first_wait, second_wait = attempts[1] - attempts[0], attempts[2] - attempts[1]
    assert first_wait >= 30
    assert second_wait > first_wait
    assert (workdir / "cache" / "listing" / "items" / "busy").read_text() == f"body of {item}"


@pytest.mark.parametrize("status", [429, 500, 503])
def test_a_transient_item_failure_that_outlasts_the_retries_aborts_and_is_retried_next_run(
    workdir: Path, status: int
) -> None:
    clock = FakeClock()
    config = load_config(workdir / "config.toml")
    item = "https://listing.example/busy"
    transport = FakeTransport(clock, listing(item), statuses={item: status})

    with pytest.raises(FetchError, match=str(status)):
        run_fetch(config, transport, clock, [ListingSource()])

    assert 3 <= transport.urls.count(item) <= 6

    again = FakeTransport(clock, listing(item))
    run_fetch(config, again, clock, [ListingSource()])
    assert again.urls == [ListingSource.index_url, item]


def test_a_failing_index_aborts_the_fetch(workdir: Path) -> None:
    clock = FakeClock()
    transport = FakeTransport(clock, {})

    with pytest.raises(FetchError, match="404"):
        run_fetch(load_config(workdir / "config.toml"), transport, clock, [ListingSource()])

    assert transport.urls == [ListingSource.index_url]


class OtherListingSource(ListingSource):
    name = "other"
    index_url = "https://other.example/index.txt"


def test_refresh_re_requests_every_cached_item_of_every_source(workdir: Path) -> None:
    clock = FakeClock()
    config = load_config(workdir / "config.toml")
    a, b = "https://listing.example/a", "https://listing.example/b"
    x = "https://other.example/x"
    sources = [ListingSource(), OtherListingSource()]
    published = listing(a, b) | listing(x, index_url=OtherListingSource.index_url)
    run_fetch(config, FakeTransport(clock, published), clock, sources)

    responses = published | {a: b"updated a"}
    transport = FakeTransport(clock, responses)
    run_fetch(config, transport, clock, sources, refresh=True)

    assert transport.urls == [ListingSource.index_url, a, b, OtherListingSource.index_url, x]
    assert (workdir / "cache" / "listing" / "items" / "a").read_text() == "updated a"


def test_refresh_one_source_re_requests_only_that_sources_items(workdir: Path) -> None:
    clock = FakeClock()
    config = load_config(workdir / "config.toml")
    a, x = "https://listing.example/a", "https://other.example/x"
    sources = [ListingSource(), OtherListingSource()]
    published = listing(a) | listing(x, index_url=OtherListingSource.index_url)
    run_fetch(config, FakeTransport(clock, published), clock, sources)

    transport = FakeTransport(clock, published)
    run_fetch(config, transport, clock, sources, refresh="other")

    assert transport.urls == [ListingSource.index_url, OtherListingSource.index_url, x]


def test_refresh_of_an_unknown_source_fails_before_any_request(workdir: Path) -> None:
    clock = FakeClock()
    transport = FakeTransport(clock, listing())
    config = load_config(workdir / "config.toml")

    with pytest.raises(UnknownSourceError, match="'nope'.*listing, other"):
        run_fetch(config, transport, clock, [ListingSource(), OtherListingSource()], refresh="nope")

    assert transport.urls == []


def bcr_index(*links: str) -> bytes:
    """A minimal Index.kml: one point placemark per link ("" for no description)."""
    placemarks = "".join(
        f"<Placemark><name>P{n}</name>"
        + (
            f'<description><![CDATA[<a href="{link}">- More Info -</a>]]></description>'
            if link
            else ""
        )
        + "<Point><coordinates>-105.9,39.6,0</coordinates></Point></Placemark>"
        for n, link in enumerate(links)
    )
    return (
        f'<kml xmlns="http://www.opengis.net/kml/2.2"><Document>{placemarks}</Document></kml>'
    ).encode()


def test_backcountry_recon_zone_pages_are_fetched_once_each_politely(workdir: Path) -> None:
    clock = FakeClock()
    config = load_config(workdir / "config.toml")
    neva = f"{BCR}/colorado/front-range/mt-neva/"
    juliet_link = "http://www.backcountryrecon.com/colorado/front-range/mt-neva/"
    desdemona_link = "https://www.backcountryrecon.com/colorado/front-range/mt-neva"
    dumps = f"{BCR}/colorado/front-range/loveland-pass/mine-dumps/"
    index = bcr_index(juliet_link, "", desdemona_link, dumps)
    responses = {BCR_INDEX_URL: index, neva: b"<p>neva</p>", dumps: b"<p>dumps</p>"}

    first = FakeTransport(clock, responses)
    run_fetch(config, first, clock, [BackcountryRecon()])
    second = FakeTransport(clock, responses)
    run_fetch(config, second, clock, [BackcountryRecon()])

    assert first.urls == [BCR_INDEX_URL, neva, dumps]
    assert [r.at for r in first.log] == [1000.0, 1005.0, 1010.0]
    assert second.urls == [BCR_INDEX_URL]
    cached = workdir / "cache" / "backcountry-recon" / "pages" / "colorado" / "front-range"
    assert (cached / "mt-neva.html").read_bytes() == b"<p>neva</p>"
    assert (cached / "loveland-pass" / "mine-dumps.html").read_bytes() == b"<p>dumps</p>"


def test_backcountry_recon_old_style_links_fetch_the_full_path_page_once(workdir: Path) -> None:
    clock = FakeClock()
    config = load_config(workdir / "config.toml")
    full = f"{BCR}/colorado/elk-mountains/aspen/maroon-bowl/"
    old = f"{BCR}/colorado/aspen/maroon-bowl/"
    responses = {BCR_INDEX_URL: bcr_index(old, full), full: b"<p>maroon</p>"}

    transport = FakeTransport(clock, responses)
    run_fetch(config, transport, clock, [BackcountryRecon()])

    assert transport.urls == [BCR_INDEX_URL, full]
