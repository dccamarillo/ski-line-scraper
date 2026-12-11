"""Backcountry Recon (www.backcountryrecon.com): one big KML of mostly polygons.

Cache keys:
    Index.kml   https://www.backcountryrecon.com/maps/Index.kml (index, re-fetched every run)
    pages/...   each Zone page linked from Index.kml (items, fetched once); see
                `backcountry_recon_pages` for the key and the page text

A shape whose placemark links a Zone page gets that page's text as its description and
the page as its url; other shapes, and shapes whose page failed to download, get neither
(title only).

Classification. Colour is a polygon's fill (PolyStyle), or a line's stroke (LineStyle)
since lines have no fill.
- Red is a Hazard. Yellow is a Landmark, or an Ascent for a line named like an ascent
  route ("Approximate Ascent Route"). Points, and other shapes with no recognised colour,
  are Landmarks; but an unstyled line with a page link is a Descent.
- Blue shapes are skiable, and the first of these rules that applies decides them:
  1. Shared page link: if 2 or more differently named skiable shapes link to one page,
     each is a Descent (the page is their Zone), except a member with a Zone-type name
     and at least 4 times the area of every other member, which is the Zone outline.
  2. Name keyword: the title's last keyword (couloir, chute, gully, ... -> Descent;
     bowl, face, ridge, trees, ... -> Zone).
  3. Geometry: Descent if the minimum rotated rectangle is narrower than 120 m, or
     narrower than 200 m and at least 4 times as long as wide; otherwise Zone. Each of
     these is listed in the build report.

Page links (the description's "More Info" href) are normalised by
`backcountry_recon_pages.page_url`: http and https, the www host, and a trailing slash
don't matter; and links with the same slug (last path segment) whose
shapes are within 3 km of each other are one page (old-style paths), named by the
longest path.

Shape keys (stable identity for overrides) are `<slug>-<hash>` of the placemark name and
geometry (see `kml.slug_hash_key`), so a key changes only if the name or the drawn
geometry changes. Placemarks with the same key (the same shape in two KML folders)
are duplicates: only the first is kept.
"""

import math
import re
import warnings
import xml.etree.ElementTree as ET
from dataclasses import dataclass, replace

import shapely
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry

from ski_line_scraper.cache import SourceCache
from ski_line_scraper.fetch import FetchSession
from ski_line_scraper.http import FetchPolicy
from ski_line_scraper.model import Kind, ParseResult, Shape
from ski_line_scraper.overrides import SourceOverrides
from ski_line_scraper.sources.backcountry_recon_pages import page_key, page_text, page_url
from ski_line_scraper.sources.kml import KML, Hue, Styles, hue, placemark_geometry, slug_hash_key

INDEX_URL = "https://www.backcountryrecon.com/maps/Index.kml"
INDEX_KEY = "Index.kml"

_KIND_BY_COLOUR = {
    Hue.RED: Kind.HAZARD,
    Hue.YELLOW: Kind.LANDMARK,
    Hue.OTHER: Kind.LANDMARK,
}

# Name keywords for skiable shapes, matched against whole words of the title.
_DESCENT_WORD = re.compile(r"couloirs?|chutes?|gull(y|ies)|slots?|notch(es)?|lines?|fingers?")
_ZONE_WORD = re.compile(
    r"bowls?|faces?|ridges?|trees|glades?|basins?|cirques?|slopes?|flanks?|headwalls?|woods|zone"
)

# A yellow line is an Ascent if its title has one of these words.
_ASCENT_WORD = re.compile(r"\b(ascent|approach|skin|uptrack|bootpack|boot pack)\b", re.I)

# Geometry fallback: a skiable shape is a Descent if its minimum rotated rectangle is
# narrower than _DESCENT_MAX_WIDTH metres, or narrower than _ELONGATED_DESCENT_MAX_WIDTH
# and at least _DESCENT_MIN_ELONGATION times as long as it is wide; otherwise a Zone.
_DESCENT_MAX_WIDTH = 120.0
_ELONGATED_DESCENT_MAX_WIDTH = 200.0
_DESCENT_MIN_ELONGATION = 4.0
_EARTH_RADIUS = 6_371_000.0

# In a shared-page group, a Zone-named member at least this many times the area of every
# other member is the Zone's outline rather than a Descent.
_ZONE_OUTLINE_MIN_AREA_RATIO = 4.0

# Two page links with the same last path segment (slug) are the same page if their shapes
# are closer than this: Backcountry Recon renamed some paths, and old-style links remain.
# Genuinely different pages that share a slug ("north-face") are 5 km or more apart.
_SAME_PAGE_MAX_DISTANCE = 3000.0


