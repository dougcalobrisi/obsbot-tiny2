#!/usr/bin/env python3
"""Generate docs/content/reference/cli.md from the parsers of the `obsbot-tiny2` command.

Run `make docs-cli`. The repository holds the output, so the docs build does not import the package.
CI runs this script with `--check` and fails if the page is out of date.
"""

from __future__ import annotations

import argparse
import difflib
import os
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_PATH = REPOSITORY_ROOT / "docs" / "content" / "reference" / "cli.md"

# The `##` and `###` headings are in the table of contents. Deeper commands use `####`.
DEEPEST_HEADING_LEVEL = 4

FRONT_MATTER = """---
title: "Command reference"
description: "Each command and option of obsbot-tiny2."
weight: 10
---
"""

BANNER = """<!-- DO NOT EDIT. scripts/gen_cli_docs.py generates this page from the CLI parsers.
     Run `make docs-cli` after you change the CLI. -->
"""

INTRODUCTION = """This page shows the help text of each `obsbot-tiny2` command.
The command-line parser is the source of the text.
"""


def make_output_independent_of_machine() -> None:
    """Fix the environment values that can change the help text."""
    os.environ["COLUMNS"] = "90"
    os.environ["NO_COLOR"] = "1"
    os.environ["PYTHON_COLORS"] = "0"
    # A default path in a help text must not show the home folder of the person who runs this.
    os.environ["HOME"] = "~"
    os.environ.pop("OBSBOT_TINY2_STATE", None)
    os.environ.pop("XDG_STATE_HOME", None)


def sections(parser: argparse.ArgumentParser, level: int = 2):
    """Yield one Markdown section for `parser` and for each of its subcommands."""
    heading = "#" * min(level, DEEPEST_HEADING_LEVEL)
    yield f"{heading} `{parser.prog}`\n\n```text\n{parser.format_help().rstrip()}\n```\n"
    seen_parsers = set()
    for action in parser._actions:
        if not isinstance(action, argparse._SubParsersAction):
            continue
        for subparser in action.choices.values():
            # An alias refers to the same parser as its command.
            if id(subparser) in seen_parsers:
                continue
            seen_parsers.add(id(subparser))
            yield from sections(subparser, level + 1)


def render_page() -> str:
    make_output_independent_of_machine()
    sys.path.insert(0, str(REPOSITORY_ROOT / "src"))
    from obsbot_tiny2.cli import build_parser

    body = "\n".join([FRONT_MATTER, BANNER, INTRODUCTION, *sections(build_parser())])
    return body.rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    argument_parser = argparse.ArgumentParser(description="Generate the command reference page.")
    argument_parser.add_argument("--check", action="store_true", help="fail if the page is out of date")
    arguments = argument_parser.parse_args(argv)

    page = render_page()
    page_name = OUTPUT_PATH.relative_to(REPOSITORY_ROOT).as_posix()
    if arguments.check:
        current_page = OUTPUT_PATH.read_text(encoding="utf-8") if OUTPUT_PATH.is_file() else ""
        if current_page == page:
            print(f"{page_name} is up to date.")
            return 0
        sys.stdout.writelines(
            difflib.unified_diff(
                current_page.splitlines(keepends=True),
                page.splitlines(keepends=True),
                fromfile=page_name,
                tofile="generated",
            )
        )
        print(f"ERROR: {page_name} is out of date. Run `make docs-cli` and commit the result.", file=sys.stderr)
        return 1
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(page, encoding="utf-8")
    print(f"Wrote {page_name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
