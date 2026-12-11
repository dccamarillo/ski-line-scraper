"""The overrides file: hand-edited corrections that win over every automatic rule.

One TOML file (its path is the config's `overrides` key) with one table per Source,
named by the Source's `name`, and inside it one sub-table per kind of override, keyed
by Shape `key` (see `model.Shape`)::

    [backcountry-recon.kind]          # force a shape's Kind
    dogleg-fb8db722 = "zone"          # descent ascent zone hazard trailhead landmark

    [front-range-skimo.match]         # force a shape's route text (Front Range Skimo)
    "caltopo/e3550f1a-..." = "toll#1" # route id: "<peak page slug>#<route number>"
    "caltopo/7737685b-..." = ""       # "" forces no match: the shape stays title-only

Every Source gets its overrides in `parse` (see `sources.Source`); only Sources that
match route text to shapes use `match` (`build` lists match overrides for any other
Source in the report). Kind overrides apply to every Source, in `build`, after the
Source's parse. An override whose Source or shape key matches nothing, or whose route id
names no route, is listed in the build report.

To add a kind of override, add a field to `SourceOverrides` and a branch in
`_load_source`.
"""

import tomllib
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from ski_line_scraper.model import Kind, ParseResult


class OverridesError(Exception):
    pass


@dataclass(frozen=True)
class SourceOverrides:
    """One Source's overrides."""

    kinds: dict[str, Kind] = field(default_factory=dict)  # shape key -> forced Kind
    # shape key -> forced route id, or None for no match ("" in the file)
    matches: dict[str, str | None] = field(default_factory=dict)


@dataclass(frozen=True)
class Overrides:
    # Source name -> that Source's overrides
    by_source: dict[str, SourceOverrides] = field(default_factory=dict)

    def for_source(self, name: str) -> SourceOverrides:
        return self.by_source.get(name, SourceOverrides())

    def unknown_sources(self, names: Iterable[str]) -> list[str]:
        """The Sources named in the overrides file but not in `names`."""
        known = set(names)
        return [name for name in self.by_source if name not in known]


def load_overrides(path: Path) -> Overrides:
    try:
        raw = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as e:
        raise OverridesError(f"cannot read overrides {path}: {e}") from e
    by_source = {}
    for source, tables in raw.items():
        if not isinstance(tables, dict):
            raise OverridesError(f"overrides {path}: [{source}] must be a table")
        by_source[source] = _load_source(path, source, tables)
    return Overrides(by_source)


def _load_source(path: Path, source: str, tables: dict[str, Any]) -> SourceOverrides:
    kinds: dict[str, Kind] = {}
    matches: dict[str, str | None] = {}
    for section, entries in tables.items():
        if section not in ("kind", "match") or not isinstance(entries, dict):
            raise OverridesError(
                f"overrides {path}: unknown table [{source}.{section}]"
                f" (expected [{source}.kind] or [{source}.match])"
            )
        if section == "match":
            for key, value in entries.items():
                if not isinstance(value, str):
                    raise OverridesError(
                        f"overrides {path}: [{source}.match] {key} = {value!r} must be a"
                        ' route id ("<page slug>#<number>") or "" for no match'
                    )
                matches[key] = value or None
            continue
        for key, value in entries.items():
            try:
                kinds[key] = Kind(value)
            except ValueError:
                allowed = ", ".join(k.value for k in Kind)
                raise OverridesError(
                    f"overrides {path}: [{source}.kind] {key} = {value!r} is not one of {allowed}"
                ) from None
    return SourceOverrides(kinds=kinds, matches=matches)


def apply_kinds(result: ParseResult, overrides: SourceOverrides) -> ParseResult:
    """`result` with each overridden shape's kind forced, plus a note per stale override."""
    keys = {shape.key for shape in result.shapes}
    shapes = [
        replace(shape, kind=overrides.kinds[shape.key]) if shape.key in overrides.kinds else shape
        for shape in result.shapes
    ]
    stale = [
        f"override [{key}] = {kind.value}: matches no shape"
        for key, kind in overrides.kinds.items()
        if key not in keys
    ]
    return ParseResult(shapes, [*result.notes, *stale])
