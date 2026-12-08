"""Build seam, Front Range Skimo: its fixture cache in, Colorado CalTopo GeoJSON out.

The fixture cache (tests/fixtures/cache/front-range-skimo/) is trimmed from recorded
responses: the sitemap (toll, evans, mount-mahler plus -old and blog pages), the shared
CalTopo map 12M99 (seven shapes and markers), the three peak pages and the two Google My
Maps KMLs they link to (Evans by a My Maps link, Mount Mahler by a Drive link).

The peak pages keep their "+ ROUTES" sections: Toll has one route, Evans four numbered
routes under a shared "1, 2, 3, 4 – North Face" heading with no Rating lines, Mount
Mahler three routes after a shared approach. The Mount Mahler My Maps ("Never Summer
Mountains") also holds lines for neighbouring peaks, such as "1 - East Bowls".
"""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from ski_line_scraper.build import run_build
from ski_line_scraper.config import load_config
from ski_line_scraper.sources.front_range_skimo import FrontRangeSkimo
from tests.support import FIXTURE_CACHE, write_test_config


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    write_test_config(tmp_path)
    shutil.copytree(FIXTURE_CACHE / "front-range-skimo", tmp_path / "cache" / "front-range-skimo")
    return tmp_path


def build(workdir: Path) -> str:
    return run_build(load_config(workdir / "config.toml"), [FrontRangeSkimo()])


def colorado_frsm(workdir: Path) -> dict[str, Any]:
    path = workdir / "output" / "colorado" / "front-range-skimo.geojson"
    result: dict[str, Any] = json.loads(path.read_text())
    return result


def shapes(collection: dict[str, Any]) -> list[dict[str, Any]]:
    return [f for f in collection["features"] if f["properties"]["class"] != "Folder"]


def titles(collection: dict[str, Any]) -> set[str]:
    return {f["properties"]["title"] for f in shapes(collection)}


def test_caltopo_and_my_maps_shapes_land_in_one_front_range_skimo_folder(workdir: Path) -> None:
    build(workdir)

    collection = colorado_frsm(workdir)
    folders = [f for f in collection["features"] if f["properties"]["class"] == "Folder"]
    assert [f["properties"]["title"] for f in folders] == ["Front Range Skimo"]
    assert {f["properties"]["folderId"] for f in shapes(collection)} == {folders[0]["id"]}
    found = titles(collection)
    # From the shared CalTopo map.
    assert {"Mount Toll Southeast Face", "Boreas Pass"} <= found
    # From the Evans My Maps (linked with edit?mid=) and Mount Mahler's (a Drive link).
    assert {"3 - Diamond", "1 - East Bowls"} <= found


def kinds_by_title(workdir: Path) -> dict[str, str]:
    """Each title's style, named by the test config's stroke or marker colour."""
    names = {
        "#FF0000": "descent",
        "#0000FF": "ascent",
        "000000": "trailhead",
        "808080": "landmark",
    }
    result: dict[str, str] = {}
    for feature in shapes(colorado_frsm(workdir)):
        props = feature["properties"]
        colour = props["marker-color"] if props["class"] == "Marker" else props["stroke"]
        result.setdefault(props["title"], names[colour])
    return result


def test_approach_and_exit_lines_are_ascents_and_other_lines_descents(workdir: Path) -> None:
    build(workdir)

    kinds = kinds_by_title(workdir)
    # CalTopo: named as an approach or exit, or drawn with the chevron pattern alone.
    assert kinds["Blue Lake & Mitchell Lake Trail Approach"] == "ascent"
    assert kinds["Long Lake Trailhead Exit"] == "ascent"  # dotted, but named an exit
    assert kinds["Bald Mountain North Ridge Tour"] == "ascent"  # chevrons, no keyword
    assert kinds["Mount Toll Southeast Face"] == "descent"
    assert kinds["Pawnee Couloir"] == "descent"
    # My Maps: named as an approach, or drawn red (untitled lines too); blue lines descend.
    assert kinds["Approach from Summit Lake"] == "ascent"
    assert kinds["Snow shortcut"] == "ascent"
    assert kinds["Untitled"] == "ascent"
    assert kinds["3 - Diamond"] == "descent"
    assert kinds["1 - East Bowls"] == "descent"


def test_markers_are_trailheads_when_parking_and_landmarks_otherwise(workdir: Path) -> None:
    build(workdir)

    kinds = kinds_by_title(workdir)
    # CalTopo's parking symbol, even without "trailhead" in the name.
    assert kinds["Boreas Pass"] == "trailhead"
    # My Maps pins named as a trailhead or parking.
    assert kinds["Colorado River Trailhead"] == "trailhead"
    assert kinds["Summit Lake Trailhead"] == "trailhead"
    assert kinds["Mount Evans Parking Lot"] == "trailhead"
    # Summits and other pins.
    assert kinds["Mount Evans 14,265'"] == "landmark"
    assert kinds["Point 44"] == "landmark"


def test_report_counts_every_shape_from_both_maps_and_caltopo_folders_are_not_written(
    workdir: Path,
) -> None:
    report = build(workdir)

    assert report.splitlines()[0] == (
        "Colorado / Front Range Skimo: 12 Descent, 8 Ascent, 5 Trailhead, 3 Landmark"
    )
    found = titles(colorado_frsm(workdir))
    assert not found & {"Indian Peaks - Blue Lake Zone", "Summit County"}


def test_my_maps_shapes_link_to_the_peak_page_that_links_their_map(workdir: Path) -> None:
    build(workdir)

    descriptions = {
        f["properties"]["title"]: f["properties"]["description"]
        for f in shapes(colorado_frsm(workdir))
    }
    assert descriptions["3 - Diamond"] == "https://www.frontrangeskimo.com/evans"
    assert descriptions["1 - East Bowls"] == "https://www.frontrangeskimo.com/mount-mahler"
    # Which peak a CalTopo shape belongs to is left to route matching.
    assert descriptions["Mount Toll Southeast Face"] == ""
