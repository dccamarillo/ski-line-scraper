"""Build seam for Backcountry Recon classification: a fixture Index.kml in, kinds out.

Each test writes a small Index.kml of fixture shapes into a fresh cache, runs build and
reads the Colorado Backcountry Recon GeoJSON and the report. Synthetic shapes are
rectangles of a given size in metres, placed near Loveland Pass, Colorado.
"""

import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from shapely.geometry import LineString, Polygon

from ski_line_scraper.build import run_build
from ski_line_scraper.config import load_config
from ski_line_scraper.sources.backcountry_recon import BackcountryRecon, shape_key
from ski_line_scraper.sources.backcountry_recon_pages import page_key, page_url
from tests.support import write_test_config

# KML colours are aabbggrr.
_STYLES = """
<Style id="blue"><LineStyle><color>ff0055ff</color></LineStyle>
  <PolyStyle><color>7fff0000</color></PolyStyle></Style>
<Style id="red"><LineStyle><color>ff0000ff</color></LineStyle>
  <PolyStyle><color>330000ff</color></PolyStyle></Style>
<Style id="yellow"><LineStyle><color>ff00ffff</color></LineStyle>
  <PolyStyle><color>7f00ffff</color></PolyStyle></Style>
<Style id="plain"><IconStyle><scale>1.1</scale></IconStyle></Style>
"""

_ORIGIN = (-105.88, 39.66)  # lon, lat near Loveland Pass
_M_PER_DEG_LAT = 111_320.0


def _lonlat(point: tuple[float, float]) -> tuple[float, float]:
    """Metres east/north of the origin to lon/lat."""
    x, y = point
    lon0, lat0 = _ORIGIN
    m_per_deg_lon = _M_PER_DEG_LAT * math.cos(math.radians(lat0))
    return lon0 + x / m_per_deg_lon, lat0 + y / _M_PER_DEG_LAT


@dataclass(eq=False)
class Placemark:
    name: str
    coords: list[tuple[float, float]]  # metres from the origin
    style: str | None = "blue"
    link: str | None = None
    kind: str = "Polygon"  # or "LineString"

    def kml(self) -> str:
        coords = " ".join(f"{lon:.7f},{lat:.7f},0" for lon, lat in map(_lonlat, self.coords))
        style = f"<styleUrl>#{self.style}</styleUrl>" if self.style else ""
        description = (
            f'<description><![CDATA[Text. <a href="{self.link}">- More Info -</a>]]></description>'
            if self.link
            else ""
        )
        if self.kind == "Polygon":
            geometry = (
                "<Polygon><outerBoundaryIs><LinearRing><coordinates>"
                f"{coords}</coordinates></LinearRing></outerBoundaryIs></Polygon>"
            )
        else:
            geometry = f"<LineString><coordinates>{coords}</coordinates></LineString>"
        return f"<Placemark><name>{self.name}</name>{description}{style}{geometry}</Placemark>"


def rectangle(
    name: str,
    width: float,
    length: float,
    *,
    at: tuple[float, float] = (0.0, 0.0),
    angle: float = 0.0,
    style: str | None = "blue",
    link: str | None = None,
) -> Placemark:
    """A `width` x `length` metre rectangle centred `at`, its long side `angle` degrees
    anticlockwise from east."""
    a = math.radians(angle)
    along = (math.cos(a) * length / 2, math.sin(a) * length / 2)
    across = (-math.sin(a) * width / 2, math.cos(a) * width / 2)
    corners = [
        (at[0] + sa * along[0] + sc * across[0], at[1] + sa * along[1] + sc * across[1])
        for sa, sc in ((-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1))
    ]
    return Placemark(name, corners, style=style, link=link)


def line(
    name: str,
    *,
    at: tuple[float, float] = (0.0, 0.0),
    style: str | None = None,
    link: str | None = None,
) -> Placemark:
    """A 300 m line running north from `at`."""
    return Placemark(name, [at, (at[0], at[1] + 300)], style=style, link=link, kind="LineString")


def kml(*folders: list[Placemark]) -> str:
    body = "".join(
        f"<Folder><name>F{n}</name>{''.join(p.kml() for p in folder)}</Folder>"
        for n, folder in enumerate(folders)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        f"{_STYLES}{body}</Document></kml>"
    )


@dataclass
class Built:
    features: list[dict[str, Any]]
    report: str

    def kinds(self) -> dict[str, str]:
        """Title -> kind label, read back from each feature's style."""
        return {f["properties"]["title"]: _kind(f["properties"]) for f in self.features}

    def notes(self) -> list[str]:
        """The report's notes under the Backcountry Recon heading, without the bullets."""
        if "\nBackcountry Recon:\n" not in self.report:
            return []
        section = self.report.split("\nBackcountry Recon:\n", 1)[1]
        return [line.removeprefix("  - ") for line in section.splitlines()]


