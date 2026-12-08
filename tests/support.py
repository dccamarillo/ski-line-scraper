"""Shared test inputs: the test config and the recorded fixture cache."""

from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
FIXTURE_CACHE = Path(__file__).resolve().parent / "fixtures" / "cache"

TEST_CONFIG = """
cache_dir = "cache"
output_dir = "output"

[regions.colorado]
title = "Colorado"
boundary = "{boundary}"

[styles.descent]
stroke = "#FF0000"
stroke-width = 3
stroke-opacity = 1
pattern = "solid"

[styles.ascent]
stroke = "#0000FF"
stroke-width = 2
stroke-opacity = 1
pattern = "dash"

[styles.zone]
stroke = "#00AA00"
stroke-width = 1
stroke-opacity = 1
fill = "#00AA00"
fill-opacity = 0.1

[styles.hazard]
stroke = "#CC0000"
stroke-width = 1
stroke-opacity = 1
fill = "#CC0000"
fill-opacity = 0.3

[styles.trailhead]
marker-color = "000000"
marker-symbol = "circle-p"

[styles.landmark]
stroke = "#808080"
stroke-width = 2
stroke-opacity = 1
fill = "#808080"
fill-opacity = 0.2
marker-color = "808080"
marker-symbol = "point"
"""


def write_test_config(directory: Path, overrides: str | None = None) -> Path:
    """Write the test config (Colorado Region, test styles) into `directory`.

    With `overrides`, also write it as `overrides.toml` and point the config at it.
    """
    path = directory / "config.toml"
    text = TEST_CONFIG.format(boundary=REPO / "regions" / "colorado.geojson")
    if overrides is not None:
        (directory / "overrides.toml").write_text(overrides)
        text = 'overrides = "overrides.toml"\n' + text
    path.write_text(text)
    return path