class BackcountryRecon:
    name = "backcountry-recon"
    title = "Backcountry Recon"
    caveat = "Backcountry Recon: All Mapped Areas are Approximations."
    matches_route_text = False
    # robots.txt is empty; stay modest anyway (bot-blocking plugins).
    policy = FetchPolicy(min_gap=5.0)

    def fetch(self, session: FetchSession) -> None:
        placemarks = _placemarks(ET.fromstring(session.index(INDEX_URL, INDEX_KEY)))
        # One request per page, under its merged (canonical) URL; see the module docstring.
        for page in dict.fromkeys(p.page for p in placemarks if p.page is not None):
            session.item(page, page_key(page))

    def parse(self, cache: SourceCache, overrides: SourceOverrides) -> ParseResult:
        placemarks = _placemarks(ET.fromstring(cache.read(INDEX_KEY)))
        texts = {}
        for page in dict.fromkeys(p.page for p in placemarks if p.page is not None):
            html = cache.read_item(page_key(page))
            if html is not None:  # None: the page failed to download
                texts[page] = page_text(html)
        return _classify(placemarks, texts)


def _placemarks(root: ET.Element) -> list["_Placemark"]:
    """Index.kml's placemarks without duplicates, each page link merged to one URL per page."""
    styles = Styles(root)
    placemarks = []
    seen: set[str] = set()
    for element in root.iter(f"{KML}Placemark"):
        placemark = _parse_placemark(element, styles)
        # The same placemark often sits in two folders: keep the first.
        if placemark is not None and placemark.key not in seen:
            seen.add(placemark.key)
            placemarks.append(placemark)
    return _merge_old_paths(placemarks)


@dataclass(frozen=True)
class _Placemark:
    title: str
    geometry: BaseGeometry
    key: str
    colour: Hue
    page: str | None  # the "More Info" page link, normalised (see `page_url`)


def _classify(placemarks: list[_Placemark], texts: dict[str, str]) -> ParseResult:
    """Kinds per the module docstring; `texts` holds each downloaded linked page's text."""
    shared = _shared_pages(placemarks)
    outlines = {_zone_outline(members) for members in shared.values()} - {None}
    shapes = []
    notes = []
    for placemark in placemarks:
        if placemark.colour is Hue.YELLOW and isinstance(placemark.geometry, LineString):
            is_ascent = _ASCENT_WORD.search(placemark.title)
            kind = Kind.ASCENT if is_ascent else Kind.LANDMARK
        elif not _is_skiable(placemark):
            kind = _KIND_BY_COLOUR[placemark.colour]
        elif placemark.colour is Hue.OTHER:  # an unstyled line with a page link
            kind = Kind.DESCENT
        elif placemark.page in shared:
            kind = Kind.ZONE if placemark.key in outlines else Kind.DESCENT
        elif named := _kind_by_name(placemark.title):
            kind = named
        else:
            width, elongation = _width_and_elongation(placemark.geometry)
            kind = Kind.DESCENT if _is_narrow(width, elongation) else Kind.ZONE
            notes.append(
                f"{placemark.title} [{placemark.key}]: {kind.label} by geometry "
                f"(width {width:.0f} m, elongation {elongation:.1f})"
            )
        page = placemark.page if placemark.page in texts else None
        description = texts[page] if page is not None else ""
        shapes.append(
            Shape(kind, placemark.title, placemark.geometry, placemark.key, description, page)
        )
    return ParseResult(shapes=shapes, notes=notes)


def _merge_old_paths(placemarks: list[_Placemark]) -> list[_Placemark]:
    """Point links to the same page at one URL: pages with the same slug whose shapes are
    within _SAME_PAGE_MAX_DISTANCE are one page, named by its longest path."""
    centres: dict[str, list[Point]] = {}
    for placemark in placemarks:
        if placemark.page is not None:
            centres.setdefault(placemark.page, []).append(placemark.geometry.centroid)
    by_slug: dict[str, list[str]] = {}
    for page in centres:
        by_slug.setdefault(page.rstrip("/").rsplit("/", 1)[-1], []).append(page)

    canonical: dict[str, str] = {}
    for pages in by_slug.values():
        clusters: list[list[str]] = []
        for page in pages:
            near = [c for c in clusters if any(_near(centres[page], centres[o]) for o in c)]
            clusters = [c for c in clusters if c not in near]
            clusters.append([page] + [o for c in near for o in c])
        for cluster in clusters:
            name = max(cluster, key=lambda p: (p.count("/"), p))
            canonical.update((page, name) for page in cluster)
    return [replace(p, page=canonical[p.page]) if p.page is not None else p for p in placemarks]


def _near(these: list[Point], those: list[Point]) -> bool:
    return any(_distance(a, b) < _SAME_PAGE_MAX_DISTANCE for a in these for b in those)


