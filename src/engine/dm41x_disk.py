"""
Finding a DM41X's USB disk (GitHub issue #106).

The DM41X has no serial console. In USB disk mode it shows up as a
removable FAT disk holding its state files (docs/dm41x.md): on macOS at
/Volumes/DM41X. DM41_Explorer starts Open State... and Save State As... in
the disk's /STATE folder while it is mounted.

A mounted volume is taken for a DM41X's disk if it is named DM41X, or if
it holds the calculator's quick reference, /HELP/41x.html, which the
firmware keeps on the disk whatever the volume is called. Where volumes
are mounted:

- macOS: /Volumes/<name>;
- Linux: /media/<user>/<name> or /run/media/<user>/<name> (udisks), or
  /media/<name>;
- Windows: a drive letter, with no name in the path, so only the quick
  reference identifies it there.

No Tk and no logging. `roots` is the computer's mounted volumes unless a
test passes its own.
"""

import getpass
import os
import platform
from pathlib import Path
from typing import Iterable, List, Optional

VOLUME_NAME = "DM41X"
QUICK_REFERENCE = Path("HELP") / "41x.html"
STATE_FOLDER = "STATE"


def _children(folder: Path) -> List[Path]:
    try:
        return sorted(
            p for p in folder.iterdir() if p.is_dir() and not p.name.startswith(".")
        )
    except OSError:
        return []


def _windows_roots() -> List[Path]:
    """The drive letters of removable and fixed disks: a USB disk can be
    either, depending on the device."""
    import ctypes
    import string

    kernel32 = ctypes.windll.kernel32
    removable, fixed = 2, 3  # GetDriveTypeW's DRIVE_REMOVABLE, DRIVE_FIXED
    mask = kernel32.GetLogicalDrives()
    roots = []
    for index, letter in enumerate(string.ascii_uppercase):
        if mask & (1 << index):
            root = f"{letter}:\\"
            if kernel32.GetDriveTypeW(root) in (removable, fixed):
                roots.append(Path(root))
    return roots


def mounted_volumes(system: Optional[str] = None) -> List[Path]:
    """The roots of the volumes mounted where `system` (platform.system()
    by default) mounts removable disks."""
    system = system or platform.system()
    if system == "Windows":
        return _windows_roots()
    if system == "Darwin":
        return _children(Path("/Volumes"))
    try:
        user = getpass.getuser()
    except Exception:  # no user name in the environment or password file
        user = None
    folders = [Path("/media")]
    if user:
        folders = [Path("/media") / user, Path("/run/media") / user] + folders
    roots = []
    for folder in folders:
        roots.extend(p for p in _children(folder) if p not in folders)
    return roots


def _probe(root: Path) -> bool:
    try:
        return root.name.upper() == VOLUME_NAME or (root / QUICK_REFERENCE).is_file()
    except OSError:
        return False


def is_dm41x_disk(root: Path) -> bool:
    """Whether the volume mounted at `root` is a DM41X's disk."""
    if platform.system() != "Windows":
        return _probe(root)
    # A card reader with no card in it would otherwise make Windows ask
    # the user to insert a disk.
    import ctypes

    kernel32 = ctypes.windll.kernel32
    sem_failcriticalerrors = 0x0001
    previous = kernel32.SetErrorMode(sem_failcriticalerrors)
    try:
        return _probe(root)
    finally:
        kernel32.SetErrorMode(previous)


def find_disks(roots: Optional[Iterable[Path]] = None) -> List[Path]:
    """The roots of the mounted DM41X disks, in the order of `roots`."""
    if roots is None:
        roots = mounted_volumes()
    return [Path(root) for root in roots if is_dm41x_disk(Path(root))]


def state_folder(root: Path) -> Path:
    """Where the DM41X keeps its state files on the disk mounted at `root`:
    /STATE, or the disk's root if the calculator hasn't made it."""
    folder = Path(root) / STATE_FOLDER
    return folder if folder.is_dir() else Path(root)


def disk_holding(path, disks: Iterable[Path]) -> Optional[Path]:
    """Which of `disks` (roots) `path` is on, or None."""
    target = os.path.normcase(os.path.abspath(path))
    for disk in disks:
        root = os.path.normcase(os.path.abspath(disk))
        try:
            if os.path.commonpath([target, root]) == root:
                return Path(disk)
        except ValueError:  # on different Windows drives
            continue
    return None
