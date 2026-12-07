"""The raw cache that `fetch` writes and `build` reads.

Layout: one file per fetched resource, holding the response body verbatim::

    <cache_dir>/<source name>/<key>

The key is a relative path chosen by the Source (e.g. ``Index.kml`` or
``zones/mine-dumps.html``), so the cache is easy to browse and to seed by hand for
tests. A file exists only once its download has completed (writes are atomic), which
is what makes an interrupted `fetch` safe to resume.
"""

import os
from pathlib import Path, PurePosixPath


class MissingCacheError(Exception):
    """`build` needs something `fetch` has not downloaded yet."""

    def __init__(self, source: str, key: str, path: Path) -> None:
        super().__init__(
            f"{source}: cached data '{key}' is missing (expected at {path}). "
            "Run `ski-lines fetch` first."
        )


class SourceCache:
    """The part of the cache belonging to one Source."""

    def __init__(self, cache_dir: Path, source: str) -> None:
        self.source = source
        self.root = cache_dir / source

    def path(self, key: str) -> Path:
        rel = PurePosixPath(key)
        if rel.is_absolute() or ".." in rel.parts or not rel.parts:
            raise ValueError(f"invalid cache key {key!r}")
        return self.root.joinpath(*rel.parts)

    def has(self, key: str) -> bool:
        return self.path(key).is_file()

    def read(self, key: str) -> bytes:
        path = self.path(key)
        try:
            return path.read_bytes()
        except FileNotFoundError:
            raise MissingCacheError(self.source, key, path) from None

    def write(self, key: str, body: bytes) -> None:
        path = self.path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".part")
        tmp.write_bytes(body)
        os.replace(tmp, path)