def _kind(props: dict[str, Any]) -> str:
    # The test config gives every kind a distinct stroke (or marker) colour.
    by_colour = {
        "#FF0000": "Descent",
        "#0000FF": "Ascent",
        "#00AA00": "Zone",
        "#CC0000": "Hazard",
        "#808080": "Landmark",
    }
    if props["class"] == "Marker":
        return "Trailhead" if props["marker-color"] == "000000" else "Landmark"
    return by_colour[props["stroke"]]


@pytest.fixture
def build_kml(tmp_path: Path) -> Any:
    def build(document: str, overrides: str | None = None) -> Built:
        write_test_config(tmp_path, overrides)
        cache = tmp_path / "cache" / "backcountry-recon"
        cache.mkdir(parents=True, exist_ok=True)
        (cache / "Index.kml").write_text(document)
        # An empty Zone page for every linked page, as if fetched.
        for href in re.findall(r'href="[^"]+"', document):
            if url := page_url(href):
                page = cache / page_key(url)
                page.parent.mkdir(parents=True, exist_ok=True)
                page.write_text("")
        report = run_build(load_config(tmp_path / "config.toml"), [BackcountryRecon()])
        path = tmp_path / "output" / "colorado" / "backcountry-recon.geojson"
        features = [
            f
            for f in json.loads(path.read_text())["features"]
            if f["properties"]["class"] != "Folder"
        ]
        return Built(features, report)

    return build


PAGE = "http://www.backcountryrecon.com/colorado/loveland-pass/"


def test_a_placemark_in_two_folders_appears_once(build_kml: Any) -> None:
    basin = rectangle("Geneva Basin", 1000, 1400, link=PAGE + "geneva-basin/")
    other = rectangle("Geneva Basin", 1000, 1400, at=(3000, 0), link=PAGE + "geneva-basin/")

    built = build_kml(kml([basin], [basin, other]))

    assert [f["properties"]["title"] for f in built.features] == ["Geneva Basin"] * 2


def test_skiable_shapes_without_other_clues_are_classified_by_width_and_elongation(
    build_kml: Any,
) -> None:
    built = build_kml(
        kml(
            [
                rectangle("Narrow", 100, 300, at=(0, 0)),
                rectangle("Wide but long", 150, 700, at=(2000, 0)),
                rectangle("Wide and stubby", 150, 450, at=(4000, 0)),
                rectangle("Broad", 300, 1500, at=(6000, 0)),
                # Its bounding box is ~600 m square; its rotated rectangle is 60 m wide.
                rectangle("Diagonal strip", 60, 800, at=(8000, 0), angle=45),
            ]
        )
    )

    assert built.kinds() == {
        "Narrow": "Descent",
        "Wide but long": "Descent",
        "Wide and stubby": "Zone",
        "Broad": "Zone",
        "Diagonal strip": "Descent",
    }


def test_report_lists_every_shape_decided_by_geometry(build_kml: Any) -> None:
    built = build_kml(
        kml(
            [
                rectangle("Narrow", 100, 300, at=(0, 0)),
                rectangle("Broad", 300, 1500, at=(2000, 0)),
                rectangle("Hazard", 100, 300, at=(4000, 0), style="red"),
            ]
        )
    )

    notes = built.notes()
    assert len(notes) == 2
    narrow, broad = notes
    assert narrow.startswith("Narrow [narrow-") and "Descent by geometry" in narrow
    assert "width 100 m" in narrow and "elongation 3.0" in narrow
    assert broad.startswith("Broad [broad-") and "Zone by geometry" in broad
    assert "width 300 m" in broad and "elongation 5.0" in broad


