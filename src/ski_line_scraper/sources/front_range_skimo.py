"""Front Range Skimo (www.frontrangeskimo.com): a CalTopo map plus Google My Maps.

Geometry comes from two kinds of map, both linked from the "+ MAPS & PICTURES" section of
each peak page:
- the shared CalTopo map 12M99, read through CalTopo's public map-read endpoint;
- a Google My Maps map per peak on some pages, linked either as a My Maps URL
  (``google.com/maps/d/edit?mid=<mid>``) or as a Drive URL (``drive.google.com/open?id=<mid>``,
  which redirects to the My Maps editor: the Drive id *is* the My Maps id). Each is read
  through the My Maps KML export.

Cache keys:
    sitemap.xml          https://www.frontrangeskimo.com/sitemap.xml (index)
    caltopo/12M99.json   https://caltopo.com/api/v1/map/12M99/since/0 (index)
    pages/<slug>.html    https://www.frontrangeskimo.com/<slug> (item, one per peak page)
    mymaps/<mid>.kml     https://www.google.com/maps/d/kml?mid=<mid>&forcekml=1 (item)

Peak pages are the sitemap's top-level pages, minus `-old` pages, numbered duplicates
(``bancroft2``, ``coon-hill-1``: a trailing number on a slug that exists without it), the
blog and a few known non-peak pages.

Kinds:
- lines are Descents, except approach and exit lines, which are Ascents: a title naming
  an approach, exit, ascent, climb, trail or road; CalTopo's chevron line pattern (the one
  the map uses for every approach); or a red My Maps line (blue lines are descents);
- markers are Trailheads when they are parking (CalTopo's "circle-p" symbol) or named as a
  trailhead or parking, otherwise Landmarks (e.g. summits);
- polygons, which neither map uses so far, are Zones.

CalTopo folders (named after Zones, e.g. "Indian Peaks - Blue Lake Zone") have no geometry
and are not written; they, and the peak pages linking to a shape's map, are kept on each
`DrawnShape` as context for matching shapes to route text.

Route text (see `front_range_skimo_routes`) is matched to Descents by `match_routes`:
matched shapes get the route's full text and its peak page URL, unmatched Descents keep
their title only, and both unmatched shapes and unmatched route text go in the report.
Match overrides (``[front-range-skimo.match]`` in the overrides file: shape key -> route
id ``<page slug>#<number>``, or "" for no match) win.

Shape keys: ``caltopo/<feature id>`` for the CalTopo map (CalTopo's own stable id), and
``mymaps/<mid>/<slug>-<hash>`` for My Maps, where `slug` is the placemark name lowercased
with every run of non-alphanumerics replaced by "-" ("shape" if empty) and `hash` the first
8 hex digits of the SHA-1 of the geometry's WKT rounded to 6 decimals. Duplicate keys get
"-2", "-3", ... in document order.
"""

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, urlsplit

import shapely
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry

from ski_line_scraper.cache import SourceCache
from ski_line_scraper.fetch import FetchSession
from ski_line_scraper.http import FetchPolicy
from ski_line_scraper.model import Kind, ParseResult, Shape
from ski_line_scraper.overrides import SourceOverrides
from ski_line_scraper.sources.front_range_skimo_routes import (
    RouteText,
    name_score,
    parse_peak_text,
    peak_words,
    shape_number_and_name,
    words,
)

HOST = "www.frontrangeskimo.com"
SITEMAP_URL = f"https://{HOST}/sitemap.xml"
SITEMAP_KEY = "sitemap.xml"
CALTOPO_MAP_ID = "12M99"

# Top-level pages that are not about a peak.
_NON_PEAK_PAGES = frozenset(
    {
        "blog",
        "conditions",
        "contact",
        "frskimo",
        "guidebooks",
        "how-to-use-website",
        "latest",
        "resources",
        "warning",
        "welcome",
        "work",
    }
)

_KML = "{http://www.opengis.net/kml/2.2}"
_SITEMAP = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
_MID = re.compile(r"[A-Za-z0-9._-]+")
_ASCENT_WORDS = re.compile(r"\b(approach|exit|ascent|climb|trail|road)\b", re.IGNORECASE)
_TRAILHEAD_WORDS = re.compile(r"\b(trailhead|parking|th)\b", re.IGNORECASE)
# CalTopo's chevron line pattern; every approach line on map 12M99 is drawn with it.
_CALTOPO_CHEVRONS = "M-5 5L0 -5M5 5L0 -5"


