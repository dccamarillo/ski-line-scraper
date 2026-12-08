"""Backcountry Recon (www.backcountryrecon.com): one big KML of mostly polygons.

Cache keys:
    Index.kml   https://www.backcountryrecon.com/maps/Index.kml (index, re-fetched every run)

Placemarks are classified by colour only for now: a polygon's fill (PolyStyle), or a
line's stroke (LineStyle) since lines have no fill. Red is a Hazard, yellow a Landmark,
blue a Zone. Points, and shapes with no recognised colour, are Landmarks.

Shape keys (stable identity for overrides) are `<slug>-<hash>`: `slug` is the placemark
name lowercased with every run of non-alphanumerics replaced by "-" (trimmed; "shape" if
empty), and `hash` is the first 8 hex digits of the SHA-1 of the geometry's WKT with
coordinates rounded to 6 decimals (~0.1 m). So a key changes only if the name or the
drawn geometry changes. Placemarks with the same key (the same shape in two KML folders)
are duplicates: only the first is kept.
"""

import hashlib
import math
import re
import warnings
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from enum import Enum, auto

import shapely
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry

from ski_line_scraper.cache import SourceCache
from ski_line_scraper.fetch import FetchSession
from ski_line_scraper.http import FetchPolicy
from ski_line_scraper.model import Kind, ParseResult, Shape

INDEX_URL = "https://www.backcountryrecon.com/maps/Index.kml"
INDEX_KEY = "Index.kml"

_NS = {"k": "http://www.opengis.net/kml/2.2"}


class _Colour(Enum):
    RED = auto()
    YELLOW = auto()
    BLUE = auto()
    OTHER = auto()


