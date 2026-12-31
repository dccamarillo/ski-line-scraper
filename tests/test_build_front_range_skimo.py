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
from ski_line_scraper.cache import SourceCache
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


def test_my_maps_approaches_and_markers_link_to_the_peak_page_that_links_their_map(
    workdir: Path,
) -> None:
    build(workdir)

    found = descriptions(workdir)
    assert found["Approach from Summit Lake"] == "https://www.frontrangeskimo.com/evans"
    assert found["Summit Lake Trailhead"] == "https://www.frontrangeskimo.com/evans"
    assert found["Snow shortcut"] == "https://www.frontrangeskimo.com/mount-mahler"


CAVEAT = "Front Range Skimo: lines are approximations, and are not intended for use as a GPX track."


def descriptions(workdir: Path) -> dict[str, str]:
    """Each shape's description, without the Source caveat that ends every one."""
    result = {}
    for f in shapes(colorado_frsm(workdir)):
        description = f["properties"]["description"]
        assert description.endswith(CAVEAT)
        text = description.removesuffix(CAVEAT).removesuffix("\n\n")
        result[f["properties"]["title"]] = text
    return result


def test_every_description_ends_with_the_front_range_skimo_caveat(workdir: Path) -> None:
    build(workdir)

    found = [f["properties"]["description"] for f in shapes(colorado_frsm(workdir))]
    assert found
    for description in found:
        assert description == CAVEAT or description.endswith(f"\n\n{CAVEAT}")


def test_a_caltopo_shape_named_after_its_peak_and_route_gets_the_route_text(
    workdir: Path,
) -> None:
    build(workdir)

    assert descriptions(workdir)["Mount Toll Southeast Face"] == (
        "1 – Southeast Face\n"
        "Rating: II, D7\n"
        "Season: Spring, Summer\n"
        "Exposure: Southeast\n"
        "Vertical: 1,660’\n"
        "Approach Elevations: 10,080' - 12,979'\n"
        "Approach Distance: From Mitchell Lake TH: 3.5 miles, From Brainard Lake Gateway TH:"
        " 7 miles\n"
        "\n"
        "The Southeast Face of Mt Toll is the classic Indian Peaks descent. It is sought by"
        " many Front Range skiers and if you are skiing this on a weekend day during the spring"
        " do not expect a solo wilderness adventure. You may even encounter skiers that are"
        " camped at the summit! This route can be skied well into the summer. Mt Toll is a"
        " great introduction to ski mountaineering including a descent directly from the"
        " summit, a wide face for big turns and beautiful views of the Indian Peaks.\n"
        "\n"
        "Ski or hike approximately 2.5 miles to Blue Lake from the Mitchell Lake Trailhead."
        " The Mitchell Lake and Blue Lake summer trail will lead you to Blue Lake, but it can"
        " be hard to follow when the trail is covered in snow. An alternative is to skirt to"
        " southwest side of Mitchell Lake and proceed west and southwest through low angle and"
        " open terrain to regain the approximate line of the trail. If Blue Lake is frozen,"
        " carefully ski across it to the base of a wide and low angle couloir at the southwest"
        " corner of the lake. From here, make several switchbacks to the bowl at 12,000’ below"
        " the South Face of Mt Toll. Climb the South Face to the summit.\n"
        "\n"
        "https://www.frontrangeskimo.com/toll"
    )


def test_generic_names_do_not_match_a_route_on_another_peak(workdir: Path) -> None:
    build(workdir)

    found = descriptions(workdir)
    # On the shared CalTopo map, in Toll's folder, but not naming Toll: another peak's face.
    assert found["Southeast Face"] == ""
    # On Mount Mahler's My Maps, which also draws its neighbours: route 1 is Lake Agnes Bowl.
    assert found["1 - East Bowls"] == ""
    assert found["1 - South Face"] == ""
    assert found["1 Lake Agnes Bowl"].startswith("1 – Lake Agnes Bowl\nRating: II* D5\n")