def test_name_keywords_decide_before_geometry(build_kml: Any) -> None:
    broad, narrow = (400, 1200), (50, 400)
    built = build_kml(
        kml(
            [
                rectangle("Grand Central Couloir", *broad, at=(0, 0)),
                rectangle("Purex Chute", *broad, at=(2000, 0)),
                rectangle("No Snow Gully", *broad, at=(4000, 0)),
                rectangle("The Slot", *broad, at=(6000, 0)),
                rectangle("Notch", *broad, at=(8000, 0)),
                rectangle("Lift Line", *broad, at=(10000, 0)),
                rectangle("Cross Couloirs", *broad, at=(12000, 0)),
                rectangle("Hassell Peak Lake Bowl", *narrow, at=(0, 3000)),
                rectangle("Mt Sniktau Northeast Face", *narrow, at=(2000, 3000)),
                rectangle("East Ridge", *narrow, at=(4000, 3000)),
                rectangle("No Name Trees", *narrow, at=(6000, 3000)),
                rectangle("Cat's Hat Glades", *narrow, at=(8000, 3000)),
                rectangle("Geneva Basin", *narrow, at=(10000, 3000)),
                rectangle("East Cirque", *narrow, at=(12000, 3000)),
                # The last keyword names the thing: a couloir off a face, a bowl's ridge.
                rectangle("Face Couloir", *broad, at=(0, 6000)),
                rectangle("Couloir Bowl", *narrow, at=(2000, 6000)),
                # Keywords are whole words.
                rectangle("Mainline", *broad, at=(4000, 6000)),
            ]
        )
    )

    assert built.kinds() == {
        "Grand Central Couloir": "Descent",
        "Purex Chute": "Descent",
        "No Snow Gully": "Descent",
        "The Slot": "Descent",
        "Notch": "Descent",
        "Lift Line": "Descent",
        "Cross Couloirs": "Descent",
        "Hassell Peak Lake Bowl": "Zone",
        "Mt Sniktau Northeast Face": "Zone",
        "East Ridge": "Zone",
        "No Name Trees": "Zone",
        "Cat's Hat Glades": "Zone",
        "Geneva Basin": "Zone",
        "East Cirque": "Zone",
        "Face Couloir": "Descent",
        "Couloir Bowl": "Zone",
        "Mainline": "Zone",
    }
    assert [note.split(" [")[0] for note in built.notes()] == ["Mainline"]


def test_unstyled_lines_with_a_page_link_are_descents(build_kml: Any) -> None:
    maroon = "http://www.backcountryrecon.com/colorado/elk-mountains/aspen/maroon-bowl/"
    built = build_kml(
        kml(
            [
                line("N1", at=(0, 0), link=maroon),
                line("Green Trees", at=(100, 0), style="plain", link=maroon),
                line("Silver Streak", at=(2000, 0)),  # a ski-area trail name, no link
            ]
        )
    )

    assert built.kinds() == {
        "N1": "Descent",
        "Green Trees": "Descent",
        "Silver Streak": "Landmark",
    }
    assert built.notes() == []


def test_yellow_ascent_route_lines_are_ascents(build_kml: Any) -> None:
    built = build_kml(
        kml(
            [
                line("Approximate Ascent Route", at=(0, 0), style="yellow"),
                line("Skin Track", at=(200, 0), style="yellow"),
                line("Approach from Eldora", at=(400, 0), style="yellow"),
                line("Bridge", at=(600, 0), style="yellow"),
                rectangle("Ascent Parking", 30, 60, at=(800, 0), style="yellow"),
            ]
        )
    )

    assert built.kinds() == {
        "Approximate Ascent Route": "Ascent",
        "Skin Track": "Ascent",
        "Approach from Eldora": "Ascent",
        "Bridge": "Landmark",
        "Ascent Parking": "Landmark",
    }


BCR = "http://www.backcountryrecon.com"


def test_differently_named_shapes_sharing_a_page_are_descents(build_kml: Any) -> None:
    neva = BCR + "/colorado/front-range/mt-neva/"
    built = build_kml(
        kml(
            [
                # Each would be a Zone by name or by geometry on its own.
                rectangle("Northeast Slopes", 110, 130, at=(0, 0), link=neva),
                rectangle("Juliet", 300, 600, at=(500, 0), link=neva),
                rectangle("Phoebe", 300, 600, at=(1000, 0), link=neva),
                # One name drawn twice is not a group: each falls through to geometry.
                rectangle("Hawaii", 300, 600, at=(3000, 0), link=BCR + "/c/hawaii/"),
                rectangle("Hawaii", 300, 600, at=(3500, 0), link=BCR + "/c/hawaii/"),
            ]
        )
    )

    assert sorted(built.kinds().items()) == [
        ("Hawaii", "Zone"),
        ("Juliet", "Descent"),
        ("Northeast Slopes", "Descent"),
        ("Phoebe", "Descent"),
    ]
    assert sorted(note.split(" [")[0] for note in built.notes()) == ["Hawaii", "Hawaii"]


def test_page_links_match_across_scheme_trailing_slash_and_old_paths(build_kml: Any) -> None:
    built = build_kml(
        kml(
            [
                rectangle("A1", 300, 600, at=(0, 0), link=BCR + "/colorado/x/a/"),
                rectangle(
                    "A2",
                    300,
                    600,
                    at=(500, 0),
                    link="https://www.backcountryrecon.com/colorado/x/a",
                ),
                # Old-style path to the same page: same slug, a few hundred metres away.
                rectangle("B1", 300, 600, at=(0, 2000), link=BCR + "/colorado/front-range/mt-b/"),
                rectangle("B2", 300, 600, at=(500, 2000), link=BCR + "/colorado/gilpin/mt-b"),
                # Same slug, 20 km apart: two different pages.
                rectangle("C1", 300, 600, at=(0, 4000), link=BCR + "/colorado/berthoud/c/"),
                rectangle("C2", 300, 600, at=(20000, 4000), link=BCR + "/colorado/clear/c/"),
            ]
        )
    )

    assert built.kinds() == {
        "A1": "Descent",
        "A2": "Descent",
        "B1": "Descent",
        "B2": "Descent",
        "C1": "Zone",
        "C2": "Zone",
    }


