"""`build`: cache + config -> one CalTopo GeoJSON per Region x Source, plus a report.

Works offline. Output layout::

    <output_dir>/<region key>/<source name>.geojson
    <output_dir>/report.txt

A shape goes to a Region if it intersects the Region's boundary, or if the shape it
`follows` does (so a Trailhead goes with its Route).

The report has one count line per Region x Source, then, for each Source whose parse
returned notes, a blank line, a "<Source title>:" heading and one "  - <note>" per note.
Kind overrides (see `overrides`) are applied to every Source's parse result first; stale
ones become notes of their Source, as do match overrides for a Source that does not match
route text. Overrides for an unknown Source are listed last under "Overrides:".
"""

import json
from collections import Counter
from collections.abc import Sequence

import shapely

from ski_line_scraper.cache import SourceCache
from ski_line_scraper.caltopo import feature_collection
from ski_line_scraper.config import Config, Region
from ski_line_scraper.model import Kind, ParseResult, Shape
from ski_line_scraper.overrides import SourceOverrides, apply_kinds
from ski_line_scraper.sources import Source, all_sources


def run_build(config: Config, sources: Sequence[Source] | None = None) -> str:
    """Write the GeoJSON files and the report; return the report text.

    Raises `MissingCacheError` before writing anything if the cache lacks data.
    """
    sources = all_sources() if sources is None else sources
    parsed = []
    for source in sources:
        overrides = config.overrides.for_source(source.name)
        result = source.parse(SourceCache(config.cache_dir, source.name), overrides)
        result = apply_kinds(result, overrides)
        if not source.matches_route_text:
            result = ParseResult(
                result.shapes, [*result.notes, *_ignored_matches(source, overrides)]
            )
        parsed.append((source, result))

    lines = []
    for region in config.regions:
        shapely.prepare(region.boundary)
        region_dir = config.output_dir / region.key
        region_dir.mkdir(parents=True, exist_ok=True)
        for source, result in parsed:
            inside = _inside(region, result.shapes)
            collection = feature_collection(source.title, inside, config.styles, source.caveat)
            (region_dir / f"{source.name}.geojson").write_text(json.dumps(collection, indent=1))
            counts = Counter(s.kind for s in inside)
            summary = ", ".join(f"{counts[k]} {k.label}" for k in Kind if counts[k])
            lines.append(f"{region.title} / {source.title}: {summary or 'nothing'}")

    for source, result in parsed:
        if result.notes:
            lines += ["", f"{source.title}:", *(f"  - {note}" for note in result.notes)]
    unknown = config.overrides.unknown_sources(source.name for source in sources)
    if unknown:
        lines += ["", "Overrides:", *(f"  - [{name}]: no Source named {name}" for name in unknown)]

    report = "\n".join(lines) + "\n"
    (config.output_dir / "report.txt").write_text(report)
    return report


def _ignored_matches(source: Source, overrides: SourceOverrides) -> list[str]:
    """Notes for match overrides of a Source that has no route text to match."""
    return [
        f"match override [{key}] = {route or '""'}: {source.title} has no route text to match"
        for key, route in overrides.matches.items()
    ]


def _inside(region: Region, shapes: Sequence[Shape]) -> list[Shape]:
    """The shapes in `region`: those intersecting it, and those following one that does."""
    keys = {s.key for s in shapes if s.follows is None and region.boundary.intersects(s.geometry)}
    return [s for s in shapes if (s.follows if s.follows is not None else s.key) in keys]