def test_routes_under_a_shared_heading_get_its_stats_and_shared_approach(workdir: Path) -> None:
    build(workdir)

    diamond = descriptions(workdir)["3 - Diamond"]
    # Its own heading (rating in brackets: Evans has no Rating lines) and paragraph first.
    assert diamond.startswith("3- Diamond Couloir (I D6)\n\nThe Diamond Couloir is a great line")
    # Then the "1, 2, 3, 4 – North Face" heading's stats and shared approach.
    assert (
        "\n\n1, 2, 3, 4 – North Face\n"
        "Season: Spring, Summer\n"
        "Exposure: North\n"
        "Vertical: 700' - 1,000'\n"
        "Approach Elevations: 12,850' - 14,265'\n"
        "Approach Distance: From Summit Lake TH: 1 mile\n"
        "\n"
        "Shared approach to the bowl at 13,280’\n"
        "\n"
        "There are numerous climbs"
    ) in diamond
    assert diamond.endswith("\n\nhttps://www.frontrangeskimo.com/evans")
    assert "Apron Bowl (I D4)" not in diamond


def test_unmatched_shapes_stay_title_only_and_are_reported_with_unmatched_route_text(
    workdir: Path,
) -> None:
    report = build(workdir)

    assert descriptions(workdir)["4- Summit Lake Bowl"] == ""
    assert report.split("\n\n", 1)[1] == (
        "Front Range Skimo:\n"
        "  - unmatched shape: Pawnee Couloir [caltopo/7737685b-bdf3-447a-a567-3f49291fc0a3]\n"
        "  - unmatched shape: Southeast Face [caltopo/a25873d2-b811-4d65-95c3-29bf55949fab]\n"
        "  - unmatched shape: 4- Summit Lake Bowl"
        " [mymaps/znBCC7UUSsGY.kGmvwI_qPfks/4-summit-lake-bowl-850493eb]\n"
        "  - unmatched shape: 1 - East Bowls"
        " [mymaps/1sAzEWpZ16VuCI2R7O0w_GRF_9BY/1-east-bowls-1d729c5e]\n"
        "  - unmatched shape: 1 - South Face"
        " [mymaps/1sAzEWpZ16VuCI2R7O0w_GRF_9BY/1-south-face-fbcbc533]\n"
        "  - unmatched route text: Apron Bowl [evans#4]\n"
    )


def test_match_overrides_force_a_match_or_no_match_by_shape_key_and_route_id(
    workdir: Path,
) -> None:
    summit_lake_bowl = "mymaps/znBCC7UUSsGY.kGmvwI_qPfks/4-summit-lake-bowl-850493eb"
    toll_face = "caltopo/e3550f1a-b55d-4fba-8dee-cfaca01dcf2d"
    write_test_config(
        workdir,
        f'[front-range-skimo.match]\n"{summit_lake_bowl}" = "evans#4"\n"{toll_face}" = ""\n',
    )

    report = build(workdir)

    found = descriptions(workdir)
    assert found["4- Summit Lake Bowl"].startswith("4– Apron Bowl (I D4)\n\n")
    assert found["4- Summit Lake Bowl"].endswith("\n\nhttps://www.frontrangeskimo.com/evans")
    assert f"unmatched shape: 4- Summit Lake Bowl [{summit_lake_bowl}]" not in report
    assert "[evans#4]" not in report
    # A no-match override leaves even a shape that would match title-only; that settles it,
    # so the shape is not reported as unmatched.
    assert found["Mount Toll Southeast Face"] == ""
    assert toll_face not in report
    assert "unmatched route text: Southeast Face [toll#1]" in report


