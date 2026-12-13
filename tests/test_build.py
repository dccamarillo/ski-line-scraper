"""Build seam: a fixture cache plus a test config in, CalTopo GeoJSON and a report out."""

import json
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from shapely.geometry import Point

from ski_line_scraper.build import run_build
from ski_line_scraper.cache import MissingCacheError, SourceCache
from ski_line_scraper.config import load_config
from ski_line_scraper.http import FetchPolicy
from ski_line_scraper.model import Kind, ParseResult, Shape
from ski_line_scraper.overrides import SourceOverrides
from ski_line_scraper.sources.backcountry_recon import BackcountryRecon
from tests.support import FIXTURE_CACHE, write_test_config


@pytest.fixture
def workdir(tmp_path: Path) -> Path:
    """A working directory with a test config and a copy of the fixture cache."""
    write_test_config(tmp_path)
    shutil.copytree(FIXTURE_CACHE, tmp_path / "cache")
    return tmp_path


def build(workdir: Path) -> str:
    return run_build(load_config(workdir / "config.toml"), [BackcountryRecon()])


class StubSource:
    """A Source whose parse returns fixed shapes and notes, ignoring the cache."""

    name = "stub"
    title = "Stub"
    caveat = ""
    matches_route_text = False
    policy = FetchPolicy(min_gap=0.0)

    def __init__(self, result: ParseResult) -> None:
        self.result = result

    def fetch(self, session: object) -> None:
        pass

    def parse(self, cache: SourceCache, overrides: SourceOverrides) -> ParseResult:
        return self.result


def landmark(title: str, description: str = "", url: str | None = None) -> Shape:
    # Golden, Colorado.
    geometry = Point(-105.22, 39.75)
    return Shape(
        Kind.LANDMARK, title, geometry, key=title.lower(), description=description, url=url
    )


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
    descent = shapes["Dogleg"]["properties"]  # blue fill, a 70 m wide couloir
    assert descent["class"] == "Shape"
    assert (descent["stroke"], descent["stroke-width"], descent["pattern"]) == (
        "#FF0000",
        3,
        "solid",
    )
    assert "fill" not in descent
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

    assert report.splitlines()[0] == "Colorado / Backcountry Recon: 2 Descent, 1 Hazard, 3 Landmark"
    assert (workdir / "output" / "report.txt").read_text() == report


def test_missing_cache_fails_with_a_message_to_run_fetch(workdir: Path) -> None:
    shutil.rmtree(workdir / "cache")

    with pytest.raises(MissingCacheError, match=r"Run `ski-lines fetch` first"):
        build(workdir)
    assert not (workdir / "output").exists()


def test_description_holds_the_source_text_then_the_page_url(workdir: Path) -> None:
    stub = StubSource(
        ParseResult(
            shapes=[
                landmark("Both", "Steep and rocky.", "https://stub.example/both"),
                landmark("Text only", "Just text."),
                landmark("Url only", url="https://stub.example/url"),
                landmark("Neither"),
            ]
        )
    )
    run_build(load_config(workdir / "config.toml"), [stub])

    path = workdir / "output" / "colorado" / "stub.geojson"
    shapes = by_title(json.loads(path.read_text()))
    descriptions = {title: f["properties"]["description"] for title, f in shapes.items()}
    assert descriptions == {
        "Both": "Steep and rocky.\n\nhttps://stub.example/both",
        "Text only": "Just text.",
        "Url only": "https://stub.example/url",
        "Neither": "",
    }


def test_report_lists_each_sources_notes_under_its_title(workdir: Path) -> None:
    stub = StubSource(ParseResult(shapes=[landmark("Hut")], notes=["first note", "second note"]))
    quiet = StubSource(ParseResult(shapes=[]))
    quiet.name, quiet.title = "quiet", "Quiet"

    report = run_build(load_config(workdir / "config.toml"), [stub, quiet])

    assert report == (
        "Colorado / Stub: 1 Landmark\n"
        "Colorado / Quiet: nothing\n"
        "\n"
        "Stub:\n"
        "  - first note\n"
        "  - second note\n"
    )


def test_backcountry_recon_keys_are_name_slug_and_geometry_hash(workdir: Path) -> None:
    cache = SourceCache(workdir / "cache", "backcountry-recon")
    first = BackcountryRecon().parse(cache, SourceOverrides()).shapes
    second = BackcountryRecon().parse(cache, SourceOverrides()).shapes

    keys = [s.key for s in first]
    assert keys == [s.key for s in second]
    assert len(set(keys)) == len(keys)
    key_by_title = {s.title: s.key for s in first}
    assert key_by_title["Herman Gulch Shuttle Parking"].startswith("herman-gulch-shuttle-parking-")
    for key in keys:
        slug, digest = key.rsplit("-", 1)
        assert slug and len(digest) == 8 and int(digest, 16) >= 0


