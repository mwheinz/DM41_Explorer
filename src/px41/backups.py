"""
PX41_Explorer's flash backups (GitHub issues #98 and #107): the folders a
flash leaves in the backup folder, and keeping only the newest of them.

Every flash makes a folder named for when it started, `YYYY-MM-DD_HHMMSS`,
holding the recovery image (`installed.hex`) and a report (`report.txt`).
Only folders like that are ever deleted: anything else the user keeps in
the backup folder is left alone.

Pruning keeps the newest `keep` folders that hold a recovery image. A
folder without one (a flash cancelled before the read finished) doesn't
count towards them, and goes once it's older than the oldest backup kept.
A folder marked with a KEEP file, from a flash whose write failed or
didn't read back, is never deleted, nor is the folder of the flash in
progress. They are ordered by their names, not their modification times,
so a copied or touched folder keeps its place.

No Tk and no logging, like the rest of px41/.
"""

import re
import shutil
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

FOLDER_NAME = re.compile(r"\d{4}-\d{2}-\d{2}_\d{6}")
RECOVERY_IMAGE = "installed.hex"
REPORT = "report.txt"
KEEP_MARK = "KEEP"


def is_backup(folder: Path) -> bool:
    """Whether `folder` is one a flash made: named for its time, holding a
    recovery image or a report."""
    return (
        folder.is_dir()
        and FOLDER_NAME.fullmatch(folder.name) is not None
        and ((folder / RECOVERY_IMAGE).is_file() or (folder / REPORT).is_file())
    )


def backups(root: Path) -> List[Path]:
    """The backup folders in `root`, oldest first."""
    try:
        children = list(Path(root).iterdir())
    except OSError:
        return []
    return sorted((c for c in children if is_backup(c)), key=lambda c: c.name)


def is_kept(folder: Path) -> bool:
    """Whether `folder` is marked to survive pruning."""
    return (Path(folder) / KEEP_MARK).exists()


def mark_kept(folder: Path, reason: str) -> None:
    """Marks `folder` to survive pruning, saying why. Raises OSError."""
    (Path(folder) / KEEP_MARK).write_text(reason + "\n", encoding="utf-8")


def unmark_kept(folder: Path) -> None:
    """Lets `folder` be pruned again. Raises OSError."""
    (Path(folder) / KEEP_MARK).unlink(missing_ok=True)


def to_prune(
    folders: Iterable[Path], keep: int, current: Optional[Path] = None
) -> List[Path]:
    """Which of `folders` (backup folders, oldest first) pruning deletes
    to keep the newest `keep` recovery images. `keep` of 0 or less keeps
    them all."""
    if keep <= 0:
        return []
    unmarked = [f for f in folders if not is_kept(f)]
    images = [f for f in unmarked if (f / RECOVERY_IMAGE).is_file()]
    if len(images) <= keep:
        return []
    oldest_kept = images[-keep].name
    return [
        f
        for f in unmarked
        if f.name < oldest_kept and (current is None or f.name != Path(current).name)
    ]


def prune(
    root: Path, keep: int, current: Optional[Path] = None
) -> Tuple[List[Path], List[Tuple[Path, str]]]:
    """Deletes the backup folders in `root` that to_prune() picks. Returns
    the folders deleted and, for each that couldn't be, why. Never
    raises for a folder it can't delete."""
    removed, failed = [], []
    for folder in to_prune(backups(root), keep, current):
        try:
            shutil.rmtree(folder)
        except OSError as e:
            failed.append((folder, str(e)))
        else:
            removed.append(folder)
    return removed, failed


def check_writable(root: Path) -> None:
    """Makes `root` if need be and checks a file can be written in it.
    Raises OSError if not."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    probe = root / ".px41_explorer_write_check"
    probe.write_text("", encoding="utf-8")
    probe.unlink()
