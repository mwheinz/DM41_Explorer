"""
The READMEs (GitHub issue #104): each app's README in the repository, and
the one tools/assemble_readme.py builds from it with README_common.md put
in, has no link to a missing file or section.
"""

import importlib.util
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
APP_READMES = ("README_DM41.md", "README_PX41.md")
LINK = re.compile(r"\]\((?P<target>[^)\s]+)\)")


def _load_assembler():
    spec = importlib.util.spec_from_file_location(
        "assemble_readme", REPO / "tools" / "assemble_readme.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


assembler = _load_assembler()


def _anchor(heading: str) -> str:
    """GitHub's anchor for a Markdown heading's text."""
    text = re.sub(r"[^\w\- ]", "", heading.strip().lower())
    return text.replace(" ", "-")


def _anchors(text: str) -> set:
    return {
        _anchor(line.lstrip("#"))
        for line in text.splitlines()
        if re.match(r"#{1,6} ", line)
    }


def _broken_links(text: str, base: Path) -> list:
    """The relative links in `text` (a file in `base`) whose file or
    section doesn't exist."""
    broken = []
    for match in LINK.finditer(text):
        target = match.group("target")
        if re.match(r"[a-z]+:", target):
            continue
        file, _, anchor = target.partition("#")
        if file:
            path = base / file
            if not path.exists():
                broken.append(target)
                continue
            if not anchor or path.suffix != ".md":
                continue
            anchors = _anchors(path.read_text(encoding="utf-8"))
        else:
            anchors = _anchors(text)
        if anchor and anchor not in anchors:
            broken.append(target)
    return broken


@pytest.mark.parametrize("name", ("README.md", "README_common.md", *APP_READMES))
def test_repository_readme_links_resolve(name):
    text = (REPO / name).read_text(encoding="utf-8")
    assert _broken_links(text, REPO) == []


@pytest.mark.parametrize("name", APP_READMES)
def test_assembled_readme_stands_on_its_own(name):
    text = assembler.assemble(REPO / name)
    assert "<!-- include" not in text
    assert "README_common.md" not in text
    # The shared sections are in it, and every link still resolves.
    assert "## The Tabs" in text
    assert "## Keyboard Shortcuts" in text
    assert _broken_links(text, REPO) == []


def test_links_to_other_readmes_become_github_urls(tmp_path):
    (tmp_path / "README_common.md").write_text(
        "# Title\n\nAbout this file.\n\n## Shared\n\nText.\n", encoding="utf-8"
    )
    app = tmp_path / "README_APP.md"
    app.write_text(
        "# App\n\nSee [shared](README_common.md#shared) and "
        "[the other app](README_OTHER.md#setup).\n\n"
        "<!-- include README_common.md -->\nPointer.\n<!-- end include -->\n",
        encoding="utf-8",
    )
    text = assembler.assemble(app)
    assert "[shared](#shared)" in text
    assert f"[the other app]({assembler.REPO_URL}README_OTHER.md#setup)" in text
    assert "# Title" not in text
    assert "About this file." not in text
    assert "## Shared\n\nText." in text
    assert "Pointer." not in text


def test_a_missing_include_is_an_error(tmp_path):
    app = tmp_path / "README_APP.md"
    app.write_text(
        "# App\n\n<!-- include README_common.md -->\nx\n<!-- end include -->\n",
        encoding="utf-8",
    )
    with pytest.raises(assembler.AssemblyError, match="missing"):
        assembler.assemble(app)


def test_a_readme_without_an_include_is_an_error(tmp_path):
    app = tmp_path / "README_APP.md"
    app.write_text("# App\n", encoding="utf-8")
    with pytest.raises(assembler.AssemblyError, match="no <!-- include"):
        assembler.assemble(app)
