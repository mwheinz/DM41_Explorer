"""
PX41_Explorer's Backups tab in Preferences (GitHub issue #107): where each
flash keeps the firmware it replaced, and how many of those to keep.

Changing the folder doesn't move the backups already made, and only the
folder currently set is pruned (px41/backups.py).
"""

import logging
import os
import platform
import subprocess
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from config import DEFAULT_BACKUP_FOLDER
from gui.common.contrast import SECONDARY_TEXT
from gui.common.fonts import font_for

logger = logging.getLogger(__name__)

KEEP_ALL = "All"
# The choices for how many to keep. 10 is the default (config.py), so it
# has to be one of them.
KEEP_CHOICES = ["1", "2", "3", "5", "10", "20", "50", "100", KEEP_ALL]


def keep_label(count: int) -> str:
    return KEEP_ALL if count <= 0 else str(count)


def keep_count(label: str) -> int:
    return 0 if label == KEEP_ALL else int(label)


def open_in_file_manager(folder: Path, system: str = None):
    """Shows `folder` in Finder, Explorer or the desktop's file manager."""
    system = system or platform.system()
    if system == "Windows":
        os.startfile(folder)  # only exists on Windows
    elif system == "Darwin":
        subprocess.Popen(["open", str(folder)])
    else:
        subprocess.Popen(["xdg-open", str(folder)])


class BackupPreferencesPage:
    """The Backups tab, for `config` (a PX41Config). `open_folder` shows a
    folder; tests replace it."""

    title = "Backups"

    def __init__(self, config, open_folder=open_in_file_manager):
        self._config = config
        self._open_folder = open_folder

    def build(self, tab):
        ctk.CTkLabel(tab, text="Backup folder:").pack(anchor="w", padx=8, pady=(12, 4))
        row = ctk.CTkFrame(tab, fg_color="transparent")
        row.pack(anchor="w", padx=8, fill="x")
        self._folder_var = ctk.StringVar(value=str(self._config.backup_folder))
        ctk.CTkEntry(row, textvariable=self._folder_var).pack(
            side="left", fill="x", expand=True, padx=(0, 8)
        )
        ctk.CTkButton(row, text="Browse...", width=90, command=self._browse).pack(
            side="left"
        )
        ctk.CTkLabel(
            tab,
            text="Each flash keeps the firmware it replaced here, to put back if "
            "the flash goes wrong. Changing the folder doesn't move the backups "
            "already made.",
            justify="left",
            wraplength=380,
            text_color=SECONDARY_TEXT,
            font=font_for("small"),
        ).pack(anchor="w", padx=8, pady=(4, 8))
        ctk.CTkButton(tab, text="Open Backup Folder", command=self._open).pack(
            anchor="w", padx=8
        )

        ctk.CTkLabel(tab, text="Keep the last:").pack(anchor="w", padx=8, pady=(16, 4))
        current = keep_label(self._config.backups_to_keep)
        choices = list(KEEP_CHOICES)
        if current not in choices:
            # e.g. a value typed into the preferences file: kept on offer,
            # so opening and saving the dialog doesn't lose it.
            choices.insert(-1, current)
        self._keep_var = ctk.StringVar(value=current)
        ctk.CTkOptionMenu(tab, values=choices, variable=self._keep_var).pack(
            anchor="w", padx=8, fill="x"
        )
        ctk.CTkLabel(
            tab,
            text="backups. Older ones are deleted after each flash; a backup "
            "from a flash that went wrong is always kept.",
            justify="left",
            wraplength=380,
            text_color=SECONDARY_TEXT,
            font=font_for("small"),
        ).pack(anchor="w", padx=8, pady=(4, 0))

    def _folder(self) -> Path:
        text = self._folder_var.get().strip()
        return Path(text).expanduser() if text else DEFAULT_BACKUP_FOLDER

    def _browse(self):
        folder = self._folder()
        chosen = filedialog.askdirectory(
            title="Backup Folder",
            initialdir=str(folder if folder.is_dir() else Path.home()),
            mustexist=False,
        )
        if chosen:
            self._folder_var.set(chosen)

    def _open(self):
        folder = self._folder()
        if not folder.is_dir():
            messagebox.showinfo(
                "No Backups Yet",
                f"{folder} doesn't exist yet. The first flash makes it.",
            )
            return
        try:
            self._open_folder(folder)
        except OSError as e:
            logger.error("Could not open %s: %s", folder, e)
            messagebox.showerror("Could Not Open Folder", f"{folder}: {e}")

    def save(self):
        folder = self._folder()
        self._config.backup_folder = "" if folder == DEFAULT_BACKUP_FOLDER else folder
        self._config.backups_to_keep = keep_count(self._keep_var.get())