def test_match_overrides_for_a_missing_shape_or_an_unknown_route_are_reported(
    workdir: Path,
) -> None:
    pawnee = "caltopo/7737685b-bdf3-447a-a567-3f49291fc0a3"
    write_test_config(
        workdir,
        "[front-range-skimo.match]\n"
        f'"{pawnee}" = "toll#9"\n'
        '"caltopo/gone" = "toll#1"\n'
        '"mymaps/gone/also-gone" = ""\n',
    )

    report = build(workdir)

    # A route id no page has leaves the shape unmatched, and says so.
    assert descriptions(workdir)["Pawnee Couloir"] == ""
    assert f"match override [{pawnee}] = toll#9: names no route" in report
    assert f"unmatched shape: Pawnee Couloir [{pawnee}]" in report
    # Shape keys the build no longer produces.
    assert "match override [caltopo/gone] = toll#1: matches no shape" in report
    assert 'match override [mymaps/gone/also-gone] = "": matches no shape' in report
    # The stale override does not consume Toll's route: Mount Toll Southeast Face still has it.
    assert descriptions(workdir)["Mount Toll Southeast Face"].startswith("1 – Southeast Face\n")


def test_peak_pages_and_my_maps_that_failed_to_download_are_absent_and_reported(
    workdir: Path,
) -> None:
    cache = SourceCache(workdir / "cache", "front-range-skimo")
    cache.record_failure("pages/toll.html", "HTTP 404 for toll")
    cache.record_failure("mymaps/znBCC7UUSsGY.kGmvwI_qPfks.kml", "HTTP 403 for Evans My Maps")

    report = build(workdir)

    found = titles(colorado_frsm(workdir))
    assert "3 - Diamond" not in found  # on the Evans My Maps
    assert "1 - East Bowls" in found  # on the Mount Mahler My Maps
    # Mount Toll's route text is gone with its page; the CalTopo shape stays, title-only.
    assert descriptions(workdir)["Mount Toll Southeast Face"] == ""
    assert report.endswith(
        "  - mymaps/znBCC7UUSsGY.kGmvwI_qPfks.kml not downloaded: HTTP 403 for Evans My Maps"
        " (`ski-lines fetch --refresh front-range-skimo` retries it)\n"
        "  - pages/toll.html not downloaded: HTTP 404 for toll"
        " (`ski-lines fetch --refresh front-range-skimo` retries it)\n"
    )


# A second fixture cache, for the route-text formats peak pages use beyond the three above:
# trimmed real pages (apache, audubon, radiobeacon, coon-hill, neva, dry-gulch,
# berthoud-pass-hells-half-acre-and-east-side, nokhu-crags, mount-mahler, howard-mountain),
# an empty CalTopo map, and three trimmed My Maps: Dry Gulch (linked from dry-gulch), Clear
# Creek North (from coon-hill; its "1 - Northeast Face" is another peak's) and Never Summer
# (from nokhu-crags, mount-mahler and howard-mountain).
FORMATS_CACHE = Path(__file__).resolve().parent / "fixtures" / "frsm-route-formats"


@pytest.fixture
def formats_workdir(tmp_path: Path) -> Path:
    write_test_config(tmp_path)
    shutil.copytree(FORMATS_CACHE / "front-range-skimo", tmp_path / "cache" / "front-range-skimo")
    return tmp_path


def unmatched_route_text(report: str, page: str) -> dict[str, str]:
    """The report's unmatched route text on `page`: route id -> route name."""
    result = {}
    for line in report.splitlines():
        if line.startswith("  - unmatched route text: ") and f"[{page}#" in line:
            name, route_id = line.removeprefix("  - unmatched route text: ").rsplit(" [", 1)
            result[route_id.removesuffix("]")] = name
    return result


def test_bold_headings_with_a_route_prefix_are_routes_but_prose_about_routes_is_not(
    formats_workdir: Path,
) -> None:
    report = build(formats_workdir)

    # "Routes 1 and 2 have a shared approach to the tarn at 11,440'" is shared text.
    assert unmatched_route_text(report, "apache") == {
        "apache#1": "Apache Couloir",
        "apache#2": "Queens Way",
    }
    # So is "Routes 1-5 have a shared approach to Blue Lake".
    audubon = unmatched_route_text(report, "audubon")
    assert audubon["audubon#1"] == "Crooked Couloir"
    assert audubon["audubon#2"] == "South Face"
    assert not any("shared approach" in name for name in audubon.values())


