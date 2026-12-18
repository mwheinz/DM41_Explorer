"""Opt-in tests of px41/ on real PX-41CX firmware images (GitHub issue #96).

The images are Paxer Labs' and HP's copyrighted work, so they aren't in the
repository, and a plain `pytest` skips these. With a folder of images, and
px41cx-utility to compare with (decision 2 in #87):

    pytest -m px41_firmware --px41-firmware-dir=DIR \\
        --px41-utility=path/to/px41cx_utility.py --px41-utility-python=PY

or with PX41_UTILITY set (see conftest.py and tests/data/README.md).

Every .hex file under DIR is read. A read-back damaged by a lost byte (#87,
7.6) is skipped when problems() finds it, since there is nothing to compare.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from px41 import Firmware, rom_file_bytes

pytestmark = pytest.mark.px41_firmware


def pytest_generate_tests(metafunc):
    if "image_path" in metafunc.fixturenames:
        folder = metafunc.config.getoption("--px41-firmware-dir")
        paths = sorted(Path(folder).rglob("*.hex")) if folder else []
        metafunc.parametrize(
            "image_path",
            paths or [None],
            ids=[p.name for p in paths] or ["no-images"],
        )


@pytest.fixture
def firmware(image_path):
    if image_path is None:
        pytest.skip("no .hex files in --px41-firmware-dir")
    firmware = Firmware.from_file(image_path)
    if firmware.problems():
        pytest.skip(f"damaged image: {firmware.problems()[0]}")
    return firmware


@pytest.fixture
def utility(request):
    script = request.config.getoption("--px41-utility")
    if not script:
        pytest.skip("needs px41cx-utility: pass --px41-utility=SCRIPT")
    script = os.path.expanduser(script)
    python = request.config.getoption("--px41-utility-python")
    if not python:
        venv = Path(script).parent / ".venv"
        beside = [venv / "bin" / "python", venv / "Scripts" / "python.exe"]
        python = next((str(p) for p in beside if p.exists()), sys.executable)
    # Absolute, as the edits run in tmp_path; abspath, not resolve(), which
    # would follow a venv's python link out of the venv.
    python = os.path.abspath(os.path.expanduser(python))

    def run(*args, cwd=None):
        done = subprocess.run(
            [python, str(Path(script).resolve()), *map(str, args)],
            capture_output=True,
            text=True,
            cwd=cwd,
        )
        assert done.returncode == 0, done.stdout + done.stderr
        return done.stdout

    return run


def test_an_image_saved_unchanged_reads_back_the_same(firmware, tmp_path):
    path = tmp_path / "copy.hex"
    firmware.save(path)
    assert firmware.differences(Firmware.from_file(path)) == []


def test_the_listing_matches_px41cx_utility(firmware, image_path, utility):
    out = utility(image_path)
    theirs = re.findall(
        r"ROM\[(\d+)\]: Page: (\w) Bank: (\d) Bank Group: (\d+) Mod Group: (\d+) (.*)",
        out,
    )
    mine = [
        (
            f"{s.index:02d}",
            f"{s.page:x}",
            str(s.bank),
            str(s.bank_group),
            f"{s.module_group:02d}",
            s.name,
        )
        for s in firmware.slots
        if not s.empty
    ]
    assert mine == theirs
    assert f"Date Format:  {firmware.language}" in out
    font = {"normal": "Default", "14-segment": "14Segment", None: "Unknown"}
    assert f"Font:  {font[firmware.font]}" in out


def _utility_edit(utility, image_path, tmp_path, *args):
    """Runs px41cx-utility in tmp_path, where the tests put their .ROM files:
    it names a slot after the first six characters of the path it's given,
    so ROM files are passed by bare name."""
    out = tmp_path / "theirs.hex"
    utility(*args, Path(image_path).resolve(), out, cwd=tmp_path)
    return Firmware.from_file(out)


def test_a_slot_swap_matches_px41cx_utility(firmware, image_path, utility, tmp_path):
    """Zenrom's image put in slot 10 (Stat1B's), on page B in module group
    3, merged with the other slots (-m)."""
    words = firmware.rom_words(12)
    rom = tmp_path / "Zencpy.rom"
    rom.write_bytes(rom_file_bytes(words))
    theirs = _utility_edit(
        utility, image_path, tmp_path, "-m", "-10", rom.name, "B", 1, 0, 3
    )
    mine = firmware.copy()
    mine.set_slot(10, words, page=0xB, module_group=3, name="Zencpy")
    assert mine.differences(theirs) == []


def test_emptying_the_other_slots_matches_px41cx_utility(
    firmware, image_path, utility, tmp_path
):
    """Without -m, px41cx-utility empties every user slot it isn't given."""
    words = firmware.rom_words(9)
    rom = tmp_path / "Math1D.rom"
    rom.write_bytes(rom_file_bytes(words))
    theirs = _utility_edit(utility, image_path, tmp_path, "-09", rom.name, "A", 1, 0, 2)
    mine = firmware.copy()
    mine.set_slot(9, words, page=0xA, module_group=2, name="Math1D")
    for index in range(6, 18):
        if index != 9:
            mine.clear_slot(index)
    assert mine.differences(theirs) == []


def test_info_lines_match_px41cx_utility(firmware, image_path, utility, tmp_path):
    """px41cx-utility puts the Info lines in the right place only for
    0.905 (#87, 7.5)."""
    if firmware.version != "0.905":
        pytest.skip("px41cx-utility writes Info lines right only for 0.905")
    theirs = _utility_edit(
        utility, image_path, tmp_path, "-u1", "Line one", "-u3", "Line three"
    )
    mine = firmware.copy()
    mine.set_info_line(1, "Line one")
    mine.set_info_line(3, "Line three")
    assert mine.differences(theirs) == []


def test_the_date_language_matches_px41cx_utility(
    firmware, image_path, utility, tmp_path
):
    if not firmware.can_set_language:
        pytest.skip("no months-and-days table (before 0.903)")
    theirs = _utility_edit(utility, image_path, tmp_path, "-ger")
    mine = firmware.copy()
    mine.set_language("German")
    assert mine.differences(theirs) == []


def test_the_power_off_image_reads_and_writes_back_unchanged(firmware):
    """#102: every release with a known format shows its image, and from
    0.904 on, writing it back changes no byte."""
    if firmware.splash_format is None:
        pytest.skip(f"power-off image format of {firmware.version} isn't known")
    pixels = firmware.splash
    assert pixels is not None
    if firmware.can_set_splash:
        again = firmware.copy()
        again.set_splash(pixels)
        assert firmware.differences(again) == []