def _distance(a: Point, b: Point) -> float:
    """Metres between two lon/lat points (equirectangular; fine over tens of kilometres)."""
    metres_per_degree = math.radians(1) * _EARTH_RADIUS
    east = (a.x - b.x) * metres_per_degree * math.cos(math.radians((a.y + b.y) / 2))
    return math.hypot(east, (a.y - b.y) * metres_per_degree)


def _is_skiable(placemark: _Placemark) -> bool:
    """Blue shapes, and unstyled lines with a page link (e.g. Maroon Bowl's N1-N7)."""
    return placemark.colour is Hue.BLUE or (
        placemark.colour is Hue.OTHER
        and isinstance(placemark.geometry, LineString)
        and placemark.page is not None
    )


def _shared_pages(placemarks: list[_Placemark]) -> dict[str, list[_Placemark]]:
    """Pages linked from 2 or more differently named skiable shapes, with those shapes."""
    by_page: dict[str, list[_Placemark]] = {}
    for placemark in placemarks:
        if placemark.page is not None and _is_skiable(placemark):
            by_page.setdefault(placemark.page, []).append(placemark)
    return {
        page: members
        for page, members in by_page.items()
        if len({member.title for member in members}) >= 2
    }


def _zone_outline(members: list[_Placemark]) -> str | None:
    """The key of the member that outlines the page's Zone, if any.

    That is a member with a Zone-type name whose area is at least
    _ZONE_OUTLINE_MIN_AREA_RATIO times that of every other member.
    """
    areas = sorted(((_area(m.geometry), m) for m in members), key=lambda pair: pair[0])
    (largest, outline), (runner_up, _) = areas[-1], areas[-2]
    if (
        largest > 0
        and largest >= _ZONE_OUTLINE_MIN_AREA_RATIO * runner_up
        and _kind_by_name(outline.title) is Kind.ZONE
    ):
        return outline.key
    return None


def _kind_by_name(title: str) -> Kind | None:
    """The kind named by the title's last keyword ("Face Couloir" is a Descent), if any."""
    words = re.findall(r"[a-z]+", title.lower())
    for word in reversed(words):
        if _DESCENT_WORD.fullmatch(word):
            return Kind.DESCENT
        if _ZONE_WORD.fullmatch(word):
            return Kind.ZONE
    return None


def _is_narrow(width: float, elongation: float) -> bool:
    return width < _DESCENT_MAX_WIDTH or (
        width < _ELONGATED_DESCENT_MAX_WIDTH and elongation >= _DESCENT_MIN_ELONGATION
    )


def _width_and_elongation(geometry: BaseGeometry) -> tuple[float, float]:
    """The short side in metres of the minimum rotated rectangle, and long side / short side."""
    local = _in_metres(geometry)
    with warnings.catch_warnings():
        # GEOS's rotating calipers divide by zero on axis-aligned edges; the result is fine.
        warnings.simplefilter("ignore", RuntimeWarning)
        rectangle = shapely.minimum_rotated_rectangle(local)
    if not isinstance(rectangle, Polygon):  # a straight line or a point
        return 0.0, math.inf
    corners = rectangle.exterior.coords
    width, length = sorted((math.dist(corners[0], corners[1]), math.dist(corners[1], corners[2])))
    return width, (length / width if width else math.inf)


def _area(geometry: BaseGeometry) -> float:
    """Area in square metres (0 for lines and points)."""
    return float(_in_metres(geometry).area)


def _in_metres(geometry: BaseGeometry) -> BaseGeometry:
    """`geometry` in metres east and north of its centroid.

    A local equirectangular projection: accurate to well under 1% over the few kilometres
    a shape spans.
    """
    centre = geometry.centroid
    metres_per_degree = math.radians(1) * _EARTH_RADIUS
    scale = (metres_per_degree * math.cos(math.radians(centre.y)), metres_per_degree)
    return shapely.transform(geometry, lambda xy: (xy - (centre.x, centre.y)) * scale)


def _parse_placemark(placemark: ET.Element, styles: Styles) -> _Placemark | None:
    title = (placemark.findtext(f"{KML}name") or "").strip()
    geometry = placemark_geometry(placemark)
    if geometry is None:
        return None
    style_url = placemark.findtext(f"{KML}styleUrl") or ""
    if isinstance(geometry, Polygon):
        colour = hue(styles.colour(style_url, "PolyStyle"))
    elif isinstance(geometry, LineString):
        colour = hue(styles.colour(style_url, "LineStyle"))
    else:
        colour = Hue.OTHER
    description = placemark.findtext(f"{KML}description") or ""
    return _Placemark(
        title, geometry, slug_hash_key(title, geometry), colour, page_url(description)
    )