def test_plain_paragraphs_of_just_a_number_and_a_name_are_route_headings(
    formats_workdir: Path,
) -> None:
    report = build(formats_workdir)

    assert unmatched_route_text(report, "radiobeacon") == {
        "radiobeacon#1": "East Face and North Chutes",
        "radiobeacon#2": "North Face",
        "radiobeacon#3": "Northeast Couloir",
        "radiobeacon#4": "Forest Lake Couloir",
        "radiobeacon#5": "Double Fall Line Couloir",
        "radiobeacon#6": "Forest Lake Bowl South",
    }
    # Coon Hill's route, on the Clear Creek North My Maps, gets its stats and paragraphs.
    southeast_face = descriptions(formats_workdir)["1 - Southeast Face"]
    assert southeast_face.startswith("1 – Southeast Face\nRating: I D5, D8\nSeason: Spring\n")
    assert "\n\nThe Southeast Face of Coon Hill is one of the most accessible" in southeast_face
    assert southeast_face.endswith("\n\nhttps://www.frontrangeskimo.com/coon-hill")


BERTHOUD = "berthoud-pass-hells-half-acre-and-east-side"


def test_single_paragraph_routes_are_named_up_to_their_rating_or_the_next_dash(
    formats_workdir: Path,
) -> None:
    report = build(formats_workdir)

    # "1 – Northeast Slopes (II D6) – These slopes are ..."
    assert unmatched_route_text(report, "neva") == {
        "neva#1": "Northeast Slopes",
        "neva#2": "Juliet",
        "neva#3": "Desdemona",
        "neva#4": "Phoebe",
    }
    # "8 - North Chute - North Chute is ...", "10 - Hanging Meadow –Just past ...".
    berthoud = unmatched_route_text(report, BERTHOUD)
    assert berthoud[f"{BERTHOUD}#8"] == "North Chute"
    assert berthoud[f"{BERTHOUD}#10"] == "Hanging Meadow"
    assert berthoud[f"{BERTHOUD}#17"] == "Bell Trail/Dunn’s Run"
    assert {f"{BERTHOUD}#{n}" for n in range(8, 19)} <= berthoud.keys()
    assert unmatched_route_text(report, "dry-gulch") == {
        "dry-gulch#1": "The Boulevard",
        "dry-gulch#2": "Pat’s Knob",
        "dry-gulch#3": "140 Acre",
        "dry-gulch#4": "The Tubes",
        "dry-gulch#5": "130 Acre",
    }


def test_a_single_paragraph_route_has_the_whole_paragraph_then_the_shared_text(
    formats_workdir: Path,
) -> None:
    # Dry Gulch's My Maps marks its routes with pins, which an override can match.
    boulevard_pin = "mymaps/z-zgjPfmW6Do.kdq3Znj-xf3Q/the-boulevard-1e653969"
    write_test_config(
        formats_workdir, f'[front-range-skimo.match]\n"{boulevard_pin}" = "dry-gulch#1"\n'
    )

    build(formats_workdir)

    boulevard = descriptions(formats_workdir)["The Boulevard"]
    assert boulevard.startswith(
        "1 - The Boulevard – This is the large gladed tree terrain on the southeast flank of"
        " Mt Trelease.\n\nDry Gulch and Mount Trelease\nSeason: Winter\n"
    )
    assert boulevard.endswith("\n\nhttps://www.frontrangeskimo.com/dry-gulch")


