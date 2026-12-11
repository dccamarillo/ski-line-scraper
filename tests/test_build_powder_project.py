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
`pages/<id>.html` are recorded route pages for 7000858 and 7000295, trimmed to the title
bar, statistics and text (head, scripts, comments and the ratings section onward removed).
The other routes' pages are not cached (as if `fetch` had not reached them yet).
"""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from ski_line_scraper.build import run_build
from ski_line_scraper.cache import MissingCacheError, SourceCache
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


def test_routes_whose_page_is_not_fetched_yet_link_back_without_text(workdir: Path) -> None:
    report = build(workdir)

    shapes = shapes_by_title(colorado_pp(workdir))
    url = "https://www.powderproject.com/trail/7000143/dragontail-couloir"
    assert shapes["Dragontail Couloir"]["properties"]["description"] == url
    assert shapes["Dragontail Couloir trailhead"]["properties"]["description"] == url
    assert report == (
        "Colorado / Powder Project: 1 Descent, 1 Ascent, 2 Trailhead\n"
        "\n"
        "Powder Project:\n"
        "  - 3 routes have no text because their pages are not fetched yet "
        "(run `ski-lines fetch` to continue)\n"
    )


TORREYS_DESCRIPTION = """\
Difficulty: Easy/Intermediate
Rating: 3.7 stars (3 votes)
Length: 6.4 mi (10.3 km)
Vert: 4,314' up (1,315 m), 0' down (0 m)
High: 14,126' (4,306 m)
Low: 9,812' (2,991 m)
Slope: 13% avg (7°), 36% max (20°)

Description
This route shows the full approach to Torreys Peak. Since CR 321 to the Grizzly Gulch \
turn off and the Grays Peak trailhead is not maintained, you can't drive very far up the \
road until May. So, worst case is that you have to start from the parking lot at the \
Bakerville exit from I-70.

From there, follow Stevens Gulch Road. Only about a mile up the road, you'll pass the \
turnoff for Grizzly Gulch which would bring you to the base of Emperor Couloir, the \
Tuning Forks, and Grizzly Couloir, however, that's not where we're going so continue \
on, up 321.The road ends at the Grays Peak trailhead, where you'll find a parking area, \
some maps, and a bathroom.

From here, it's often best skinning to follow the creek, under the bridge. If it's \
later in the spring, that will be melted out, and you'll need to follow the summer \
trail. Either way, head up Stevens Gulch and gain views of Grays and Torreys as you come \
around Kelso Mountain.

Once Torreys in in full view, make sure that you move right, to the gap between some \
moraine features and the ridge between Kelso Mountain and Torreys. You should have a \
wonderful view of Dead Dog Couloir at this point. Take a left and start gaining \
altitude on the west side of the moraine features. Follow these up into the Grays Peak \
Bowl. Traverse this bowl while gaining elevation to make the saddle between Grays and \
Torreys (preferably, avoid the cornice that often develops on this saddle). Once there, \
head north to the summit of Torreys Peak (it's closer than it looks).

https://www.powderproject.com/trail/7000858/torreys-peak"""


def test_descriptions_hold_the_statistics_the_route_text_and_the_url(workdir: Path) -> None:
    build(workdir)

    shapes = shapes_by_title(colorado_pp(workdir))
    assert shapes["Torreys Peak"]["properties"]["description"] == TORREYS_DESCRIPTION


def test_leaves_out_routes_outside_colorado_including_near_the_border(workdir: Path) -> None:
    report = build(workdir)

    assert set(shapes_by_title(colorado_pp(workdir))) == {
        "Dragontail Couloir",
        "Dragontail Couloir trailhead",
        "Torreys Peak",
        "Torreys Peak trailhead",
    }
    assert report.startswith("Colorado / Powder Project: 1 Descent, 1 Ascent, 2 Trailhead\n")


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
        "  - 3 routes have no text because their pages are not fetched yet "
        "(run `ski-lines fetch` to continue)\n"
    )


def test_missing_sitemaps_fail_with_a_message_to_run_fetch(workdir: Path) -> None:
    (workdir / "cache" / "powder-project" / "sitemap-trails-1.xml").unlink()

    with pytest.raises(MissingCacheError, match=r"sitemap-trails-1\.xml.*Run `ski-lines fetch`"):
        build(workdir)


