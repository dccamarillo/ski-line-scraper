"""CalTopo's own GeoJSON format: the only interface to CalTopo (ADR-0002).

One FeatureCollection holds a single Folder feature (CalTopo folders are flat) and one
Shape (lines, polygons) or Marker (points) feature per Shape, each pointing at the
folder through `folderId` and styled from the config scheme for its Kind.

Feature ids are UUIDv5s of the folder title and the Shape's `key`, so a shape keeps its
id across builds (and re-imports) however the Source reorders or adds shapes.
"""

import uuid
from collections.abc import Sequence
from typing import Any

from shapely.geometry import Point, mapping

from ski_line_scraper.config import Style
from ski_line_scraper.model import Kind, Shape

_NAMESPACE = uuid.UUID("6f1f5c1e-4f0a-4c39-9d43-2a0d1c6b8a11")


def feature_collection(
    folder_title: str, shapes: Sequence[Shape], styles: dict[Kind, Style], caveat: str = ""
) -> dict[str, Any]:
    folder_id = str(uuid.uuid5(_NAMESPACE, folder_title))
    features: list[dict[str, Any]] = [
        {
            "type": "Feature",
            "id": folder_id,
            "geometry": None,
            "properties": {
                "class": "Folder",
                "title": folder_title,
                "visible": True,
                "labelVisible": True,
            },
        }
    ]
    for shape in shapes:
        is_marker = isinstance(shape.geometry, Point)
        style = {
            key: value
            for key, value in styles[shape.kind].items()
            if key.startswith("marker-") == is_marker
        }
        features.append(
            {
                "type": "Feature",
                "id": str(uuid.uuid5(_NAMESPACE, f"{folder_title}/{shape.key}")),
                "geometry": mapping(shape.geometry),
                "properties": {
                    "class": "Marker" if is_marker else "Shape",
                    "title": shape.title,
                    "description": description(shape, caveat),
                    "folderId": folder_id,
                    **style,
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


def description(shape: Shape, caveat: str = "") -> str:
    """The CalTopo description: the Source's text, the Source page URL, then the Source's
    caveat, each if any."""
    return "\n\n".join(part for part in (shape.description, shape.url, caveat) if part)