def test_shapes_linking_a_zone_page_carry_its_full_text_then_the_page_url(
    workdir: Path,
) -> None:
    build(workdir)

    shapes = by_title(colorado_bcr(workdir))
    assert shapes["Dogleg"]["properties"]["description"] == (
        "This steep W-SW facing couloir can be accessed by climbing the chute or by hiking up "
        "the ridge from the road. This is a frequent avalanche path.\n"
        "\n"
        "It\u2019s a short run that ends at the road & the switchback.\n"
        "\n"
        "Trailheads:\n"
        "- Loveland Pass Switchback: This is the hitchhiking spot for runs on the North side "
        "of Loveland Pass\n"
        "- Loveland Pass Summit *(Winter Only)\n"
        "\n"
        "https://www.backcountryrecon.com/colorado/loveland-pass/dogleg/\n"
        "\n"
        "Backcountry Recon: All Mapped Areas are Approximations."
    )
    assert shapes["N1"]["properties"]["description"] == (
        "Maroon Bowl is accessed from the gates along the hike to Highland Bowl. It ranges from "
        "North facing to West. Avalanche danger is extreme. It all funnels into one big terrain "
        "trap. Exit to the North along the road.\n"
        "\n"
        "Trailheads:\n"
        "- T-Lazy-7: This is the Winter Closure for Maroon Creek Rd\n"
        "\n"
        "https://www.backcountryrecon.com/colorado/elk-mountains/aspen/maroon-bowl/\n"
        "\n"
        "Backcountry Recon: All Mapped Areas are Approximations."
    )


def test_shapes_without_a_zone_page_link_have_only_the_caveat_as_description(
    workdir: Path,
) -> None:
    build(workdir)

    shapes = by_title(colorado_bcr(workdir))
    # Cliff Band has placemark text but no "More Info" link; Bridge has no description.
    for title in ("Cliff Band", "Herman Gulch Shuttle Parking", "Bridge", "Benchmark"):
        description = shapes[title]["properties"]["description"]
        assert description == "Backcountry Recon: All Mapped Areas are Approximations.", title


def test_missing_zone_page_fails_with_a_message_to_run_fetch(workdir: Path) -> None:
    (
        workdir
        / "cache"
        / "backcountry-recon"
        / "pages"
        / "colorado"
        / "loveland-pass"
        / "dogleg.html"
    ).unlink()

    with pytest.raises(MissingCacheError, match=r"dogleg\.html"):
        build(workdir)


def test_kind_overrides_apply_to_any_source_and_stale_ones_are_reported(tmp_path: Path) -> None:
    config = write_test_config(
        tmp_path,
        '[stub.kind]\nhut = "trailhead"\ngone = "zone"\n\n[no-such-source.kind]\nhut = "zone"\n',
    )
    stub = StubSource(ParseResult(shapes=[landmark("Hut"), landmark("Peak")], notes=["a note"]))

    report = run_build(load_config(config), [stub])

    assert report == (
        "Colorado / Stub: 1 Trailhead, 1 Landmark\n"
        "\n"
        "Stub:\n"
        "  - a note\n"
        "  - override [gone] = zone: matches no shape\n"
        "\n"
        "Overrides:\n"
        "  - [no-such-source]: no Source named no-such-source\n"
    )
    path = tmp_path / "output" / "colorado" / "stub.geojson"
    hut = by_title(json.loads(path.read_text()))["Hut"]["properties"]
    assert hut["marker-symbol"] == "circle-p"


def test_an_override_keeps_matching_its_shape_across_rebuilds_of_the_same_cache(
    workdir: Path,
) -> None:
    first = build(workdir)
    note = next(line for line in first.splitlines() if line.startswith("  - Dogleg ["))
    dogleg = note.split("[", 1)[1].split("]", 1)[0]
    write_test_config(workdir, f'[backcountry-recon.kind]\n"{dogleg}" = "zone"\n')

    for _ in range(2):
        report = build(workdir)

        assert "matches no shape" not in report
        assert by_title(colorado_bcr(workdir))["Dogleg"]["properties"]["stroke"] == "#00AA00"


def feature_ids(workdir: Path) -> dict[str, str]:
    path = workdir / "output" / "colorado" / "stub.geojson"
    return {title: f["id"] for title, f in by_title(json.loads(path.read_text())).items()}


