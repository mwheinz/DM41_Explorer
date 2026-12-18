#!/usr/bin/env python3
"""
Builds the single README that ships with an app (GitHub issue #104).

In the repository, an app's README (README_DM41.md, README_PX41.md) marks
where the shared documentation goes, with a pointer to it so the file reads
well on GitHub:

    <!-- include README_common.md -->
    ...a link to README_common.md...
    <!-- end include -->

This replaces each such block with the named file from its first `## `
heading on (leaving out its title and introduction), and
rewrites the links so the result stands on its own beside the app:

- `README_common.md#anchor` becomes `#anchor`, as the section is now in the
  same file;
- a link to another of the repository's READMEs becomes its GitHub URL, as
  the build doesn't ship that file.

Run from anywhere:

    python3 tools/assemble_readme.py README_DM41.md dist/README.md
"""

import argparse
import re
import sys
from pathlib import Path

REPO_URL = "https://github.com/mwheinz/DM41_Explorer/blob/main/"
INCLUDE = re.compile(
    r"<!-- include (?P<name>[\w.-]+) -->\n.*?<!-- end include -->\n", re.DOTALL
)
# A Markdown link target that is one of the repository's README files.
README_LINK = re.compile(r"\]\((?P<file>README[\w-]*\.md)(?P<anchor>#[\w-]+)?\)")


class AssemblyError(Exception):
    """An app README that can't be assembled."""


def _included(path: Path) -> str:
    """The text of `path` to put in place of an include block: from its
    first `## ` heading on. What comes before (its title, and a note on
    how it is used) is only for reading it on its own."""
    text = path.read_text(encoding="utf-8")
    match = re.search(r"^## ", text, re.MULTILINE)
    if match is None:
        raise AssemblyError(f"{path.name} has no ## section to include")
    return text[match.start() :]


def assemble(readme: Path) -> str:
    """The text of `readme` with its include blocks filled in and its links
    rewritten for the build. Raises AssemblyError if an included file is
    missing, or if `readme` has no include block at all."""
    text = readme.read_text(encoding="utf-8")
    included = set()

    def fill(match):
        name = match.group("name")
        path = readme.parent / name
        if not path.is_file():
            raise AssemblyError(f"{readme.name} includes {name}, which is missing")
        included.add(name)
        return _included(path)

    text = INCLUDE.sub(fill, text)
    if not included:
        raise AssemblyError(f"{readme.name} has no <!-- include ... --> block")

    def relink(match):
        file, anchor = match.group("file"), match.group("anchor") or ""
        if file in included:
            return f"]({anchor or '#'})"
        return f"]({REPO_URL}{file}{anchor})"

    return README_LINK.sub(relink, text)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("readme", type=Path, help="the app's README in the repo")
    parser.add_argument("output", type=Path, help="where to write the result")
    args = parser.parse_args(argv)
    try:
        text = assemble(args.readme)
    except (OSError, AssemblyError) as e:
        print(f"assemble_readme: {e}", file=sys.stderr)
        return 1
    args.output.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
