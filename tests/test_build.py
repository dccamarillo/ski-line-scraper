"""Build seam: a fixture cache plus a test config in, CalTopo GeoJSON and a report out."""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from ski_line_scraper.build import run_build
from ski_line_scraper.cache import MissingCacheError
from ski_line_scraper.config import load_config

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


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    """A working directory with a test config and a copy of the fixture cache."""
    boundary = REPO / "regions" / "colorado.geojson"
    (tmp_path / "config.toml").write_text(TEST_CONFIG.format(boundary=boundary))
    shutil.copytree(FIXTURE_CACHE, tmp_path / "cache")
    return tmp_path


def build(workdir: Path) -> str:
    return run_build(load_config(workdir / "config.toml"))


def colorado_bcr(workdir: Path) -> dict[str, Any]:
    path = workdir / "output" / "colorado" / "backcountry-recon.geojson"
    result: dict[str, Any] = json.loads(path.read_text())
    return result


def by_title(collection: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        f["properties"]["title"]: f
        for f in collection["features"]
        if f["properties"]["class"] != "Folder"
    }


def test_writes_one_backcountry_recon_folder_holding_every_shape(workdir: Path) -> None:
    build(workdir)

    collection = colorado_bcr(workdir)
    assert collection["type"] == "FeatureCollection"
    folders = [f for f in collection["features"] if f["properties"]["class"] == "Folder"]
    assert len(folders) == 1
    folder = folders[0]
    assert folder["geometry"] is None
    assert folder["properties"]["title"] == "Backcountry Recon"
    others = [f for f in collection["features"] if f is not folder]
    assert others
    assert {f["properties"]["folderId"] for f in others} == {folder["id"]}


def test_leaves_out_shapes_outside_colorado(workdir: Path) -> None:
    build(workdir)

    titles = set(by_title(colorado_bcr(workdir)))
    # Avalanche Bowl and Pt. 9152 are on Teton Pass, Wyoming.
    assert titles == {
        "Dogleg",
        "Cliff Band",
        "Herman Gulch Shuttle Parking",
        "Bridge",
        "Benchmark",
        "N1",
    }


def test_classifies_by_fill_colour_and_styles_by_kind(workdir: Path) -> None:
    build(workdir)

    shapes = by_title(colorado_bcr(workdir))
    zone = shapes["Dogleg"]["properties"]  # blue fill
    assert zone["class"] == "Shape"
    assert (zone["stroke"], zone["fill"], zone["fill-opacity"]) == ("#00AA00", "#00AA00", 0.1)
    hazard = shapes["Cliff Band"]["properties"]  # red fill
    assert (hazard["stroke"], hazard["fill"], hazard["fill-opacity"]) == ("#CC0000", "#CC0000", 0.3)
    parking = shapes["Herman Gulch Shuttle Parking"]["properties"]  # yellow fill
    assert (parking["stroke"], parking["fill"]) == ("#808080", "#808080")
    bridge = shapes["Bridge"]["properties"]  # yellow line
    assert (bridge["stroke"], bridge["stroke-width"]) == ("#808080", 2)
    assert not any(key.startswith("marker-") for key in bridge)


def test_points_are_landmark_markers(workdir: Path) -> None:
    build(workdir)

    benchmark = by_title(colorado_bcr(workdir))["Benchmark"]
    assert benchmark["geometry"] == {
        "type": "Point",
        "coordinates": [-106.3019194620844, 39.60145379755148],
    }
    props = benchmark["properties"]
    assert props["class"] == "Marker"
    assert (props["marker-color"], props["marker-symbol"]) == ("808080", "point")
    assert "stroke" not in props


def test_keeps_the_geometry_the_source_drew(workdir: Path) -> None:
    build(workdir)

    shapes = by_title(colorado_bcr(workdir))
    dogleg = shapes["Dogleg"]["geometry"]
    assert dogleg["type"] == "Polygon"
    ring = dogleg["coordinates"][0]
    assert len(ring) == 17
    assert ring[0] == [-105.8530563609693, 39.64140192577639]
    bridge = shapes["Bridge"]["geometry"]
    assert bridge["type"] == "LineString"
    assert bridge["coordinates"][0] == [-105.8606558006475, 39.70072688682387]


def test_report_counts_each_kind_per_region_and_source(workdir: Path) -> None:
    report = build(workdir)

    expected = "Colorado / Backcountry Recon: 1 Zone, 1 Hazard, 4 Landmark\n"
    assert report == expected
    assert (workdir / "output" / "report.txt").read_text() == expected


def test_missing_cache_fails_with_a_message_to_run_fetch(workdir: Path) -> None:
    shutil.rmtree(workdir / "cache")

    with pytest.raises(MissingCacheError, match=r"Run `ski-lines fetch` first"):
        build(workdir)
    assert not (workdir / "output").exists()