def test_feature_ids_stay_the_same_when_the_source_adds_a_shape_before_them(
    workdir: Path,
) -> None:
    config = load_config(workdir / "config.toml")
    run_build(config, [StubSource(ParseResult(shapes=[landmark("Hut"), landmark("Peak")]))])
    before = feature_ids(workdir)

    added = [landmark("New"), landmark("Hut"), landmark("Peak")]
    run_build(config, [StubSource(ParseResult(shapes=added))])
    after = feature_ids(workdir)

    assert (after["Hut"], after["Peak"]) == (before["Hut"], before["Peak"])
    assert len(set(after.values())) == 3


def test_feature_ids_follow_the_shape_key_not_the_title(workdir: Path) -> None:
    config = load_config(workdir / "config.toml")
    run_build(config, [StubSource(ParseResult(shapes=[landmark("Hut")]))])
    before = feature_ids(workdir)["Hut"]

    renamed = replace(landmark("Hut"), title="Hut (renamed)")
    run_build(config, [StubSource(ParseResult(shapes=[renamed]))])

    assert feature_ids(workdir)["Hut (renamed)"] == before


def test_match_overrides_for_a_source_that_does_not_match_route_text_are_reported(
    tmp_path: Path,
) -> None:
    config = write_test_config(tmp_path, '[stub.match]\nhut = "hut-page#1"\npeak = ""\n')
    stub = StubSource(ParseResult(shapes=[landmark("Hut"), landmark("Peak")]))

    report = run_build(load_config(config), [stub])

    assert report == (
        "Colorado / Stub: 2 Landmark\n"
        "\n"
        "Stub:\n"
        "  - match override [hut] = hut-page#1: Stub has no route text to match\n"
        '  - match override [peak] = "": Stub has no route text to match\n'
    )


def test_backcountry_recon_reports_match_overrides_instead_of_dropping_them(
    workdir: Path,
) -> None:
    write_test_config(workdir, '[backcountry-recon.match]\n"dogleg" = "dogleg#1"\n')

    report = build(workdir)

    assert "  - match override [dogleg] = dogleg#1: Backcountry Recon has no route text" in report


def test_a_sources_caveat_ends_every_description_of_its_shapes(workdir: Path) -> None:
    stub = StubSource(
        ParseResult(
            shapes=[landmark("Both", "Steep.", "https://stub.example/both"), landmark("Neither")]
        )
    )
    stub.caveat = "Stub shapes are rough sketches."

    run_build(load_config(workdir / "config.toml"), [stub])

    path = workdir / "output" / "colorado" / "stub.geojson"
    shapes = by_title(json.loads(path.read_text()))
    descriptions = {title: f["properties"]["description"] for title, f in shapes.items()}
    assert descriptions == {
        "Both": "Steep.\n\nhttps://stub.example/both\n\nStub shapes are rough sketches.",
        "Neither": "Stub shapes are rough sketches.",
    }


def test_a_shape_that_follows_another_goes_to_that_shapes_regions(workdir: Path) -> None:
    golden, wyoming = Point(-105.22, 39.75), Point(-106.2, 41.5)
    stub = StubSource(
        ParseResult(
            shapes=[
                Shape(Kind.DESCENT, "Inside", golden.buffer(0.001).exterior, key="inside"),
                Shape(Kind.TRAILHEAD, "Inside TH", wyoming, key="inside-th", follows="inside"),
                Shape(Kind.DESCENT, "Outside", wyoming.buffer(0.001).exterior, key="outside"),
                Shape(Kind.TRAILHEAD, "Outside TH", golden, key="outside-th", follows="outside"),
            ]
        )
    )

    run_build(load_config(workdir / "config.toml"), [stub])

    path = workdir / "output" / "colorado" / "stub.geojson"
    assert set(by_title(json.loads(path.read_text()))) == {"Inside", "Inside TH"}


def test_a_page_that_failed_to_download_is_absent_and_reported(workdir: Path) -> None:
    dogleg_page = "pages/colorado/loveland-pass/dogleg.html"
    cache = SourceCache(workdir / "cache", "backcountry-recon")
    cache.record_failure(
        dogleg_page, "HTTP 404 for https://www.backcountryrecon.com/colorado/loveland-pass/dogleg/"
    )

    report = build(workdir)

    dogleg = by_title(colorado_bcr(workdir))["Dogleg"]["properties"]
    assert dogleg["description"] == "Backcountry Recon: All Mapped Areas are Approximations."
    assert report.splitlines()[-1] == (
        f"  - {dogleg_page} not downloaded: HTTP 404 for "
        "https://www.backcountryrecon.com/colorado/loveland-pass/dogleg/"
        " (`ski-lines fetch --refresh backcountry-recon` retries it)"
    )
