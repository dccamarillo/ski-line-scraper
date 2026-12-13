# ski-line-scraper

Collects backcountry ski terrain published by third-party **Sources** and turns it into
CalTopo-style GeoJSON, one file per **Region** × **Source**, for importing by hand into a
CalTopo map (see `GLOSSARY.md` for the vocabulary and `docs/adr/` for decisions).

Sources so far: Backcountry Recon, Powder Project, Front Range Skimo.

## Setup

```sh
uv sync
```

## Running

Two steps, both reading `config.toml` (pass `--config path` to use another file):

```sh
uv run ski-lines fetch   # download each Source into the raw cache (cache/)
uv run ski-lines build   # offline: cache + config -> output/<region>/<source>.geojson
```

- `fetch` is polite: a minimum gap between requests per Source, a browser-like
  User-Agent, and per-Source denylisted URLs that are never requested. Index resources
  (e.g. Backcountry Recon's `Index.kml`) are re-downloaded every run; individual items are
  downloaded only once, so an interrupted fetch resumes where it stopped.
  `fetch --refresh` re-downloads cached items too, for every Source;
  `fetch --refresh <source>` (e.g. `backcountry-recon`) does so for that Source only.
  An item that is gone for good (e.g. HTTP 404 or 410) is skipped and recorded under
  `cache/<source>/.failed/`, so later runs don't retry it until `--refresh`; `fetch`
  logs it and `build` leaves it out and lists it in the report. Other errors (server
  errors, rate limiting, network failures) and failing index resources stop the fetch:
  run it again to resume.
- Powder Project is collected under ADR-0001: one request per 60 s, and two per route
  (its geometry and its page, for the text and statistics), so the first full crawl
  (every route worldwide) takes roughly 34-66 hours. Interrupt it at any time and
  run `fetch` again to continue; `build` uses whatever routes are cached so far and the
  report says how many are still missing.
- `build` never touches the network. It keeps only shapes inside each Region's boundary
  (a Powder Project Trailhead goes with its route),
  styles them by kind from `config.toml` (each description is the Source's text, its page
  URL and, for Sources that publish one, their caveat, e.g. Backcountry Recon's "All
  Mapped Areas are Approximations"), writes `output/<region>/<source>.geojson` and
  prints a report (also saved to `output/report.txt`). If the cache is missing data
  (other than items recorded as failed) it fails and tells you to run `fetch`.

Import each `output/<region>/<source>.geojson` into that Region's CalTopo map; each lands
in a single folder named after its Source. To refresh a Source, delete its folder in
CalTopo and import the new file.

## Configuration

`config.toml` holds the cache and output locations, the Regions (name + boundary GeoJSON)
and the style scheme (CalTopo properties per kind). The format is documented at the top
of `config.toml` and in `src/ski_line_scraper/config.py`.

`overrides.toml` (its path is the config's `overrides` key) holds hand-edited corrections
that win over every automatic rule, keyed by Source and the shape's stable key, e.g.:

```toml
[backcountry-recon.kind]
dogleg-fb8db722 = "zone"
```

Front Range Skimo shapes can also be matched to a route by hand, by route id
(`<peak page slug>#<route number>`, as shown in the report), or forced to have no match
with `""` (TOML has no null), which leaves the shape title-only and stops the report
listing it as unmatched:

```toml
[front-range-skimo.match]
"caltopo/e3550f1a-b55d-4fba-8dee-cfaca01dcf2d" = "toll#1"
"mymaps/znBCC7UUSsGY.kGmvwI_qPfks/4-summit-lake-bowl-850493eb" = ""
```

Kind overrides work for every Source; match overrides only for Front Range Skimo. The
build report lists any override that no longer matches a shape, names a route that no
longer exists, or is a match override for another Source. The format is documented in `src/ski_line_scraper/overrides.py`.

## Development

```sh
uv run ruff check && uv run ruff format --check && uv run mypy src tests && uv run pytest
```

Tests never hit the network: they run `build` on a fixture cache (`tests/fixtures/cache/`,
trimmed from recorded responses) and `fetch` against a fake HTTP transport and fake clock.