_KIND_BY_COLOUR = {
    _Colour.RED: Kind.HAZARD,
    _Colour.YELLOW: Kind.LANDMARK,
    _Colour.OTHER: Kind.LANDMARK,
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


class BackcountryRecon:
    name = "backcountry-recon"
    title = "Backcountry Recon"
    # robots.txt is empty; stay modest anyway (bot-blocking plugins).
    policy = FetchPolicy(min_gap=5.0)

    def fetch(self, session: FetchSession) -> None:
        session.index(INDEX_URL, INDEX_KEY)

    def parse(self, cache: SourceCache) -> ParseResult:
        root = ET.fromstring(cache.read(INDEX_KEY))
        styles = _Styles(root)
        placemarks = []
        seen: set[str] = set()
        for element in root.iter(f"{{{_NS['k']}}}Placemark"):
            placemark = _parse_placemark(element, styles)
            # The same placemark often sits in two folders: keep the first.
            if placemark is not None and placemark.key not in seen:
                seen.add(placemark.key)
                placemarks.append(placemark)
        return _classify(placemarks)


def shape_key(name: str, geometry: BaseGeometry) -> str:
    """`<slug>-<hash>`; see the module docstring."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "shape"
    wkt = shapely.to_wkt(geometry, rounding_precision=6, trim=True)
    return f"{slug}-{hashlib.sha1(wkt.encode()).hexdigest()[:8]}"


@dataclass(frozen=True)
class _Placemark:
    title: str
    geometry: BaseGeometry
    key: str
    colour: _Colour
    link: str | None  # the "More Info" page link in the description, as written


def _classify(placemarks: list[_Placemark]) -> ParseResult:
    shapes = []
    notes = []
    for placemark in placemarks:
        if placemark.colour is _Colour.YELLOW and isinstance(placemark.geometry, LineString):
            is_ascent = _ASCENT_WORD.search(placemark.title)
            kind = Kind.ASCENT if is_ascent else Kind.LANDMARK
        elif (
            placemark.colour is _Colour.OTHER
            and isinstance(placemark.geometry, LineString)
            and placemark.link
        ):
            kind = Kind.DESCENT
        elif placemark.colour is _Colour.BLUE and (named := _kind_by_name(placemark.title)):
            kind = named
        elif placemark.colour is _Colour.BLUE:
            width, elongation = _width_and_elongation(placemark.geometry)
            kind = Kind.DESCENT if _is_narrow(width, elongation) else Kind.ZONE
            notes.append(
                f"{placemark.title} [{placemark.key}]: {kind.label} by geometry "
                f"(width {width:.0f} m, elongation {elongation:.1f})"
            )
        else:
            kind = _KIND_BY_COLOUR[placemark.colour]
        shapes.append(Shape(kind, placemark.title, placemark.geometry, placemark.key))
    return ParseResult(shapes=shapes, notes=notes)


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
    """The short side in metres of the minimum rotated rectangle, and long side / short side.

    Uses a local equirectangular projection about the shape's centroid, which is accurate
    to well under 1% over the few kilometres a shape spans.
    """
    centre = geometry.centroid
    metres_per_degree = math.radians(1) * _EARTH_RADIUS
    scale = (metres_per_degree * math.cos(math.radians(centre.y)), metres_per_degree)
    local = shapely.transform(geometry, lambda xy: (xy - (centre.x, centre.y)) * scale)
    with warnings.catch_warnings():
        # GEOS's rotating calipers divide by zero on axis-aligned edges; the result is fine.
        warnings.simplefilter("ignore", RuntimeWarning)
        rectangle = shapely.minimum_rotated_rectangle(local)
    if not isinstance(rectangle, Polygon):  # a straight line or a point
        return 0.0, math.inf
    corners = rectangle.exterior.coords
    width, length = sorted((math.dist(corners[0], corners[1]), math.dist(corners[1], corners[2])))
    return width, (length / width if width else math.inf)


def _parse_placemark(placemark: ET.Element, styles: "_Styles") -> _Placemark | None:
    title = (placemark.findtext("k:name", default="", namespaces=_NS)).strip()
    style_id = placemark.findtext("k:styleUrl", default="", namespaces=_NS).lstrip("#")
    if (el := placemark.find("k:Polygon", _NS)) is not None:
        geometry: BaseGeometry = _polygon(el)
        colour = styles.colour(style_id, "PolyStyle")
    elif (el := placemark.find("k:LineString", _NS)) is not None:
        geometry = LineString(_coords(el))
        colour = styles.colour(style_id, "LineStyle")
    elif (el := placemark.find("k:Point", _NS)) is not None:
        geometry = Point(_coords(el)[0])
        colour = _Colour.OTHER
    else:
        return None
    description = placemark.findtext("k:description", default="", namespaces=_NS)
    link = re.search(r'href="([^"]+)"', description)
    return _Placemark(
        title, geometry, shape_key(title, geometry), colour, link[1] if link else None
    )


def _coords(el: ET.Element) -> list[tuple[float, float]]:
    text = el.findtext(".//k:coordinates", default="", namespaces=_NS)
    points = []
    for triple in text.split():
        lon, lat, *_ = triple.split(",")
        points.append((float(lon), float(lat)))
    return points


def _polygon(el: ET.Element) -> Polygon:
    outer = el.find("k:outerBoundaryIs", _NS)
    assert outer is not None
    holes = [_coords(inner) for inner in el.findall("k:innerBoundaryIs", _NS)]
    return Polygon(_coords(outer), holes)


class _Styles:
    """Resolves a placemark's styleUrl (Style or StyleMap's "normal" Style) to a colour."""

    def __init__(self, root: ET.Element) -> None:
        self._styles = {s.get("id", ""): s for s in root.iter(f"{{{_NS['k']}}}Style")}
        self._maps: dict[str, str] = {}
        for style_map in root.iter(f"{{{_NS['k']}}}StyleMap"):
            for pair in style_map.findall("k:Pair", _NS):
                if pair.findtext("k:key", namespaces=_NS) == "normal":
                    url = pair.findtext("k:styleUrl", default="", namespaces=_NS)
                    self._maps[style_map.get("id", "")] = url.lstrip("#")

    def colour(self, style_id: str, element: str) -> _Colour:
        style = self._styles.get(self._maps.get(style_id, style_id))
        if style is None:
            return _Colour.OTHER
        kml_colour = style.findtext(f"k:{element}/k:color", default="", namespaces=_NS)
        return _hue(kml_colour.strip())


def _hue(kml_colour: str) -> _Colour:
    """Name the hue of a KML colour, written aabbggrr in hex."""
    if len(kml_colour) != 8:
        return _Colour.OTHER
    blue, green, red = (int(kml_colour[i : i + 2], 16) >= 0x80 for i in (2, 4, 6))
    match (red, green, blue):
        case (True, False, False):
            return _Colour.RED
        case (True, True, False):
            return _Colour.YELLOW
        case (False, False, True):
            return _Colour.BLUE
        case _:
            return _Colour.OTHER
