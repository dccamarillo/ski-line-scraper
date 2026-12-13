"""Command line: `ski-lines fetch` downloads into the cache, `ski-lines build` works offline."""

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from ski_line_scraper.build import run_build
from ski_line_scraper.cache import MissingCacheError
from ski_line_scraper.config import ConfigError, load_config
from ski_line_scraper.fetch import UnknownSourceError, run_fetch
from ski_line_scraper.http import Clock, FetchError, HttpxTransport, SystemClock, Transport


def main(
    argv: Sequence[str] | None = None,
    transport: Transport | None = None,
    clock: Clock | None = None,
) -> int:
    """Run the CLI. `transport` and `clock` default to the real network and time."""
    parser = argparse.ArgumentParser(prog="ski-lines", description=__doc__)
    parser.add_argument(
        "--config", type=Path, default=Path("config.toml"), help="default: ./config.toml"
    )
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch", help="download every Source into the raw cache")
    fetch.add_argument(
        "--refresh",
        nargs="?",
        const=True,
        default=False,
        metavar="SOURCE",
        help="re-download cached items too, for every Source or only SOURCE",
    )
    commands.add_parser("build", help="write per-Region x Source CalTopo GeoJSON from the cache")
    # Accept --config after the subcommand too.
    for sub in commands.choices.values():
        sub.add_argument("--config", type=Path, default=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
        if args.command == "fetch":
            logging.basicConfig(level=logging.INFO, format="%(message)s")
            run_fetch(
                config,
                transport or HttpxTransport(),
                clock or SystemClock(),
                refresh=args.refresh,
            )
        else:
            print(run_build(config), end="")
    except (ConfigError, MissingCacheError, FetchError, UnknownSourceError) as e:
        print(f"ski-lines {args.command}: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