def test_group_headings_without_routes_of_their_own_give_one_route_per_number(
    formats_workdir: Path,
) -> None:
    three_sisters = "mymaps/1sAzEWpZ16VuCI2R7O0w_GRF_9BY/1-three-sisters-58cd6b07"
    write_test_config(
        formats_workdir, f'[front-range-skimo.match]\n"{three_sisters}" = "nokhu-crags#1B"\n'
    )

    report = build(formats_workdir)

    # "Routes 3, 4, 5 - The Autobon Couloirs", "Routes 6, 7 - Mount Audubon East Cirque".
    assert unmatched_route_text(report, "audubon") == {
        "audubon#1": "Crooked Couloir",
        "audubon#2": "South Face",
        "audubon#3": "The Autobon Couloirs",
        "audubon#4": "The Autobon Couloirs",
        "audubon#5": "The Autobon Couloirs",
        "audubon#6": "Mount Audubon East Cirque",
        "audubon#7": "Mount Audubon East Cirque",
    }
    # "5,6,7 - High Trail Cliffs (The Fingers, The Knuckle, The Choke) – These chutes ..."
    berthoud = unmatched_route_text(report, BERTHOUD)
    assert {berthoud[f"{BERTHOUD}#{n}"] for n in (5, 6, 7)} == {"High Trail Cliffs"}
    # "1A, 1B, 1C – Three Sisters": each gets the group's text, then the shared approach.
    nokhu = unmatched_route_text(report, "nokhu-crags")
    assert nokhu["nokhu-crags#1A"] == nokhu["nokhu-crags#1C"] == "Three Sisters"
    sisters = descriptions(formats_workdir)["1 - Three Sisters"]
    assert sisters.startswith("1A, 1B, 1C – Three Sisters\nRating: II D8 – D12\n")
    assert "\n\nShared Approach to 11,400’ below the East Face\n\nAll of the routes" in sisters
    assert "Grand Central Couloir & Nokhouloir" not in sisters


def test_shapes_on_a_my_maps_linked_from_several_pages_match_a_route_on_any_of_them(
    formats_workdir: Path,
) -> None:
    report = build(formats_workdir)

    # The Never Summer My Maps is linked from nokhu-crags, mount-mahler and howard-mountain,
    # and its titles don't name the peak.
    found = descriptions(formats_workdir)
    assert found["2 - X Couloirs"].startswith("2 – X Couloirs\nRating: II* D11 – D12\n")
    assert found["2 - X Couloirs"].endswith("\n\nhttps://www.frontrangeskimo.com/mount-mahler")
    assert found["1 Lake Agnes Bowl"].startswith("1 – Lake Agnes Bowl\n")
    assert found["1 - South Face"].startswith("1 - South Face\nRating: III D8\n")
    assert found["1 - South Face"].endswith("\n\nhttps://www.frontrangeskimo.com/howard-mountain")
    # "2, 3, 4 – Grand Central Couloir & Nokhouloir": the shape's number picks the route.
    grand_central = found["2 - Grand Central Couloir"]
    assert grand_central.startswith("2, 3, 4 – Grand Central Couloir & Nokhouloir\n")
    assert grand_central.endswith("\n\nhttps://www.frontrangeskimo.com/nokhu-crags")
    assert found["3 - Nokhouloir"].startswith("2, 3, 4 – Grand Central Couloir & Nokhouloir\n")
    assert unmatched_route_text(report, "nokhu-crags").keys() == {
        "nokhu-crags#1A",
        "nokhu-crags#1B",
        "nokhu-crags#1C",
        "nokhu-crags#4",
    }
    # A leading number must equal the route's: route 1A-1C are not route 1.
    assert found["1 - Three Sisters"] == ""
    assert unmatched_route_text(report, "mount-mahler") == {"mount-mahler#3": "Y Couloirs"}


def test_names_differing_by_a_direction_are_not_typos_of_each_other(
    formats_workdir: Path,
) -> None:
    build(formats_workdir)

    # "Northeast Face" is as close to "Southeast Face" as a typo, but another face.
    found = descriptions(formats_workdir)
    assert found["1 - Northeast Face"] == ""
    assert found["1 - Southeast Face"].startswith("1 – Southeast Face\n")
