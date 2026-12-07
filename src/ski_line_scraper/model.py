"""Domain objects every Source's parse step produces (vocabulary from GLOSSARY.md)."""

from dataclasses import dataclass
from enum import StrEnum

from shapely.geometry.base import BaseGeometry


class Kind(StrEnum):
    """What a shape means on the map. The value is the key of its style in the config."""

    DESCENT = "descent"
    ASCENT = "ascent"
    ZONE = "zone"
    HAZARD = "hazard"
    TRAILHEAD = "trailhead"
    LANDMARK = "landmark"

    @property
    def label(self) -> str:
        return self.value.capitalize()


@dataclass(frozen=True)
class Shape:
    """One thing a Source publishes: a Route, Zone, Hazard, Trailhead or Landmark.

    `geometry` is a shapely geometry in lon/lat (EPSG:4326), kept as the Source drew it
    (Point, LineString or Polygon). Points are written as CalTopo Markers, everything
    else as CalTopo Shapes.
    """

    kind: Kind
    title: str
    geometry: BaseGeometry
