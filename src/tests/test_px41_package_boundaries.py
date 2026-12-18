"""Guard for GitHub issue #96: px41/ reads and patches firmware images
with no Tk, like memory/, so the Firmware window (#87, step 5) and tests
share it. It may use memory/, but never gui/ or engine/.
"""

from pathlib import Path

import pytest

from tests.test_gui_package_boundaries import imported_modules

PX41_DIR = Path(__file__).resolve().parent.parent / "px41"
FORBIDDEN = ("gui", "engine", "tkinter", "customtkinter", "logging")


def _modules():
    return sorted(PX41_DIR.rglob("*.py"))


def test_the_package_is_found():
    assert len(_modules()) >= 3


@pytest.mark.parametrize("path", _modules(), ids=lambda p: p.name)
def test_px41_imports_no_gui_engine_or_logging(path):
    found = [
        (line, name)
        for line, name in imported_modules(path.read_text(encoding="utf-8"))
        if any(name == p or name.startswith(p + ".") for p in FORBIDDEN)
    ]
    assert not found, "\n".join(f"{path.name}:{line} imports {n}" for line, n in found)