def caltopo_url(map_id: str) -> str:
    return f"https://caltopo.com/api/v1/map/{map_id}/since/0"


def caltopo_key(map_id: str) -> str:
    return f"caltopo/{map_id}.json"


def page_url(slug: str) -> str:
    return f"https://{HOST}/{slug}"


def page_key(slug: str) -> str:
    return f"pages/{slug}.html"


def my_maps_url(mid: str) -> str:
    return f"https://www.google.com/maps/d/kml?mid={mid}&forcekml=1"


def my_maps_key(mid: str) -> str:
    return f"mymaps/{mid}.kml"


@dataclass(frozen=True)
class PeakPage:
    """A peak page: the maps its "+ MAPS & PICTURES" section links to, and its routes."""

    slug: str
    url: str
    caltopo_maps: tuple[str, ...]
    my_maps: tuple[str, ...]
    peak: str = ""
    routes: tuple[RouteText, ...] = ()


@dataclass(frozen=True)
class DrawnShape:
    """A Shape plus where it was drawn, the context for matching it to route text.

    `pages` are the peak pages linking to the map the shape is on (for the shared CalTopo
    map, every page linking to it); `folder` is its CalTopo folder title, if any.
    `shared_map` is true for the shared CalTopo map, which draws many peaks however few
    pages link to it.
    """

    shape: Shape
    pages: tuple[PeakPage, ...]
    folder: str | None = None
    shared_map: bool = False


class FrontRangeSkimo:
    name = "front-range-skimo"
    title = "Front Range Skimo"
    # robots.txt has no crawl delay; stay modest. Its disallowed paths are denylisted.
    policy = FetchPolicy(
        min_gap=5.0,
        denylist=(
            f"{HOST}/api/*",
            f"{HOST}/static/*",
            f"{HOST}/config*",
            f"{HOST}/search*",
            f"{HOST}/account*",
            f"{HOST}/*format=json*",
            f"{HOST}/*format=page-context*",
            f"{HOST}/*format=main-content*",
        ),
    )

    def fetch(self, session: FetchSession) -> None:
        sitemap = session.index(SITEMAP_URL, SITEMAP_KEY)
        session.index(caltopo_url(CALTOPO_MAP_ID), caltopo_key(CALTOPO_MAP_ID))
        fetched: set[str] = set()
        for slug in peak_slugs(sitemap):
            if self.policy.denies(page_url(slug)):
                continue
            page = parse_page(slug, session.item(page_url(slug), page_key(slug)))
            for mid in page.my_maps:
                if mid not in fetched:
                    fetched.add(mid)
                    session.item(my_maps_url(mid), my_maps_key(mid))

    def parse(self, cache: SourceCache, overrides: SourceOverrides) -> ParseResult:
        pages = self.pages(cache)
        drawn, notes = self.drawn_shapes(cache, pages)
        matches = match_routes(drawn, pages, overrides.matches)
        shapes = [matches.apply(drawn_shape.shape) for drawn_shape in drawn]
        notes += matches.notes
        return ParseResult(shapes=shapes, notes=notes)

    def pages(self, cache: SourceCache) -> list[PeakPage]:
        """Every peak page in the sitemap, with its maps and routes."""
        return [
            parse_page(slug, cache.read(page_key(slug)))
            for slug in peak_slugs(cache.read(SITEMAP_KEY))
            if not self.policy.denies(page_url(slug))
        ]

    def drawn_shapes(
        self, cache: SourceCache, pages: Sequence[PeakPage] | None = None
    ) -> tuple[list[DrawnShape], list[str]]:
        """Every shape on the CalTopo map and the linked My Maps, with its context."""
        pages = self.pages(cache) if pages is None else pages
        notes: list[str] = []
        caltopo_pages = tuple(p for p in pages if CALTOPO_MAP_ID in p.caltopo_maps)
        drawn = _caltopo_shapes(cache.read(caltopo_key(CALTOPO_MAP_ID)), caltopo_pages, notes)
        mids = list(dict.fromkeys(mid for p in pages for mid in p.my_maps))
        for mid in mids:
            linking = tuple(p for p in pages if mid in p.my_maps)
            drawn += _my_maps_shapes(mid, cache.read(my_maps_key(mid)), linking, notes)
        return _unique_keys(drawn), notes


