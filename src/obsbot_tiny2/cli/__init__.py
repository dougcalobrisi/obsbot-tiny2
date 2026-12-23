"""The `obsbot-tiny2` command.

Each module in `COMMAND_MODULES` adds its commands with a function `register(subparsers)`. Each
command sets `handler` on its parser: a function that takes the parsed arguments and returns the
exit code.
"""

from __future__ import annotations

import argparse
import importlib
import sys
from collections.abc import Sequence

from obsbot_tiny2 import __version__
from obsbot_tiny2.errors import ObsbotError

COMMAND_MODULES = (
    "obsbot_tiny2.cli.control",
    "obsbot_tiny2.cli.vision",
    "obsbot_tiny2.cli.serve",
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="obsbot-tiny2",
        description="Control an OBSBOT Tiny 2 or Tiny 2 Lite camera.",
    )
    parser.add_argument("--version", action="version", version=f"obsbot-tiny2 {__version__}")
    parser.add_argument("--device", default=None,
                        help="the camera to use, from `obsbot-tiny2 list`; not necessary with one camera")
    subparsers = parser.add_subparsers(dest="command_name", metavar="COMMAND")
    for module_name in COMMAND_MODULES:
        importlib.import_module(module_name).register(subparsers)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    arguments = parser.parse_args(argv)
    handler = getattr(arguments, "handler", None)
    if handler is None:
        parser.print_help()
        return 2
    try:
        return int(handler(arguments) or 0)
    except (ObsbotError, ValueError) as error:
        print(f"obsbot-tiny2: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
