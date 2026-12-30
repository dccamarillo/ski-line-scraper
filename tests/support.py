"""Shared test inputs: the test config, the recorded fixture cache, and fake network/time."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from ski_line_scraper.http import FetchError, Response

REPO = Path(__file__).resolve().parent.parent
FIXTURE_CACHE = Path(__file__).resolve().parent / "fixtures" / "cache"
BCR_INDEX_URL = "https://www.backcountryrecon.com/maps/Index.kml"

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


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        assert seconds >= 0
        self.now += seconds


@dataclass
class Request:
    url: str
    headers: Mapping[str, str]
    at: float


NETWORK_ERROR = 0


@dataclass
class FakeTransport:
    """Serves scripted bodies by URL (404 otherwise), or a scripted error status, and logs
    every request it receives."""

    clock: FakeClock
    responses: dict[str, bytes]
    log: list[Request] = field(default_factory=list)
    statuses: dict[str, int] = field(default_factory=dict)
    # Per URL, failures served (in order) before the normal response: an HTTP status, or
    # NETWORK_ERROR for a connection failure such as a TLS handshake timeout.
    flaky: dict[str, list[int]] = field(default_factory=dict)

    def get(self, url: str, headers: Mapping[str, str]) -> Response:
        self.log.append(Request(url, dict(headers), self.clock.monotonic()))
        if self.flaky.get(url):
            failure = self.flaky[url].pop(0)
            if failure == NETWORK_ERROR:
                raise FetchError(f"request to {url} failed: handshake timed out")
            return Response(failure, b"error")
        if url in self.statuses:
            return Response(self.statuses[url], b"error")
        if url in self.responses:
            return Response(200, self.responses[url])
        return Response(404, b"not found")

    @property
    def urls(self) -> list[str]:
        return [r.url for r in self.log]
