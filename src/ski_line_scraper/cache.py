"""The raw cache that `fetch` writes and `build` reads.

Layout: one file per fetched resource, holding the response body verbatim::

    <cache_dir>/<source name>/<key>

The key is a relative path chosen by the Source (e.g. ``Index.kml`` or
``zones/mine-dumps.html``), so the cache is easy to browse and to seed by hand for
tests. A file exists only once its download has completed (writes are atomic), which
is what makes an interrupted `fetch` safe to resume.

An item that failed permanently (e.g. HTTP 404) is recorded instead of cached, so
`fetch` doesn't retry it on every run and `build` treats it as absent::

    <cache_dir>/<source name>/.failed/<key>     # holds the reason, e.g. "HTTP 404 for <url>"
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
        if rel.is_absolute() or ".." in rel.parts or not rel.parts or rel.parts[0] == _FAILED:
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

    def read_item(self, key: str) -> bytes | None:
        """Like `read`, but None for an item recorded as failed (see `record_failure`)."""
        if not self.has(key) and self.failure(key) is not None:
            return None
        return self.read(key)

    def write(self, key: str, body: bytes) -> None:
        _write(self.path(key), body)
        self._failure_path(key).unlink(missing_ok=True)

    def record_failure(self, key: str, reason: str) -> None:
        """Record that the item under `key` can't be downloaded, dropping any cached copy."""
        _write(self._failure_path(key), reason.encode())
        self.path(key).unlink(missing_ok=True)

    def failure(self, key: str) -> str | None:
        """Why the item under `key` failed, if it is recorded as failed."""
        path = self._failure_path(key)
        return path.read_text() if path.is_file() else None

    def failures(self) -> list[tuple[str, str]]:
        """Every (key, reason) recorded as failed, sorted by key."""
        root = self.root / _FAILED
        return sorted(
            (path.relative_to(root).as_posix(), path.read_text())
            for path in root.rglob("*")
            if path.is_file() and not path.name.endswith(".part")
        )

    def _failure_path(self, key: str) -> Path:
        return self.root / _FAILED / self.path(key).relative_to(self.root)


_FAILED = ".failed"


def _write(path: Path, body: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(body)
    os.replace(tmp, path)
