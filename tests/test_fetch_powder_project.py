"""Fetch seam for Powder Project: fake transport serving recorded responses, fake clock."""

from collections.abc import Mapping
from pathlib import Path

import pytest

from ski_line_scraper.build import run_build
from ski_line_scraper.config import load_config
from ski_line_scraper.fetch import run_fetch
from ski_line_scraper.http import Response
from ski_line_scraper.sources.powder_project import PowderProject
from tests.support import FIXTURE_CACHE, write_test_config
from tests.test_fetch import FakeClock, FakeTransport

PP = "https://www.powderproject.com"
CACHED = FIXTURE_CACHE / "powder-project"
ROUTE_PAGES = {
    "7000143": f"{PP}/trail/7000143/dragontail-couloir",
    "7000295": f"{PP}/trail/7000295/central-gully",
    "7000857": f"{PP}/trail/7000857/mt-rainier-south-face-via-fuhrer-finger",
    "7000858": f"{PP}/trail/7000858/torreys-peak",
    "9900001": f"{PP}/trail/9900001/border-chute",
}
ROUTE_IDS = list(ROUTE_PAGES)
# Recorded pages where we have them; a stand-in page for the others.
STAND_IN_PAGE = b"<html><body><h1 id='trail-title'>Stand-in</h1></body></html>"


def site() -> dict[str, bytes]:
    """The recorded responses: the sitemap index, two trails sitemaps, five routes and
    their pages."""
    responses = {
        f"{PP}/sitemap.xml": (CACHED / "sitemap.xml").read_bytes(),
        f"{PP}/sitemap-trails-0.xml": (CACHED / "sitemap-trails-0.xml").read_bytes(),
        f"{PP}/sitemap-trails-1.xml": (CACHED / "sitemap-trails-1.xml").read_bytes(),
    }
    for route_id in ROUTE_IDS:
        responses[f"{PP}/api/v2/routes/{route_id}"] = (
            CACHED / "routes" / f"{route_id}.json"
        ).read_bytes()
        page = CACHED / "pages" / f"{route_id}.html"
        responses[ROUTE_PAGES[route_id]] = page.read_bytes() if page.exists() else STAND_IN_PAGE
    return responses


INDEX_URLS = [f"{PP}/sitemap.xml", f"{PP}/sitemap-trails-0.xml", f"{PP}/sitemap-trails-1.xml"]
# Each route's JSON, then its page.
ROUTE_URLS = [
    url
    for route_id in ROUTE_IDS
    for url in (f"{PP}/api/v2/routes/{route_id}", ROUTE_PAGES[route_id])
]


class Interrupted(Exception):
    pass


class InterruptingTransport(FakeTransport):
    """Like FakeTransport, but the request after `allowed` requests is interrupted."""

    allowed = 0

    def get(self, url: str, headers: Mapping[str, str]) -> Response:
        if len(self.log) >= self.allowed:
            raise Interrupted(url)
        return super().get(url, headers)


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    write_test_config(tmp_path)
    return tmp_path


def fetch(workdir: Path, transport: FakeTransport) -> None:
    run_fetch(load_config(workdir / "config.toml"), transport, transport.clock, [PowderProject()])


def test_discovers_routes_from_the_trails_sitemaps_and_fetches_each_and_its_page(
    workdir: Path,
) -> None:
    transport = FakeTransport(FakeClock(), site())

    fetch(workdir, transport)

    assert transport.urls == INDEX_URLS + ROUTE_URLS
    cached = workdir / "cache" / "powder-project"
    for route_id in ROUTE_IDS:
        assert (cached / "routes" / f"{route_id}.json").read_bytes() == (
            CACHED / "routes" / f"{route_id}.json"
        ).read_bytes()
    assert (cached / "pages" / "7000858.html").read_bytes() == (
        CACHED / "pages" / "7000858.html"
    ).read_bytes()
    report = run_build(load_config(workdir / "config.toml"), [PowderProject()])
    assert report == "Colorado / Powder Project: 1 Descent, 1 Ascent, 2 Trailhead\n"


def test_a_second_fetch_downloads_route_pages_only_once(workdir: Path) -> None:
    transport = FakeTransport(FakeClock(), site())

    fetch(workdir, transport)
    fetch(workdir, transport)

    assert transport.urls == INDEX_URLS + ROUTE_URLS + INDEX_URLS


def test_requests_are_at_least_60_seconds_apart(workdir: Path) -> None:
    clock = FakeClock()
    transport = FakeTransport(clock, site())

    fetch(workdir, transport)

    times = [r.at for r in transport.log]
    assert len(times) == 13
    assert all(later - earlier >= 60 for earlier, later in zip(times, times[1:], strict=False))


def test_an_interrupted_fetch_resumes_without_refetching_cached_routes(workdir: Path) -> None:
    clock = FakeClock()
    first = InterruptingTransport(clock, site())
    first.allowed = 6  # the three sitemaps, a route and its page, a route, then interrupted

    with pytest.raises(Interrupted):
        fetch(workdir, first)
    second = FakeTransport(clock, site())
    fetch(workdir, second)

    assert first.urls == INDEX_URLS + ROUTE_URLS[:3]
    assert second.urls == INDEX_URLS + ROUTE_URLS[3:]


def test_never_requests_ajax_or_the_gpx_download(workdir: Path) -> None:
    transport = FakeTransport(FakeClock(), site())

    fetch(workdir, transport)
    fetch(workdir, transport)

    assert transport.urls
    assert not [u for u in transport.urls if "/ajax" in u or "/trail/gpx/" in u]
    policy = PowderProject.policy
    assert policy.denies(f"{PP}/ajax/public/trail/7000143")
    assert policy.denies(f"{PP}/trail/gpx/7000143")
    assert policy.denies("https://powderproject.com/ajax?x=1")
    assert not policy.denies(f"{PP}/api/v2/routes/7000143")
