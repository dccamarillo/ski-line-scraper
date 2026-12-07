"""Backcountry Recon (www.backcountryrecon.com): one big KML of mostly polygons.

Cache keys:
    Index.kml   https://www.backcountryrecon.com/maps/Index.kml (index, re-fetched every run)

Placemarks are classified by colour only for now: a polygon's fill (PolyStyle), or a
line's stroke (LineStyle) since lines have no fill. Red is a Hazard, yellow a Landmark,
blue a Zone. Points, and shapes with no recognised colour, are Landmarks.
"""

import xml.etree.ElementTree as ET
from enum import Enum, auto

from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry

from ski_line_scraper.cache import SourceCache
from ski_line_scraper.fetch import FetchSession
from ski_line_scraper.http import FetchPolicy
from ski_line_scraper.model import Kind, Shape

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
    _Colour.BLUE: Kind.ZONE,
    _Colour.OTHER: Kind.LANDMARK,
}


class BackcountryRecon:
    name = "backcountry-recon"
    title = "Backcountry Recon"
    # robots.txt is empty; stay modest anyway (bot-blocking plugins).
    policy = FetchPolicy(min_gap=5.0)

    def fetch(self, session: FetchSession) -> None:
        session.index(INDEX_URL, INDEX_KEY)

    def parse(self, cache: SourceCache) -> list[Shape]:
        root = ET.fromstring(cache.read(INDEX_KEY))
        styles = _Styles(root)
        shapes = []
        for placemark in root.iter(f"{{{_NS['k']}}}Placemark"):
            shape = _parse_placemark(placemark, styles)
            if shape is not None:
                shapes.append(shape)
        return shapes


def _parse_placemark(placemark: ET.Element, styles: "_Styles") -> Shape | None:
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
    return Shape(kind=_KIND_BY_COLOUR[colour], title=title, geometry=geometry)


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
