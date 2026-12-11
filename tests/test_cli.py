"""The command line: `ski-lines fetch` and `ski-lines build`."""

import shutil
from pathlib import Path

import pytest

from ski_line_scraper.cli import main
from ski_line_scraper.config import load_config
from ski_line_scraper.model import Kind
from ski_line_scraper.sources import front_range_skimo, powder_project
from tests.support import (
    BCR_INDEX_URL,
    FIXTURE_CACHE,
    REPO,
    FakeClock,
    FakeTransport,
    write_test_config,
)


def test_build_prints_the_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = write_test_config(tmp_path)
    shutil.copytree(FIXTURE_CACHE, tmp_path / "cache")

    assert main(["build", "--config", str(config)]) == 0

    assert capsys.readouterr().out == (
        "Colorado / Backcountry Recon: 2 Descent, 1 Hazard, 3 Landmark\n"
        "Colorado / Powder Project: 1 Descent, 1 Ascent, 2 Trailhead\n"
        "Colorado / Front Range Skimo: 12 Descent, 8 Ascent, 5 Trailhead, 3 Landmark\n"
        "\n"
        "Backcountry Recon:\n"
        "  - Dogleg [dogleg-fb8db722]: Descent by geometry (width 96 m, elongation 7.9)\n"
        "\n"
        "Powder Project:\n"
        "  - 3 routes have no text because their pages are not fetched yet "
        "(run `ski-lines fetch` to continue)\n"
        "\n"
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


def test_build_with_an_empty_cache_tells_you_to_run_fetch(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = write_test_config(tmp_path)

    assert main(["build", "--config", str(config)]) == 1

    err = capsys.readouterr().err
    assert "backcountry-recon" in err
    assert "Run `ski-lines fetch` first" in err


def test_shipped_config_defines_colorado_and_a_style_for_every_kind() -> None:
    config = load_config(REPO / "config.toml")

    assert [r.title for r in config.regions] == ["Colorado"]
    assert config.styles[Kind.TRAILHEAD]["marker-symbol"] == "circle-p"


def test_fetch_refresh_of_an_unknown_source_names_the_known_ones(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = write_test_config(tmp_path)
    clock = FakeClock()
    transport = FakeTransport(clock, {})

    assert main(["fetch", "--refresh", "nope", "--config", str(config)], transport, clock) == 1

    err = capsys.readouterr().err
    assert "unknown Source 'nope'" in err
    assert "backcountry-recon" in err
    assert transport.urls == []


@pytest.mark.parametrize("refresh", [["--refresh"], ["--refresh", "backcountry-recon"]])
def test_fetch_refresh_all_or_one_source(tmp_path: Path, refresh: list[str]) -> None:
    config = write_test_config(tmp_path)
    clock = FakeClock()
    empty_sitemap = b'<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"/>'
    transport = FakeTransport(
        clock,
        {
            BCR_INDEX_URL: b"<kml/>",
            powder_project.SITEMAP_URL: empty_sitemap,
            front_range_skimo.SITEMAP_URL: empty_sitemap,
            front_range_skimo.caltopo_url(front_range_skimo.CALTOPO_MAP_ID): b"{}",
        },
    )

    assert main(["fetch", *refresh, "--config", str(config)], transport, clock) == 0

    assert BCR_INDEX_URL in transport.urls


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ('[backcountry-recon.kind]\nx = "couloir"\n', "'couloir' is not one of descent"),
        ('[backcountry-recon.kinds]\nx = "zone"\n', "unknown table [backcountry-recon.kinds]"),
        ("[backcountry-recon.kind\n", "cannot read overrides"),
    ],
)
def test_build_rejects_an_invalid_overrides_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], overrides: str, message: str
) -> None:
    config = write_test_config(tmp_path, overrides)

    assert main(["build", "--config", str(config)]) == 1

    err = capsys.readouterr().err
    assert message in err
    assert "overrides.toml" in err


def test_build_fails_when_the_configured_overrides_file_is_missing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = write_test_config(tmp_path, "")
    (tmp_path / "overrides.toml").unlink()

    assert main(["build", "--config", str(config)]) == 1

    assert "cannot read overrides" in capsys.readouterr().err
