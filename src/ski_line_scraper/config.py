"""Configuration, read from a TOML file (see `config.toml` at the repo root).

Format::

    cache_dir = "cache"      # raw responses written by `fetch`, read by `build`
    output_dir = "output"    # GeoJSON files and the report written by `build`
    overrides = "overrides.toml"  # optional: hand-edited corrections (see `overrides`)

    [regions.colorado]                       # the key names the output sub-directory
    title = "Colorado"
    boundary = "regions/colorado.geojson"    # GeoJSON geometry, Feature or FeatureCollection

    [styles.descent]          # one table per Kind: descent ascent zone hazard trailhead landmark
    stroke = "#FF0000"        # CalTopo properties, copied verbatim onto the features of that Kind:
    stroke-width = 3          #   keys starting with "marker-" go on Markers (points),
    pattern = "solid"         #   all other keys go on Shapes (lines and polygons).

Relative paths are resolved against the directory holding the config file.
"""

import json
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from ski_line_scraper.model import Kind
from ski_line_scraper.overrides import Overrides, OverridesError, load_overrides

Style = dict[str, Any]


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Region:
    key: str
    title: str
    boundary: BaseGeometry


@dataclass(frozen=True)
class Config:
    cache_dir: Path
    output_dir: Path
    regions: list[Region]
    styles: dict[Kind, Style]
    overrides: Overrides = field(default_factory=Overrides)


def load_config(path: Path) -> Config:
    try:
        raw = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise ConfigError(f"cannot read config {path}: {e}") from e
    base = path.parent
    try:
        regions = [
            Region(key, table["title"], _load_boundary(base / table["boundary"]))
            for key, table in raw["regions"].items()
        ]
        styles = {Kind(key): dict(table) for key, table in raw["styles"].items()}
        missing = [k.value for k in Kind if k not in styles]
        if missing:
            raise ConfigError(f"config {path} has no style for: {', '.join(missing)}")
        return Config(
            cache_dir=base / raw["cache_dir"],
            output_dir=base / raw["output_dir"],
            regions=regions,
            styles=styles,
            overrides=load_overrides(base / raw["overrides"])
            if "overrides" in raw
            else Overrides(),
        )
    except OverridesError as e:
        raise ConfigError(str(e)) from e
    except (KeyError, ValueError) as e:
        raise ConfigError(f"invalid config {path}: {e!r}") from e


def _load_boundary(path: Path) -> BaseGeometry:
    data = json.loads(path.read_text())
    if data["type"] == "FeatureCollection":
        return unary_union([shape(f["geometry"]) for f in data["features"]])
    if data["type"] == "Feature":
        return shape(data["geometry"])
    return shape(data)
