"""Guard for GitHub issues #91 and #93: gui/common/ is shared by every app,
so it must not depend on any one of them, and the apps don't depend on each
other.

The modules in src/gui/common/ may not import gui/dm41/ (DM41_Explorer's
serial console and its window), gui/px41/ (PX41_Explorer), engine/ (the
DM41L console protocol) or px41/ (PX-41CX firmware, #96, used by
PX41_Explorer's Firmware window, #97). Those in gui/px41/ may not import gui/dm41/, or
anything in engine/ but the PX-41CX's own link (engine/px41_link.py, #94).
An app reaches the shared window only the other way round, by subclassing
MainWindow and filling in its hooks.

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
FORBIDDEN = ("gui.dm41", "gui.px41", "engine", "px41")
PX41_FORBIDDEN = ("gui.dm41", "engine")
PX41_ALLOWED = ("engine.px41_link",)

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


def _within(name, packages):
    return any(name == p or name.startswith(p + ".") for p in packages)


def forbidden_imports(source: str, forbidden=FORBIDDEN, allowed=()) -> list:
    """(line, name) for each import of a package in `forbidden` that isn't
    in `allowed`."""
    return [
        (line, name)
        for line, name in imported_modules(source)
        if _within(name, forbidden) and not _within(name, allowed)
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
    found = forbidden_imports(
        path.read_text(encoding="utf-8"), PX41_FORBIDDEN, PX41_ALLOWED
    )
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
        "from px41 import Firmware",
        "import px41.intel_hex",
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
        "import px41_notes",
        "from gui.dm41x_notes import x",
        "from . import fonts",
    ],
)
def test_the_checker_allows_a_shared_import(source):
    assert forbidden_imports(source) == []


@pytest.mark.parametrize(
    "source, found",
    [
        ("from engine.px41_link import PX41Link", False),
        ("import engine.px41_link", False),
        ("from engine.serial_manager import SerialManager", True),
        ("from engine import px41_link", True),  # engine itself: say which module
        ("from gui.dm41.connection import Connection", True),
    ],
)
def test_px41_explorer_may_use_only_its_own_link(source, found):
    assert bool(forbidden_imports(source, PX41_FORBIDDEN, PX41_ALLOWED)) is found
