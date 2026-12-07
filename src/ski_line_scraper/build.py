"""`build`: cache + config -> one CalTopo GeoJSON per Region x Source, plus a report.

Works offline. Output layout::

    <output_dir>/<region key>/<source name>.geojson
    <output_dir>/report.txt
"""

import json
from collections import Counter
from collections.abc import Sequence

import shapely

from ski_line_scraper.cache import SourceCache
from ski_line_scraper.caltopo import feature_collection
from ski_line_scraper.config import Config
from ski_line_scraper.model import Kind
from ski_line_scraper.sources import Source, all_sources


def run_build(config: Config, sources: Sequence[Source] | None = None) -> str:
    """Write the GeoJSON files and the report; return the report text.

    Raises `MissingCacheError` before writing anything if the cache lacks data.
    """
    sources = all_sources() if sources is None else sources
    parsed = [
        (source, source.parse(SourceCache(config.cache_dir, source.name))) for source in sources
    ]

    lines = []
    for region in config.regions:
        shapely.prepare(region.boundary)
        region_dir = config.output_dir / region.key
        region_dir.mkdir(parents=True, exist_ok=True)
        for source, shapes in parsed:
            inside = [s for s in shapes if region.boundary.intersects(s.geometry)]
            collection = feature_collection(source.title, inside, config.styles)
            (region_dir / f"{source.name}.geojson").write_text(json.dumps(collection, indent=1))
            counts = Counter(s.kind for s in inside)
            summary = ", ".join(f"{counts[k]} {k.label}" for k in Kind if counts[k])
            lines.append(f"{region.title} / {source.title}: {summary or 'nothing'}")

    report = "\n".join(lines) + "\n"
    (config.output_dir / "report.txt").write_text(report)
    return report
