"""Backcountry Recon (www.backcountryrecon.com): one big KML of mostly polygons.

Cache keys:
    Index.kml   https://www.backcountryrecon.com/maps/Index.kml (index, re-fetched every run)
    pages/...   each Zone page linked from Index.kml (items, fetched once); see
                `backcountry_recon_pages` for the key and the page text

A shape whose placemark links a Zone page gets that page's text as its description and
the page as its url; other shapes get neither (title only).

Placemarks are classified by colour only for now: a polygon's fill (PolyStyle), or a
line's stroke (LineStyle) since lines have no fill. Red is a Hazard, yellow a Landmark,
blue a Zone. Points, and shapes with no recognised colour, are Landmarks.

Shape keys (stable identity for overrides) are `<slug>-<hash>`: `slug` is the placemark
name lowercased with every run of non-alphanumerics replaced by "-" (trimmed; "shape" if
empty), and `hash` is the first 8 hex digits of the SHA-1 of the geometry's WKT with
coordinates rounded to 6 decimals (~0.1 m). So a key changes only if the name or the
drawn geometry changes. Duplicate keys (same name and same geometry) get "-2", "-3", ...
in document order.
"""

import hashlib
import re
import xml.etree.ElementTree as ET
from dataclasses import replace
from enum import Enum, auto

import shapely
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry

from ski_line_scraper.cache import SourceCache
from ski_line_scraper.fetch import FetchSession
from ski_line_scraper.http import FetchPolicy
from ski_line_scraper.model import Kind, ParseResult, Shape
from ski_line_scraper.sources.backcountry_recon_pages import page_key, page_text, page_url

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
        root = ET.fromstring(session.index(INDEX_URL, INDEX_KEY))
        urls = (_page_url(placemark) for placemark in root.iter(f"{{{_NS['k']}}}Placemark"))
        for url in dict.fromkeys(url for url in urls if url):
            session.item(url, page_key(url))

    def parse(self, cache: SourceCache) -> ParseResult:
        root = ET.fromstring(cache.read(INDEX_KEY))
        styles = _Styles(root)
        shapes = []
        seen: dict[str, int] = {}
        texts: dict[str, str] = {}
        for placemark in root.iter(f"{{{_NS['k']}}}Placemark"):
            shape = _parse_placemark(placemark, styles)
            if shape is not None:
                if url := _page_url(placemark):
                    if url not in texts:
                        texts[url] = page_text(cache.read(page_key(url)))
                    shape = replace(shape, description=texts[url], url=url)
                seen[shape.key] = seen.get(shape.key, 0) + 1
                if seen[shape.key] > 1:
                    shape = replace(shape, key=f"{shape.key}-{seen[shape.key]}")
                shapes.append(shape)
        return ParseResult(shapes=shapes)


def shape_key(name: str, geometry: BaseGeometry) -> str:
    """`<slug>-<hash>`; see the module docstring."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "shape"
    wkt = shapely.to_wkt(geometry, rounding_precision=6, trim=True)
    return f"{slug}-{hashlib.sha1(wkt.encode()).hexdigest()[:8]}"


def _page_url(placemark: ET.Element) -> str | None:
    return page_url(placemark.findtext("k:description", default="", namespaces=_NS))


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
    return Shape(
        kind=_KIND_BY_COLOUR[colour],
        title=title,
        geometry=geometry,
        key=shape_key(title, geometry),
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