def peak_slugs(sitemap: bytes) -> list[str]:
    """The peak pages' slugs, in sitemap order; see the module docstring."""
    slugs: list[str] = []
    for loc in ET.fromstring(sitemap).iter(f"{_SITEMAP}loc"):
        parts = urlsplit((loc.text or "").strip())
        slug = parts.path.strip("/")
        if parts.netloc == HOST and not parts.query and re.fullmatch(r"[a-z0-9-]+", slug):
            slugs.append(slug)
    present = set(slugs)

    def is_peak(slug: str) -> bool:
        unnumbered = re.sub(r"-?\d+$", "", slug)
        return not (
            slug.endswith("-old")
            or slug in _NON_PEAK_PAGES
            or slug.startswith("blog-")
            or (unnumbered != slug and unnumbered in present)
        )

    return list(dict.fromkeys(s for s in slugs if is_peak(s)))


def parse_page(slug: str, html: bytes) -> PeakPage:
    links = _Links()
    links.feed(html.decode("utf-8", errors="replace"))
    caltopo: list[str] = []
    my_maps: list[str] = []
    for href in links.hrefs:
        parts = urlsplit(href)
        query = parse_qs(parts.query)
        host = parts.netloc.lower()
        if host.endswith("caltopo.com") and (m := re.fullmatch(r"/m/(\w+)/?", parts.path)):
            caltopo.append(m.group(1))
        elif host.endswith("google.com") and parts.path.startswith("/maps/d/"):
            my_maps += query.get("mid", [])[:1]
        elif host == "drive.google.com":
            my_maps += query.get("id", [])[:1]
    text = parse_peak_text(slug, page_url(slug), html)
    return PeakPage(
        slug=slug,
        url=page_url(slug),
        caltopo_maps=tuple(dict.fromkeys(caltopo)),
        my_maps=tuple(dict.fromkeys(mid for mid in my_maps if _MID.fullmatch(mid))),
        peak=text.peak,
        routes=text.routes,
    )


@dataclass(frozen=True)
class RouteMatches:
    """The outcome of matching shapes to route text.

    `by_shape` maps a matched shape's key to its route; `unmatched_shapes` are the keys of
    Descents left without one; `unmatched_routes` the routes no shape matched; `notes`
    the report lines for all of it.
    """

    by_shape: dict[str, RouteText]
    unmatched_shapes: list[str]
    unmatched_routes: list[RouteText]
    notes: list[str]

    def apply(self, shape: Shape) -> Shape:
        """`shape` with its matched route's text and page URL, or title-only if unmatched."""
        route = self.by_shape.get(shape.key)
        if route is not None:
            return replace(shape, description=route.text, url=route.page_url)
        if shape.key in self.unmatched_shapes:
            return replace(shape, description="", url=None)
        return shape


def match_routes(
    drawn: Sequence[DrawnShape],
    pages: Sequence[PeakPage],
    overrides: Mapping[str, str | None] | None = None,
) -> RouteMatches:
    """Match each Descent to a route on its own peak; `overrides` win for any shape.

    A shape's candidates are the routes on the pages linking to its map. On a My Maps map
    linked from one page only, the route name alone must agree (a leading route number, as
    in "3 - Diamond", must equal the route's). On the shared CalTopo map, or a map linked
    from several pages, a page is a candidate only if the shape's title or CalTopo folder
    names its peak ("Mount Toll Southeast Face"), so generic names such as "South Chute"
    never match another peak's route. The best-scoring route wins; a tie is no match.

    `overrides` maps a shape key to a route id (``<page slug>#<number>``) to force that
    match, or to None to force no match. Overrides naming a route no page has, or a shape
    key no shape has, are reported.
    """
    overrides = overrides or {}
    routes = {r.id: r for page in pages for r in page.routes}
    by_shape: dict[str, RouteText] = {}
    unmatched: list[str] = []
    notes: list[str] = []
    for drawn_shape in drawn:
        key = drawn_shape.shape.key
        if key in overrides:
            forced = overrides[key]
            if forced is None:
                route = None
            elif (route := routes.get(forced)) is None:
                notes.append(f"match override [{key}] = {forced}: names no route")
        elif drawn_shape.shape.kind is Kind.DESCENT:
            route = _best_route(drawn_shape)
        else:
            continue
        if route is None:
            unmatched.append(key)
            notes.append(f"unmatched shape: {drawn_shape.shape.title} [{key}]")
        else:
            by_shape[key] = route
    keys = {drawn_shape.shape.key for drawn_shape in drawn}
    notes += [
        f"match override [{key}] = {forced or '""'}: matches no shape"
        for key, forced in overrides.items()
        if key not in keys
    ]
    matched = {r.id for r in by_shape.values()}
    unmatched_routes = [r for r in routes.values() if r.id not in matched]
    notes += [f"unmatched route text: {r.name} [{r.id}]" for r in unmatched_routes]
    return RouteMatches(by_shape, unmatched, unmatched_routes, notes)


