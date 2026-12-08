"""Build seam for Powder Project: the fixture cache in, Colorado x Powder Project out.

Fixture cache (`tests/fixtures/cache/powder-project/`): `sitemap.xml` is verbatim;
`sitemap-trails-0.xml` is trimmed to four recorded routes, whose `routes/<id>.json` are
verbatim API responses:
- 7000143 Dragontail Couloir (Grand Lake, CO): ski line (drawTrail=1)
- 7000858 Torreys Peak (Georgetown, CO): ascent (drawRide=1)
- 7000295 Central Gully (Pinkham Notch, NH): ski line outside Colorado
- 7000857 Mt. Rainier: South Face via Fuhrer Finger (WA): ski line outside Colorado
`sitemap-trails-1.xml` and `routes/9900001.json` ("Border Chute") are SYNTHETIC: a copy of
Dragontail's response moved to a line about 250 m north of Colorado's border, in Wyoming.
"""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from ski_line_scraper.build import run_build
from ski_line_scraper.cache import MissingCacheError
from ski_line_scraper.config import load_config
from ski_line_scraper.sources.powder_project import PowderProject
from tests.support import FIXTURE_CACHE, write_test_config


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    write_test_config(tmp_path)
    shutil.copytree(FIXTURE_CACHE, tmp_path / "cache")
    return tmp_path


def build(workdir: Path) -> str:
    return run_build(load_config(workdir / "config.toml"), [PowderProject()])


def colorado_pp(workdir: Path) -> dict[str, Any]:
    path = workdir / "output" / "colorado" / "powder-project.geojson"
    result: dict[str, Any] = json.loads(path.read_text())
    return result


def shapes_by_title(collection: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        f["properties"]["title"]: f
        for f in collection["features"]
        if f["properties"]["class"] != "Folder"
    }


def test_writes_one_powder_project_folder_holding_every_shape(workdir: Path) -> None:
    build(workdir)

    collection = colorado_pp(workdir)
    folders = [f for f in collection["features"] if f["properties"]["class"] == "Folder"]
    assert [f["properties"]["title"] for f in folders] == ["Powder Project"]
    others = [f for f in collection["features"] if f is not folders[0]]
    assert others
    assert {f["properties"]["folderId"] for f in others} == {folders[0]["id"]}


def test_ski_lines_are_descents_and_ascents_are_ascents(workdir: Path) -> None:
    build(workdir)

    shapes = shapes_by_title(colorado_pp(workdir))
    dragontail = shapes["Dragontail Couloir"]
    assert dragontail["geometry"]["type"] == "LineString"
    assert dragontail["geometry"]["coordinates"][0] == [-105.67715, 40.31251]
    assert len(dragontail["geometry"]["coordinates"]) == 27
    # Test config: Descent stroke #FF0000 solid, Ascent stroke #0000FF dash.
    assert (dragontail["properties"]["stroke"], dragontail["properties"]["pattern"]) == (
        "#FF0000",
        "solid",
    )
    torreys = shapes["Torreys Peak"]["properties"]
    assert (torreys["class"], torreys["stroke"], torreys["pattern"]) == ("Shape", "#0000FF", "dash")


def test_each_routes_start_point_is_a_trailhead_marker(workdir: Path) -> None:
    build(workdir)

    shapes = shapes_by_title(colorado_pp(workdir))
    trailhead = shapes["Dragontail Couloir trailhead"]
    assert trailhead["geometry"] == {"type": "Point", "coordinates": [-105.67715, 40.31251]}
    props = trailhead["properties"]
    assert (props["class"], props["marker-symbol"]) == ("Marker", "circle-p")
    assert shapes["Torreys Peak trailhead"]["geometry"]["coordinates"] == [-105.80498, 39.69145]


def test_shapes_link_back_to_the_route_page(workdir: Path) -> None:
    build(workdir)

    shapes = shapes_by_title(colorado_pp(workdir))
    url = "https://www.powderproject.com/trail/7000143/dragontail-couloir"
    assert shapes["Dragontail Couloir"]["properties"]["description"] == url
    assert shapes["Dragontail Couloir trailhead"]["properties"]["description"] == url


def test_leaves_out_routes_outside_colorado_including_near_the_border(workdir: Path) -> None:
    report = build(workdir)

    assert set(shapes_by_title(colorado_pp(workdir))) == {
        "Dragontail Couloir",
        "Dragontail Couloir trailhead",
        "Torreys Peak",
        "Torreys Peak trailhead",
    }
    assert report == "Colorado / Powder Project: 1 Descent, 1 Ascent, 2 Trailhead\n"


def test_routes_not_fetched_yet_are_left_out_and_counted_in_the_report(workdir: Path) -> None:
    (workdir / "cache" / "powder-project" / "routes" / "7000858.json").unlink()

    report = build(workdir)

    assert "Torreys Peak" not in shapes_by_title(colorado_pp(workdir))
    assert report == (
        "Colorado / Powder Project: 1 Descent, 1 Trailhead\n"
        "\n"
        "Powder Project:\n"
        "  - 1 routes listed in the sitemaps are not fetched yet "
        "(run `ski-lines fetch` to continue)\n"
    )


def test_missing_sitemaps_fail_with_a_message_to_run_fetch(workdir: Path) -> None:
    (workdir / "cache" / "powder-project" / "sitemap-trails-1.xml").unlink()

    with pytest.raises(MissingCacheError, match=r"sitemap-trails-1\.xml.*Run `ski-lines fetch`"):
        build(workdir)
