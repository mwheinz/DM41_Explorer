"""
Finding a DM41X's USB disk (GitHub issue #106), against fake volumes in a
temporary folder.
"""

from pathlib import Path

import pytest

from engine import dm41x_disk


def volume(parent: Path, name: str, *, quick_reference=False, state=False):
    root = parent / name
    root.mkdir(parents=True)
    if quick_reference:
        (root / "HELP").mkdir()
        (root / "HELP" / "41x.html").write_text("<html></html>")
    if state:
        (root / "STATE").mkdir()
    return root


def test_no_volumes_no_disk():
    assert dm41x_disk.find_disks([]) == []


def test_a_volume_named_dm41x_is_one(tmp_path):
    disk = volume(tmp_path, "DM41X")
    other = volume(tmp_path, "Backup")
    assert dm41x_disk.find_disks([other, disk]) == [disk]


def test_the_name_is_matched_whatever_its_case(tmp_path):
    disk = volume(tmp_path, "dm41x")
    assert dm41x_disk.find_disks([disk]) == [disk]


def test_a_renamed_disk_is_found_by_its_quick_reference(tmp_path):
    """Windows mounts a disk at a drive letter, with no name in the path,
    so the quick reference is all there is to go by there."""
    disk = volume(tmp_path, "CALC", quick_reference=True)
    assert dm41x_disk.find_disks([disk]) == [disk]


def test_a_volume_that_has_gone_is_skipped(tmp_path):
    assert dm41x_disk.find_disks([tmp_path / "gone"]) == []


def test_state_files_start_in_the_state_folder(tmp_path):
    disk = volume(tmp_path, "DM41X", state=True)
    assert dm41x_disk.state_folder(disk) == disk / "STATE"


def test_without_a_state_folder_they_start_at_the_root(tmp_path):
    disk = volume(tmp_path, "DM41X")
    assert dm41x_disk.state_folder(disk) == disk


def test_which_disk_a_file_is_on(tmp_path):
    disk = volume(tmp_path, "DM41X", state=True)
    other = volume(tmp_path, "Backup")
    on_disk = disk / "STATE" / "work.d41"
    assert dm41x_disk.disk_holding(on_disk, [other, disk]) == disk
    assert dm41x_disk.disk_holding(other / "work.d41", [disk]) is None
    # A folder whose name only starts with the disk's isn't on it.
    assert dm41x_disk.disk_holding(tmp_path / "DM41X2" / "a.d41", [disk]) is None


@pytest.mark.parametrize("system", ["Darwin", "Linux"])
def test_mounted_volumes_runs(system):
    """The real lookup, on this computer: it lists folders and never
    raises, whatever is mounted."""
    roots = dm41x_disk.mounted_volumes(system)
    assert all(isinstance(root, Path) for root in roots)


def test_this_computers_volumes_can_be_searched():
    """On Windows this asks for the drive letters through ctypes."""
    assert isinstance(dm41x_disk.find_disks(), list)
