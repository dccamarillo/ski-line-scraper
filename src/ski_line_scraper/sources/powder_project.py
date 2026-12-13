"""Powder Project (www.powderproject.com): one GeoJSON Feature per route, from its API.

Collected under ADR-0001: personal use, at least 60 s between requests, never `/ajax*`
(or anything else robots.txt disallows) and never the login-gated GPX download.

Cache keys:
    sitemap.xml             https://www.powderproject.com/sitemap.xml (index)
    sitemap-trails-<n>.xml  each trails sitemap listed in it (index): every route worldwide
                            as https://www.powderproject.com/trail/<id>/<slug>
    routes/<id>.json        https://www.powderproject.com/api/v2/routes/<id> (item)
    pages/<id>.html         the route page https://www.powderproject.com/trail/<id>/<slug>
                            as listed in the sitemap (item), for its statistics and text

Indexes are re-fetched every run; each route's JSON, then its page, is fetched once, so a
crawl (two requests per route, so 34-66 hours for every route worldwide) resumes where
it stopped. Region filtering happens in `build`.

Kinds: a route the API draws as a ride (`drawRide` = 1, surface "Doubletrack") is an
Ascent; every other route (Descents: `drawTrail` = 1, surface "Singletrack") is a
Descent. Each route's start point is also a Trailhead, titled "<route title> trailhead",
that goes to the Region(s) of its route.
A route's description is its page's statistics and text (see `powder_project_pages`),
then the page URL; its Trailhead carries the URL only.

Shape keys: `<id>` for the route and `<id>-trailhead` for its start point.
Routes listed in the sitemaps but not fetched yet are left out and counted in the report.
Routes whose JSON is cached but page is not are kept without text, and counted too.
Routes or pages that failed to download (see `fetch`) are left out the same way, but not
counted: `build` lists them.
"""

import json
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable
from typing import Any

from shapely.geometry import Point, shape
from shapely.geometry.base import BaseGeometry

from ski_line_scraper.cache import SourceCache
from ski_line_scraper.fetch import FetchSession
from ski_line_scraper.http import FetchPolicy
from ski_line_scraper.model import Kind, ParseResult, Shape
from ski_line_scraper.overrides import SourceOverrides
from ski_line_scraper.sources.powder_project_pages import page_text

SITE = "https://www.powderproject.com"
SITEMAP_URL = f"{SITE}/sitemap.xml"
SITEMAP_KEY = "sitemap.xml"

_SITEMAP_NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
_TRAILS_SITEMAP = re.compile(r"/(sitemap-trails-\d+\.xml)$")
_ROUTE_PAGE = re.compile(r"/trail/(\d+)(?:/|$)")


def route_url(route_id: str) -> str:
    return f"{SITE}/api/v2/routes/{route_id}"


def route_key(route_id: str) -> str:
    return f"routes/{route_id}.json"


def page_key(route_id: str) -> str:
    return f"pages/{route_id}.html"


class PowderProject:
    name = "powder-project"
    title = "Powder Project"
    caveat = ""
    matches_route_text = False
    # robots.txt: Crawl-delay 60, plus its Disallow list; the GPX download needs a login.
    policy = FetchPolicy(
        min_gap=60.0,
        denylist=tuple(
            f"*powderproject.com/{path}*"
            for path in (
                "admin",
                "ajax",
                "edit",
                "earth",
                "misc",
                "page-improvements",
                "data",
                "comments",
                "trail/gpx/",
            )
        ),
    )

    def fetch(self, session: FetchSession) -> None:
        for route_id, page_url in _routes(session.index):
            session.item(route_url(route_id), route_key(route_id))
            session.item(page_url, page_key(route_id))

    def parse(self, cache: SourceCache, overrides: SourceOverrides) -> ParseResult:
        shapes: list[Shape] = []
        unfetched = pageless = 0
        for route_id, page_url in _routes(lambda _url, key: cache.read(key)):
            if cache.failure(route_key(route_id)) is not None:
                continue  # failed to download; `build` reports it
            if not cache.has(route_key(route_id)):
                unfetched += 1
                continue
            feature = json.loads(cache.read(route_key(route_id)))
            text = ""
            if cache.has(page_key(route_id)):
                text = page_text(cache.read(page_key(route_id)))
            elif cache.failure(page_key(route_id)) is None:
                pageless += 1
            shapes += _route_shapes(route_id, page_url, feature, text)
        notes = []
        if unfetched:
            notes.append(
                f"{unfetched} routes listed in the sitemaps are not fetched yet "
                "(run `ski-lines fetch` to continue)"
            )
        if pageless:
            notes.append(
                f"{pageless} routes have no text because their pages are not fetched yet "
                "(run `ski-lines fetch` to continue)"
            )
        return ParseResult(shapes=shapes, notes=notes)


def _routes(read: Callable[[str, str], bytes]) -> list[tuple[str, str]]:
    """(route id, page URL) for every route in the trails sitemaps, in sitemap order.

    `read(url, key)` returns the body of the sitemap at `url`, cached under `key`.
    """
    routes: dict[str, str] = {}
    for sitemap in _locs(read(SITEMAP_URL, SITEMAP_KEY)):
        if match := _TRAILS_SITEMAP.search(sitemap):
            for page in _locs(read(sitemap, match.group(1))):
                if (route := _ROUTE_PAGE.search(page)) and route.group(1) not in routes:
                    routes[route.group(1)] = page
    return list(routes.items())


def _locs(xml: bytes) -> list[str]:
    root = ET.fromstring(xml)
    return [(loc.text or "").strip() for loc in root.iterfind(".//s:loc", _SITEMAP_NS)]


def _route_shapes(route_id: str, page_url: str, feature: dict[str, Any], text: str) -> list[Shape]:
    props = feature["properties"]
    title = str(props.get("title") or f"Route {route_id}")
    geometry: BaseGeometry = shape(feature["geometry"])
    kind = Kind.ASCENT if props.get("drawRide") == 1 else Kind.DESCENT
    shapes = [Shape(kind, title, geometry, key=route_id, description=text, url=page_url)]
    lon, lat = props["start"][:2]
    shapes.append(
        Shape(
            Kind.TRAILHEAD,
            f"{title} trailhead",
            Point(lon, lat),
            key=f"{route_id}-trailhead",
            url=page_url,
            follows=route_id,
        )
    )
    return shapes
