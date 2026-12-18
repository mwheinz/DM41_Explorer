"""Opt-in tests against a real DM41L on a serial port, and against real
PX-41CX firmware images.

They never run unless asked for, so a plain `pytest` (and CI) skips them:

    pytest -m dm41l --dm41l-port=/dev/cu.usbserial-0001
    pytest -m dm41l --dm41l-port=/dev/cu.usbserial-0001 --dm41l-allow-writes

`--dm41l-port` runs the tests marked `dm41l`, which only read from the
calculator. Those also marked `dm41l_writes` change it -- its clock, its
console timeout, or its memory (with the state it already holds) -- and
need `--dm41l-allow-writes` as well. See test_dm41l_hardware.py.

PX-41CX firmware images are Paxer Labs' and HP's copyrighted work, so they
aren't in the repository (#96). With a folder of them:

    pytest -m px41_firmware --px41-firmware-dir=DIR \
        --px41-utility=path/to/px41cx_utility.py

`--px41-firmware-dir` runs the tests marked `px41_firmware` on every .hex
file under DIR. `--px41-utility` adds the comparisons with px41cx-utility,
run by `--px41-utility-python` (it needs intelhex and pypng); by default,
the Python of a `.venv` beside the script, else this one. Set
PX41_UTILITY (and PX41_UTILITY_PYTHON) in the environment to skip typing
them. The firmware folder has no such variable, so a plain `pytest` never
runs these. See tests/data/README.md and test_px41_firmware_images.py.
"""

import os

import pytest


def pytest_addoption(parser):
    group = parser.getgroup("dm41l", "tests against a real DM41L")
    group.addoption(
        "--dm41l-port",
        metavar="PORT",
        default=None,
        help="serial port of a connected DM41L; runs the tests marked dm41l",
    )
    group.addoption(
        "--dm41l-allow-writes",
        action="store_true",
        default=False,
        help="also run the dm41l tests that change the calculator "
        "(clock, console timeout, memory round trip)",
    )
    group = parser.getgroup("px41_firmware", "tests on real PX-41CX firmware images")
    group.addoption(
        "--px41-firmware-dir",
        metavar="DIR",
        default=None,
        help="folder of PX-41CX firmware .hex files; runs the tests marked "
        "px41_firmware",
    )
    group.addoption(
        "--px41-utility",
        metavar="SCRIPT",
        default=os.environ.get("PX41_UTILITY"),
        help="px41cx_utility.py, to compare listings and edits with it "
        "(default: $PX41_UTILITY)",
    )
    group.addoption(
        "--px41-utility-python",
        metavar="PYTHON",
        default=os.environ.get("PX41_UTILITY_PYTHON"),
        help="the Python that runs --px41-utility (default: "
        "$PX41_UTILITY_PYTHON, else a .venv beside the script, else this one)",
    )


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "dm41l: needs a real DM41L on --dm41l-port (read-only)"
    )
    config.addinivalue_line(
        "markers",
        "dm41l_writes: changes the DM41L on --dm41l-port; "
        "needs --dm41l-allow-writes too",
    )
    config.addinivalue_line(
        "markers",
        "px41_firmware: needs real PX-41CX firmware in --px41-firmware-dir",
    )


def pytest_collection_modifyitems(config, items):
    port = config.getoption("--dm41l-port")
    writes = config.getoption("--dm41l-allow-writes")
    no_port = pytest.mark.skip(reason="needs a DM41L: pass --dm41l-port=PORT")
    no_writes = pytest.mark.skip(reason="changes the DM41L: pass --dm41l-allow-writes")
    firmware_dir = config.getoption("--px41-firmware-dir")
    no_firmware = pytest.mark.skip(
        reason="needs PX-41CX firmware: pass --px41-firmware-dir=DIR"
    )
    for item in items:
        # Markers only, never item.keywords: those also hold test names and
        # parameter ids, so a test parametrized with the string "dm41l"
        # (a wrongly cased mode name) was skipped as if it needed hardware.
        if item.get_closest_marker("dm41l") and not port:
            item.add_marker(no_port)
        elif item.get_closest_marker("dm41l_writes") and not writes:
            item.add_marker(no_writes)
        if item.get_closest_marker("px41_firmware") and not firmware_dir:
            item.add_marker(no_firmware)
