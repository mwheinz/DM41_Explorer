"""Guard for GitHub issues #91 and #93: gui/common/ is shared by every app,
so it must not depend on any one of them, and the apps don't depend on each
other.

The modules in src/gui/common/ may not import gui/dm41/ (DM41_Explorer's
serial console and its window), gui/px41/ (PX41_Explorer) or engine/ (the
DM41L console protocol). Those in gui/px41/ may not import gui/dm41/ or
engine/ either. An app reaches the shared window only the other way round,
by subclassing MainWindow and filling in its hooks.

It reads the syntax tree, not the running modules, so an import inside a
function counts as well.
"""

import ast
from pathlib import Path

import pytest

GUI_DIR = Path(__file__).resolve().parent.parent / "gui"
COMMON_DIR = GUI_DIR / "common"
PX41_DIR = GUI_DIR / "px41"

# Packages each folder's modules must not import.
FORBIDDEN = ("gui.dm41", "gui.px41", "engine")
PX41_FORBIDDEN = ("gui.dm41", "engine")

# The shared modules when this guard was added; fewer would mean the scan
# stopped finding them, and the guard passing while checking nothing.
MIN_COMMON_MODULES = 33


def imported_modules(source: str) -> list:
    """(line, dotted name) for every module `source` imports. For `from X
    import Y` both X and X.Y are listed, since Y may be a submodule."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [(node.lineno, alias.name) for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.append((node.lineno, node.module))
            found += [(node.lineno, f"{node.module}.{a.name}") for a in node.names]
    return found


def forbidden_imports(source: str, forbidden=FORBIDDEN) -> list:
    """(line, name) for each import of a package in `forbidden`."""
    return [
        (line, name)
        for line, name in imported_modules(source)
        if any(name == p or name.startswith(p + ".") for p in forbidden)
    ]


def _common_modules():
    return sorted(COMMON_DIR.rglob("*.py"))


@pytest.mark.parametrize(
    "path", _common_modules(), ids=lambda p: p.relative_to(GUI_DIR).as_posix()
)
def test_shared_modules_import_no_app(path):
    found = forbidden_imports(path.read_text(encoding="utf-8"))
    assert not found, "\n".join(
        f"src/gui/{path.relative_to(GUI_DIR).as_posix()}:{line}: imports {name}"
        for line, name in found
    )


@pytest.mark.parametrize(
    "path",
    sorted(PX41_DIR.rglob("*.py")),
    ids=lambda p: p.relative_to(GUI_DIR).as_posix(),
)
def test_px41_explorer_imports_nothing_of_dm41_explorer(path):
    found = forbidden_imports(path.read_text(encoding="utf-8"), PX41_FORBIDDEN)
    assert not found, "\n".join(
        f"src/gui/{path.relative_to(GUI_DIR).as_posix()}:{line}: imports {name}"
        for line, name in found
    )


def test_px41_explorer_modules_are_checked():
    assert {p.name for p in PX41_DIR.rglob("*.py")} >= {"__init__.py", "app.py"}


def test_every_shared_module_is_checked():
    names = {p.name for p in _common_modules()}
    assert {"main_window.py", "menus.py", "tab_common.py"} <= names
    assert len(names) >= MIN_COMMON_MODULES


# ---- the checker itself, so the guard can't pass by finding nothing ----


@pytest.mark.parametrize(
    "source",
    [
        "import engine",
        "import engine.serial_manager",
        "from engine.serial_manager import SerialManager",
        "from gui.dm41.connection import Connection",
        "from gui.dm41 import connection",
        "from gui import dm41",
        "import gui.dm41.app as app",
        "from gui.px41.app import PX41ExplorerApp",
        "def f():\n    from engine import commands",
    ],
)
def test_the_checker_finds_a_forbidden_import(source):
    assert forbidden_imports(source)


@pytest.mark.parametrize(
    "source",
    [
        "from gui.common.fonts import font_for",
        "from gui.common import main_window",
        "from memory import Memory",
        "import engineering",
        "from gui.dm41x_notes import x",
        "from . import fonts",
    ],
)
def test_the_checker_allows_a_shared_import(source):
    assert forbidden_imports(source) == []