def test_descriptions_include_need_to_know_before_the_description(workdir: Path) -> None:
    # A test Region around Mount Washington, NH, so Central Gully (7000295) is built.
    (workdir / "mount-washington.geojson").write_text(
        json.dumps(
            {
                "type": "Polygon",
                "coordinates": [
                    [[-71.4, 44.2], [-71.2, 44.2], [-71.2, 44.4], [-71.4, 44.4], [-71.4, 44.2]]
                ],
            }
        )
    )
    config = workdir / "config.toml"
    config.write_text(
        config.read_text()
        + '\n[regions.mount-washington]\ntitle = "Mount Washington"\n'
        + 'boundary = "mount-washington.geojson"\n'
    )

    build(workdir)

    path = workdir / "output" / "mount-washington" / "powder-project.geojson"
    shapes = shapes_by_title(json.loads(path.read_text()))
    assert shapes["Central Gully"]["properties"]["description"] == (
        "Difficulty: Very Difficult\n"
        "Rating: 4.3 stars (3 votes)\n"
        "Length: 0.3 mi (0.5 km)\n"
        "Vert: 0' up (0 m), 898' down (274 m)\n"
        "High: 5,247' (1,599 m)\n"
        "Low: 4,349' (1,326 m)\n"
        "Slope: 52% avg (28°), 64% max (33°)\n"
        "\n"
        "Need to Know\n"
        "This route is typically an ice climbing/ ascent route and extra caution should be "
        "given on the descent. 1/3 from the bottom, there is an ice bulge that varies greatly "
        "in size depending on the season that can either be sent or rappelled (50-75ft in "
        "length and approximately 55 Degrees).\n"
        "\n"
        "Description\n"
        "Skin up Tuckerman Ravine Trail until you meet the Huntington Ravine Fire Road. Take "
        "the fire road to the Harvard Cabin and continue to Huntington Ravine. Carefully "
        "ascend the fan of the Ravine up the most prominent line. Hikers right provides "
        "several islands of safety on the ascent. The gully tops out at the Alpine Garden "
        "Trail, but due to high winds is sometimes blown out and not skiable from the flats "
        "of the alpine garden.\n"
        "\n"
        "This is a steep and committing ski line and requires the ability to self-arrest.\n"
        "\n"
        "https://www.powderproject.com/trail/7000295/central-gully"
    )


def move_start(workdir: Path, route_id: str, lon: float, lat: float) -> None:
    path = workdir / "cache" / "powder-project" / "routes" / f"{route_id}.json"
    feature = json.loads(path.read_text())
    feature["properties"]["start"] = [lon, lat]
    path.write_text(json.dumps(feature))


def test_a_trailhead_goes_to_the_region_of_its_route_wherever_it_lies(workdir: Path) -> None:
    # Dragontail Couloir (Colorado) starting just north of the border, in Wyoming; Border
    # Chute (Wyoming) starting just south of it, in Colorado.
    move_start(workdir, "7000143", -105.67715, 41.01)
    move_start(workdir, "9900001", -106.2, 40.99)

    build(workdir)

    found = set(shapes_by_title(colorado_pp(workdir)))
    assert "Dragontail Couloir trailhead" in found
    assert "Border Chute trailhead" not in found


def test_routes_and_pages_that_failed_to_download_are_absent_and_reported(
    workdir: Path,
) -> None:
    cache = SourceCache(workdir / "cache", "powder-project")
    (workdir / "cache" / "powder-project" / "routes" / "7000143.json").unlink()
    cache.record_failure("routes/7000143.json", "HTTP 410 for route 7000143")
    for route_id in ("7000857", "9900001"):
        cache.record_failure(f"pages/{route_id}.html", f"HTTP 404 for page {route_id}")

    report = build(workdir)

    assert "Dragontail Couloir" not in shapes_by_title(colorado_pp(workdir))
    assert report == (
        "Colorado / Powder Project: 1 Ascent, 1 Trailhead\n"
        "\n"
        "Powder Project:\n"
        "  - pages/7000857.html not downloaded: HTTP 404 for page 7000857"
        " (`ski-lines fetch --refresh powder-project` retries it)\n"
        "  - pages/9900001.html not downloaded: HTTP 404 for page 9900001"
        " (`ski-lines fetch --refresh powder-project` retries it)\n"
        "  - routes/7000143.json not downloaded: HTTP 410 for route 7000143"
        " (`ski-lines fetch --refresh powder-project` retries it)\n"
    )
