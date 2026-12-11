"""Domain objects every Source's parse step produces (vocabulary from GLOSSARY.md)."""

from dataclasses import dataclass, field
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

    `key` is a stable identity, unique within its Source, that survives rebuilds of an
    unchanged cache (the overrides file refers to shapes by Source + key). Each Source
    documents how it derives its keys.

    `description` is the Source's full text and `url` the Source page for this shape;
    both end up in the CalTopo `description` property.

    `follows` is the key of another Shape of the same Source whose Region(s) this one goes
    to wherever it lies itself (e.g. a Route's Trailhead follows the Route).
    """

    kind: Kind
    title: str
    geometry: BaseGeometry
    key: str
    description: str = ""
    url: str | None = None
    follows: str | None = None


@dataclass(frozen=True)
class ParseResult:
    """What a Source's parse step returns.

    `notes` are human-readable lines for the build report (e.g. uncertain classifications,
    unmatched items, stale overrides); they are listed under the Source's heading.
    """

    shapes: list[Shape]
    notes: list[str] = field(default_factory=list)
