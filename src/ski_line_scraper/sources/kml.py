"""KML helpers shared by the Sources that publish KML (Backcountry Recon, Google My Maps).

- `placemark_geometry`: a Placemark's Point, LineString or Polygon as a lon/lat shapely
  geometry (elevations dropped);
- `Styles`: resolves a placemark's styleUrl (a Style, or a StyleMap's "normal" Style) to
  the colour of its LineStyle or PolyStyle, and `hue` names that colour;
- `slug_hash_key`: a stable shape key from a placemark's name and geometry.
"""

import hashlib
import re
import xml.etree.ElementTree as ET
from enum import Enum, auto

import shapely
from shapely.geometry import LineString, Point, Polygon
from shapely.geometry.base import BaseGeometry

KML = "{http://www.opengis.net/kml/2.2}"


class Hue(Enum):
    RED = auto()
    YELLOW = auto()
    BLUE = auto()
    OTHER = auto()


def slug_hash_key(name: str, geometry: BaseGeometry) -> str:
    """``<slug>-<hash>``: `slug` is `name` lowercased with every run of non-alphanumerics
    replaced by "-" (trimmed; "shape" if empty), and `hash` the first 8 hex digits of the
    SHA-1 of the geometry's WKT with coordinates rounded to 6 decimals (~0.1 m)."""
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "shape"
    wkt = shapely.to_wkt(geometry, rounding_precision=6, trim=True)
    return f"{slug}-{hashlib.sha1(wkt.encode()).hexdigest()[:8]}"


def placemark_geometry(placemark: ET.Element) -> BaseGeometry | None:
    """The placemark's Polygon, LineString or Point; None if it has none or it is degenerate."""
    if (el := placemark.find(f"{KML}Polygon")) is not None:
        outer = el.find(f"{KML}outerBoundaryIs")
        if outer is None:
            return None
        holes = [_coords(inner) for inner in el.findall(f"{KML}innerBoundaryIs")]
        return Polygon(_coords(outer), holes)
    if (el := placemark.find(f"{KML}LineString")) is not None:
        coords = _coords(el)
        return LineString(coords) if len(coords) >= 2 else None
    if (el := placemark.find(f"{KML}Point")) is not None:
        coords = _coords(el)
        return Point(coords[0]) if coords else None
    return None


def _coords(el: ET.Element) -> list[tuple[float, float]]:
    text = el.findtext(f".//{KML}coordinates") or ""
    points = []
    for triple in text.split():
        lon, lat, *_ = triple.split(",")
        points.append((float(lon), float(lat)))
    return points


class Styles:
    """A KML document's styles, by id."""

    def __init__(self, root: ET.Element) -> None:
        self._styles = {s.get("id", ""): s for s in root.iter(f"{KML}Style")}
        self._maps: dict[str, str] = {}
        for style_map in root.iter(f"{KML}StyleMap"):
            for pair in style_map.findall(f"{KML}Pair"):
                if pair.findtext(f"{KML}key") == "normal":
                    url = pair.findtext(f"{KML}styleUrl") or ""
                    self._maps[style_map.get("id", "")] = url.lstrip("#")

    def colour(self, style_url: str, element: str) -> str:
        """The aabbggrr colour of `element` ("LineStyle", "PolyStyle") in the style that
        `style_url` ("#id" or "id") resolves to; "" if there is none."""
        style_id = style_url.lstrip("#")
        style = self._styles.get(self._maps.get(style_id, style_id))
        if style is None:
            return ""
        return (style.findtext(f"{KML}{element}/{KML}color") or "").strip()


def hue(kml_colour: str) -> Hue:
    """Name the hue of a KML colour, written aabbggrr in hex (each channel on or off at 0x80)."""
    if len(kml_colour) != 8:
        return Hue.OTHER
    blue, green, red = (int(kml_colour[i : i + 2], 16) >= 0x80 for i in (2, 4, 6))
    match (red, green, blue):
        case (True, False, False):
            return Hue.RED
        case (True, True, False):
            return Hue.YELLOW
        case (False, False, True):
            return Hue.BLUE
        case _:
            return Hue.OTHER
