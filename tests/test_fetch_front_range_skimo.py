"""Fetch seam, Front Range Skimo: a fake transport serving recorded responses, cache out."""

from pathlib import Path

import pytest

from ski_line_scraper.build import run_build
from ski_line_scraper.config import load_config
from ski_line_scraper.fetch import run_fetch
from ski_line_scraper.sources.front_range_skimo import FrontRangeSkimo
from tests.support import FIXTURE_CACHE, FakeClock, FakeTransport, write_test_config

FIXTURES = FIXTURE_CACHE / "front-range-skimo"
SITE = "https://www.frontrangeskimo.com"
SITEMAP = f"{SITE}/sitemap.xml"
CALTOPO = "https://caltopo.com/api/v1/map/12M99/since/0"
EVANS_KML = "https://www.google.com/maps/d/kml?mid=znBCC7UUSsGY.kGmvwI_qPfks&forcekml=1"
MAHLER_KML = "https://www.google.com/maps/d/kml?mid=1sAzEWpZ16VuCI2R7O0w_GRF_9BY&forcekml=1"


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    write_test_config(tmp_path)
    return tmp_path


def recorded() -> dict[str, bytes]:
    """The recorded responses, by the URL they were downloaded from."""
    files = {
        SITEMAP: "sitemap.xml",
        CALTOPO: "caltopo/12M99.json",
        f"{SITE}/toll": "pages/toll.html",
        f"{SITE}/evans": "pages/evans.html",
        f"{SITE}/mount-mahler": "pages/mount-mahler.html",
        EVANS_KML: "mymaps/znBCC7UUSsGY.kGmvwI_qPfks.kml",
        MAHLER_KML: "mymaps/1sAzEWpZ16VuCI2R7O0w_GRF_9BY.kml",
    }
    return {url: (FIXTURES / key).read_bytes() for url, key in files.items()}


def run_fetch_frsm(workdir: Path, transport: FakeTransport, clock: FakeClock) -> None:
    run_fetch(load_config(workdir / "config.toml"), transport, clock, [FrontRangeSkimo()])


def sitemap(*paths: str) -> bytes:
    urls = "".join(f"<url><loc>{SITE}/{p}</loc></url>" for p in paths)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
    ).encode()


def page(*hrefs: str) -> bytes:
    links = "".join(f'<a class="sqs-block-image-link" href="{h}">map</a>' for h in hrefs)
    return f"<html><body><main>{links}</main></body></html>".encode()


def test_fetch_then_build_gets_the_caltopo_map_peak_pages_and_their_my_maps(
    workdir: Path,
) -> None:
    clock = FakeClock()
    transport = FakeTransport(clock, recorded())
    config = load_config(workdir / "config.toml")

    run_fetch_frsm(workdir, transport, clock)
    report = run_build(config, [FrontRangeSkimo()])

    # No -old pages and no blog; the Drive link on Mount Mahler leads to its My Maps KML.
    assert transport.urls == [
        SITEMAP,
        CALTOPO,
        f"{SITE}/toll",
        f"{SITE}/evans",
        EVANS_KML,
        f"{SITE}/mount-mahler",
        MAHLER_KML,
    ]
    assert report.splitlines()[0] == (
        "Colorado / Front Range Skimo: 12 Descent, 8 Ascent, 5 Trailhead, 3 Landmark"
    )


def test_duplicate_and_non_peak_pages_are_skipped_and_denylisted_paths_never_requested(
    workdir: Path,
) -> None:
    clock = FakeClock()
    responses = recorded()
    responses[SITEMAP] = sitemap(
        "toll",
        "toll-old",
        "toll2",  # numbered duplicate of toll
        "coon-hill",
        "coon-hill-1",  # numbered duplicate of coon-hill
        "unnamed-12671",  # a number, but no "unnamed" page: a peak
        "contact",
        "blog-1",
        "blog-1/2014/5/7/welcome",
        "api/commerce/x",
        "toll?format=json",
        "search",
        "",
    )
    for slug in ("toll", "coon-hill", "unnamed-12671"):
        responses[f"{SITE}/{slug}"] = page()
    transport = FakeTransport(clock, responses)

    run_fetch_frsm(workdir, transport, clock)

    assert transport.urls == [
        SITEMAP,
        CALTOPO,
        f"{SITE}/toll",
        f"{SITE}/coon-hill",
        f"{SITE}/unnamed-12671",
    ]


def test_each_my_maps_id_is_fetched_once_however_it_is_linked(workdir: Path) -> None:
    clock = FakeClock()
    responses = recorded()
    responses[SITEMAP] = sitemap("a", "b", "c")
    responses[f"{SITE}/a"] = page("https://www.google.com/maps/d/viewer?mid=MID1&ll=40,-105")
    responses[f"{SITE}/b"] = page("https://drive.google.com/open?id=MID1&amp;usp=sharing")
    responses[f"{SITE}/c"] = page("https://www.google.com/maps/d/u/0/edit?mid=MID2")
    for mid in ("MID1", "MID2"):
        responses[f"https://www.google.com/maps/d/kml?mid={mid}&forcekml=1"] = b"<kml/>"
    transport = FakeTransport(clock, responses)

    run_fetch_frsm(workdir, transport, clock)

    assert transport.urls[2:] == [
        f"{SITE}/a",
        "https://www.google.com/maps/d/kml?mid=MID1&forcekml=1",
        f"{SITE}/b",
        f"{SITE}/c",
        "https://www.google.com/maps/d/kml?mid=MID2&forcekml=1",
    ]


def test_a_dead_peak_page_or_my_maps_is_skipped_and_the_rest_still_fetched_and_built(
    workdir: Path,
) -> None:
    clock = FakeClock()
    responses = recorded()
    del responses[f"{SITE}/evans"]
    del responses[MAHLER_KML]
    transport = FakeTransport(clock, responses)

    run_fetch_frsm(workdir, transport, clock)
    report = run_build(load_config(workdir / "config.toml"), [FrontRangeSkimo()])

    # Evans's My Maps is linked from the dead page only, so it is never requested.
    assert transport.urls == [
        SITEMAP,
        CALTOPO,
        f"{SITE}/toll",
        f"{SITE}/evans",
        f"{SITE}/mount-mahler",
        MAHLER_KML,
    ]
    assert (
        "  - pages/evans.html not downloaded: HTTP 404 for https://www.frontrangeskimo.com/evans"
        in report
    )
    assert "  - mymaps/1sAzEWpZ16VuCI2R7O0w_GRF_9BY.kml not downloaded: HTTP 404" in report