def _best_route(drawn_shape: DrawnShape) -> RouteText | None:
    number, name = shape_number_and_name(drawn_shape.shape.title)
    context = set(words(drawn_shape.shape.title)) | set(words(drawn_shape.folder or ""))
    shared = drawn_shape.shared_map or len(drawn_shape.pages) > 1
    scored: list[tuple[float, RouteText]] = []
    for page in drawn_shape.pages:
        peak = peak_words(page.peak)
        if shared and not (peak and peak <= context):
            continue
        shape_name = [w for w in words(name) if w not in peak | {"mount"}]
        for route in page.routes:
            if number is not None and number != route.number:
                continue
            route_name = [w for w in words(route.name) if w not in peak | {"mount"}]
            if (score := name_score(shape_name, route_name)) > 0:
                scored.append((score, route))
    if not scored:
        return None
    best = max(score for score, _ in scored)
    winners = {r.id: r for score, r in scored if score == best}
    return next(iter(winners.values())) if len(winners) == 1 else None


class _Links(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self.hrefs += [value for name, value in attrs if name == "href" and value]


def _caltopo_shapes(body: bytes, pages: tuple[PeakPage, ...], notes: list[str]) -> list[DrawnShape]:
    features: list[dict[str, Any]] = json.loads(body)["result"]["state"]["features"]
    folders = {
        f["id"]: f["properties"].get("title", "")
        for f in features
        if f["properties"].get("class") == "Folder"
    }
    drawn = []
    for feature in features:
        props = feature["properties"]
        if props.get("class") not in ("Shape", "Marker"):
            continue
        title = (props.get("title") or "").strip() or "Untitled"
        geometry = _geojson_geometry(feature.get("geometry"))
        if geometry is None:
            notes.append(f"CalTopo map {CALTOPO_MAP_ID}: skipped '{title}' (unsupported geometry)")
            continue
        symbol = str(props.get("marker-symbol") or "")
        kind = _kind(
            geometry,
            title,
            ascent_style=str(props.get("pattern") or "").startswith(_CALTOPO_CHEVRONS),
            parking_style=symbol == "circle-p",
        )
        shape = Shape(kind=kind, title=title, geometry=geometry, key=f"caltopo/{feature['id']}")
        folder = folders.get(props.get("folderId"))
        drawn.append(DrawnShape(shape, pages, folder, shared_map=True))
    return drawn


def _geojson_geometry(geometry: dict[str, Any] | None) -> BaseGeometry | None:
    if not geometry:
        return None
    coords: Any = geometry.get("coordinates")
    match geometry.get("type"):
        case "Point":
            return Point(_xy(coords)[0])
        case "LineString" if len(coords) >= 2:
            return LineString(_xy(coords))
        case "Polygon":
            return Polygon(_xy(coords[0]), [_xy(ring) for ring in coords[1:]])
        case _:
            return None


def _xy(coords: Any) -> list[tuple[float, float]]:
    """2-D (lon, lat) pairs, dropping CalTopo's extra elevation/time values."""
    if coords and isinstance(coords[0], (int, float)):
        coords = [coords]
    return [(float(c[0]), float(c[1])) for c in coords]


def _my_maps_shapes(
    mid: str, body: bytes, pages: tuple[PeakPage, ...], notes: list[str]
) -> list[DrawnShape]:
    root = ET.fromstring(body)
    styles = _KmlStyles(root)
    url = pages[0].url if len(pages) == 1 else None
    drawn = []
    for placemark in root.iter(f"{_KML}Placemark"):
        title = (placemark.findtext(f"{_KML}name") or "").strip()
        geometry = _kml_geometry(placemark)
        if geometry is None:
            notes.append(f"My Maps {mid}: skipped '{title}' (unsupported geometry)")
            continue
        style_id = (placemark.findtext(f"{_KML}styleUrl") or "").lstrip("#")
        kind = _kind(
            geometry,
            title,
            ascent_style=styles.line_is_red(style_id),
            parking_style=False,
        )
        shape = Shape(
            kind=kind,
            title=title or "Untitled",
            geometry=geometry,
            key=f"mymaps/{mid}/{_slug_hash(title, geometry)}",
            url=url,
        )
        drawn.append(DrawnShape(shape, pages))
    return drawn


def _kml_geometry(placemark: ET.Element) -> BaseGeometry | None:
    if (el := placemark.find(f"{_KML}Point")) is not None:
        return Point(_kml_coords(el)[0])
    if (el := placemark.find(f"{_KML}LineString")) is not None:
        coords = _kml_coords(el)
        return LineString(coords) if len(coords) >= 2 else None
    if (el := placemark.find(f"{_KML}Polygon")) is not None:
        outer = el.find(f"{_KML}outerBoundaryIs")
        if outer is None:
            return None
        holes = [_kml_coords(inner) for inner in el.findall(f"{_KML}innerBoundaryIs")]
        return Polygon(_kml_coords(outer), holes)
    return None


def _kml_coords(el: ET.Element) -> list[tuple[float, float]]:
    text = el.findtext(f".//{_KML}coordinates") or ""
    return [(float(t.split(",")[0]), float(t.split(",")[1])) for t in text.split()]


class _KmlStyles:
    """Resolves a My Maps placemark's styleUrl (Style, or StyleMap's "normal" Style)."""

    def __init__(self, root: ET.Element) -> None:
        self._styles = {s.get("id", ""): s for s in root.iter(f"{_KML}Style")}
        self._maps: dict[str, str] = {}
        for style_map in root.iter(f"{_KML}StyleMap"):
            for pair in style_map.findall(f"{_KML}Pair"):
                if pair.findtext(f"{_KML}key") == "normal":
                    url = pair.findtext(f"{_KML}styleUrl") or ""
                    self._maps[style_map.get("id", "")] = url.lstrip("#")

    def _find(self, style_id: str, path: str) -> str:
        style = self._styles.get(self._maps.get(style_id, style_id))
        return "" if style is None else (style.findtext(path) or "").strip()

    def line_is_red(self, style_id: str) -> bool:
        colour = self._find(style_id, f"{_KML}LineStyle/{_KML}color")  # aabbggrr
        if len(colour) != 8:
            return False
        blue, green, red = (int(colour[i : i + 2], 16) for i in (2, 4, 6))
        return red >= 0x80 and green < 0x80 and blue < 0x80


def _kind(geometry: BaseGeometry, title: str, *, ascent_style: bool, parking_style: bool) -> Kind:
    if isinstance(geometry, Point):
        if parking_style or _TRAILHEAD_WORDS.search(title):
            return Kind.TRAILHEAD
        return Kind.LANDMARK
    if isinstance(geometry, Polygon):
        return Kind.ZONE
    if ascent_style or _ASCENT_WORDS.search(title):
        return Kind.ASCENT
    return Kind.DESCENT


def _slug_hash(name: str, geometry: BaseGeometry) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "shape"
    wkt = shapely.to_wkt(geometry, rounding_precision=6, trim=True)
    return f"{slug}-{hashlib.sha1(wkt.encode()).hexdigest()[:8]}"


def _unique_keys(drawn: Sequence[DrawnShape]) -> list[DrawnShape]:
    seen: dict[str, int] = {}
    result = []
    for drawn_shape in drawn:
        key = drawn_shape.shape.key
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1:
            renamed = replace(drawn_shape.shape, key=f"{key}-{seen[key]}")
            drawn_shape = replace(drawn_shape, shape=renamed)
        result.append(drawn_shape)
    return result