def test_a_much_larger_zone_named_member_is_the_zone_outline(build_kml: Any) -> None:
    def page(slug: str) -> str:
        return f"{BCR}/colorado/aspen/{slug}/"

    built = build_kml(
        kml(
            [
                rectangle("Maroon Bowl", 900, 1000, at=(0, 0), link=page("maroon-bowl")),
                line("N1", at=(0, 0), link=page("maroon-bowl")),
                line("N2", at=(100, 0), link=page("maroon-bowl")),
                rectangle("Rock Springs Bowl", 500, 500, at=(3000, 0), link=page("rock")),
                rectangle("Why Not", 150, 400, at=(3500, 0), link=page("rock")),
                # Not much larger: both are Descents.
                rectangle("Riley Bowl", 500, 600, at=(6000, 0), link=page("huntsman")),
                rectangle("Elk Bowl", 450, 600, at=(6600, 0), link=page("huntsman")),
                # Much larger but not Zone-named: both are Descents.
                rectangle("Four Pines", 700, 1000, at=(9000, 0), link=page("four-pines")),
                rectangle("Broken Branch", 40, 200, at=(9500, 0), link=page("four-pines")),
            ]
        )
    )

    assert built.kinds() == {
        "Maroon Bowl": "Zone",
        "N1": "Descent",
        "N2": "Descent",
        "Rock Springs Bowl": "Zone",
        "Why Not": "Descent",
        "Riley Bowl": "Descent",
        "Elk Bowl": "Descent",
        "Four Pines": "Descent",
        "Broken Branch": "Descent",
    }
    assert built.notes() == []


def key_of(title: str, built: Built) -> str:
    """A shape's key, read from its geometry-fallback note in the report."""
    for note in built.notes():
        if note.startswith(f"{title} ["):
            return note.split(" [", 1)[1].split("]", 1)[0]
    raise AssertionError(f"no note for {title}")


def test_an_override_forces_a_shapes_kind_and_style(build_kml: Any) -> None:
    document = kml([rectangle("Narrow", 100, 300), rectangle("Broad", 300, 1500, at=(2000, 0))])
    narrow = key_of("Narrow", build_kml(document))

    built = build_kml(document, f'[backcountry-recon.kind]\n"{narrow}" = "zone"\n')

    assert built.kinds() == {"Narrow": "Zone", "Broad": "Zone"}
    narrow_props = next(
        f["properties"] for f in built.features if f["properties"]["title"] == "Narrow"
    )
    assert (narrow_props["fill"], narrow_props["fill-opacity"]) == ("#00AA00", 0.1)


def key(placemark: Placemark) -> str:
    """The placemark's shape key, derived as documented (name slug + geometry hash)."""
    points = [
        (float(f"{lon:.7f}"), float(f"{lat:.7f}")) for lon, lat in map(_lonlat, placemark.coords)
    ]
    geometry = Polygon(points) if placemark.kind == "Polygon" else LineString(points)
    return shape_key(placemark.name, geometry)


def test_overrides_win_over_every_classification_step(build_kml: Any) -> None:
    neva = BCR + "/colorado/front-range/mt-neva/"
    by_colour = rectangle("Cliff Band", 100, 300, at=(0, 0), style="red")
    by_yellow_line = line("Skin Track", at=(2000, 0), style="yellow")
    by_unstyled_line = line("N1", at=(4000, 0), link=BCR + "/c/maroon/")
    by_shared_page = rectangle("Juliet", 300, 600, at=(6000, 0), link=neva)
    sibling = rectangle("Phoebe", 300, 600, at=(6500, 0), link=neva)
    by_name = rectangle("East Bowl", 50, 400, at=(8000, 0))
    by_geometry = rectangle("Broad", 300, 1500, at=(10000, 0))
    overrides = {
        by_colour: "descent",
        by_yellow_line: "hazard",
        by_unstyled_line: "ascent",
        by_shared_page: "zone",
        by_name: "descent",
        by_geometry: "landmark",
    }
    document = kml(list(overrides) + [sibling])
    entries = "".join(f'"{key(p)}" = "{kind}"\n' for p, kind in overrides.items())

    built = build_kml(document, "[backcountry-recon.kind]\n" + entries)

    assert built.kinds() == {
        "Cliff Band": "Descent",
        "Skin Track": "Hazard",
        "N1": "Ascent",
        "Juliet": "Zone",
        "Phoebe": "Descent",
        "East Bowl": "Descent",
        "Broad": "Landmark",
    }
    assert not any("matches no shape" in note for note in built.notes())
