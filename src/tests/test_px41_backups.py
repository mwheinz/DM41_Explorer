"""
Keeping only the newest flash backups (px41/backups.py, GitHub issue
#107), against fake backup folders.
"""

import shutil
from pathlib import Path

import pytest

from px41 import backups


def backup(root: Path, stamp: str, *, image=True, report=True, kept=False):
    """A backup folder as a flash leaves it."""
    folder = root / stamp
    folder.mkdir(parents=True)
    if image:
        (folder / backups.RECOVERY_IMAGE).write_text(":00000001FF\n")
    if report:
        (folder / backups.REPORT).write_text("report\n")
    if kept:
        backups.mark_kept(folder, "the write didn't read back")
    return folder


def stamps(n, day=1):
    return [f"2026-12-{day:02d}_{hour:02d}0000" for hour in range(n)]


def names(folders):
    return [folder.name for folder in folders]


def test_only_folders_a_flash_made_are_backups(tmp_path):
    made = backup(tmp_path, "2026-12-18_101500")
    backup(tmp_path, "2026-12-18_101501", image=False)  # a report alone
    backup(tmp_path, "notes", report=False)
    backup(tmp_path, "2026-12-18_1015", report=False)  # not a flash's name
    empty = tmp_path / "2026-12-18_101502"
    empty.mkdir()  # nothing in it
    (tmp_path / "2026-12-18_101503").write_text("a file, not a folder")
    assert names(backups.backups(tmp_path)) == [made.name, "2026-12-18_101501"]


def test_backups_are_ordered_by_name_not_time(tmp_path):
    newer = backup(tmp_path, "2026-12-18_120000")
    older = backup(tmp_path, "2026-12-17_120000")
    (older / backups.REPORT).write_text("touched after the newer one")
    assert backups.backups(tmp_path) == [older, newer]


def test_a_missing_folder_has_no_backups(tmp_path):
    assert backups.backups(tmp_path / "gone") == []


@pytest.mark.parametrize("count, keep, deleted", [(12, 10, 2), (10, 10, 0), (3, 10, 0)])
def test_only_the_newest_are_kept(tmp_path, count, keep, deleted):
    for stamp in stamps(count):
        backup(tmp_path, stamp)
    removed, failed = backups.prune(tmp_path, keep)
    assert names(removed) == stamps(count)[:deleted]
    assert failed == []
    assert names(backups.backups(tmp_path)) == stamps(count)[deleted:]


def test_keep_all(tmp_path):
    for stamp in stamps(15):
        backup(tmp_path, stamp)
    assert backups.prune(tmp_path, 0) == ([], [])
    assert len(backups.backups(tmp_path)) == 15


def test_other_files_and_folders_are_left_alone(tmp_path):
    for stamp in stamps(5):
        backup(tmp_path, stamp)
    (tmp_path / "my notes.txt").write_text("mine")
    backup(tmp_path, "old firmware", report=False)
    backups.prune(tmp_path, 1)
    assert (tmp_path / "my notes.txt").exists()
    assert (tmp_path / "old firmware" / backups.RECOVERY_IMAGE).exists()


def test_a_marked_backup_is_kept_and_doesnt_count(tmp_path):
    folders = [backup(tmp_path, stamp) for stamp in stamps(5)]
    backups.mark_kept(folders[0], "failed")
    removed, _ = backups.prune(tmp_path, 2)
    assert names(removed) == names(folders[1:3])
    assert folders[0].exists() and backups.is_kept(folders[0])


def test_unmarking_lets_a_backup_go(tmp_path):
    folders = [backup(tmp_path, stamp) for stamp in stamps(3)]
    backups.mark_kept(folders[0], "writing")
    backups.unmark_kept(folders[0])
    backups.unmark_kept(folders[0])  # twice is fine
    assert names(backups.prune(tmp_path, 2)[0]) == [folders[0].name]


def test_the_flash_in_progress_is_never_deleted(tmp_path):
    """Even with an older name: a clock set back, say."""
    current = backup(tmp_path, "2026-01-01_000000")
    for stamp in stamps(3):
        backup(tmp_path, stamp)
    removed, _ = backups.prune(tmp_path, 1, current=current)
    assert current.exists()
    assert current not in removed


def test_the_newest_is_never_deleted(tmp_path):
    for stamp in stamps(4):
        backup(tmp_path, stamp)
    backups.prune(tmp_path, 1)
    assert names(backups.backups(tmp_path)) == [stamps(4)[-1]]


def test_a_report_alone_doesnt_count_but_goes_once_old(tmp_path):
    """A flash cancelled before the read leaves only a report. Several
    of them mustn't push out real backups."""
    old_report = backup(tmp_path, "2026-12-01_000000", image=False)
    images = [backup(tmp_path, stamp) for stamp in stamps(3, day=2)]
    new_reports = [backup(tmp_path, stamp, image=False) for stamp in stamps(4, day=3)]
    removed, _ = backups.prune(tmp_path, 2)
    assert removed == [old_report, images[0]]
    assert all(folder.exists() for folder in images[1:] + new_reports)


def test_a_folder_that_cant_be_deleted_is_reported(tmp_path, monkeypatch):
    for stamp in stamps(3):
        backup(tmp_path, stamp)

    def rmtree(folder, *args, **kwargs):
        if Path(folder).name == stamps(3)[0]:
            raise PermissionError("in use")
        real_rmtree(folder, *args, **kwargs)

    real_rmtree = shutil.rmtree
    monkeypatch.setattr(backups.shutil, "rmtree", rmtree)
    removed, failed = backups.prune(tmp_path, 1)
    assert names(removed) == [stamps(3)[1]]
    assert [(folder.name, error) for folder, error in failed] == [
        (stamps(3)[0], "in use")
    ]


def test_a_writable_folder_is_made(tmp_path):
    root = tmp_path / "new" / "backups"
    backups.check_writable(root)
    assert root.is_dir()
    assert list(root.iterdir()) == []  # the check leaves nothing behind


def test_a_file_in_the_way_isnt_writable(tmp_path):
    (tmp_path / "backups").write_text("not a folder")
    with pytest.raises(OSError):
        backups.check_writable(tmp_path / "backups")
