"""
Modal, read-only dialog listing the application's keyboard shortcuts --
Help > Keyboard Shortcuts.

The shortcuts below are plain copies of the accelerator strings
`gui/common/menus.py`'s `MenuBar` already defines; there's no single shared
source of truth for them (menus, key bindings, and this dialog are three
separate places), so if a shortcut is ever added, changed, or removed in
`menus.py`, update _SECTIONS below to match. An app's own menus bring their
own sections, which the main window passes in as `extra_sections` (#91;
DM41_Explorer's Connect section is in gui/dm41/connect_menu.py).
"""

import platform
import customtkinter as ctk

from gui.common.fonts import font_for
from gui.common.dialog_common import fit_dialog, scaled

PLATFORM_SYSTEM = platform.system()

_ACC = "Command" if PLATFORM_SYSTEM == "Darwin" else "Control"

# (section title, [(action label, shortcut text), ...])
_SECTIONS = [
    (
        "File",
        [
            ("New Memory Buffer", f"{_ACC}+N"),
            ("Open State...", f"{_ACC}+O"),
            ("Save State", f"{_ACC}+S"),
            ("Save State As...", f"{_ACC}+Shift+S"),
            ("Preferences", f"{_ACC}+,"),
            ("Quit", f"{_ACC}+Q"),
        ],
    ),
    (
        "View",
        [
            ("Refresh Tabs", "F5"),
        ],
    ),
    (
        # Export/Import aren't menu items at all -- they're header buttons
        # on the Data Registers/XM Files/Programs tabs -- but the shortcuts
        # are real and global (see MenuBar.bind_shortcuts() in menus.py),
        # so they belong here too.
        "Data Registers / XM Files / Programs tabs",
        [
            ("Export...", f"{_ACC}+E"),
            ("Import...", f"{_ACC}+I"),
        ],
    ),
    (
        # The same Cmd/Ctrl+E, forwarded to the Key Assignments tab's own
        # header button (issue #76). It has no Import.
        "Key Assignments tab",
        [
            ("Save PDF...", f"{_ACC}+E"),
        ],
    ),
]

DIALOG_WIDTH = 460


class KeyboardShortcutsDialog(ctk.CTkToplevel):
    """Blocking modal dialog that just lists every keyboard shortcut the
    app currently binds. Purely informational -- unlike the app's other
    dialogs (see gui/common/dialog_common.py) there's no Cancel/primary pair,
    just a single Close button."""

    def __init__(self, master, extra_sections=()):
        super().__init__(master)
        self.title("Keyboard Shortcuts")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        if PLATFORM_SYSTEM == "Darwin" and hasattr(master, "_menubar"):
            self.config(menu=master._menubar)

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(padx=16, pady=(16, 8), fill="both", expand=True)
        body.grid_columnconfigure(0, weight=1)
        body.grid_columnconfigure(1, weight=0)

        # The app's own sections go after File, where their menus are.
        sections = _SECTIONS[:1] + list(extra_sections) + _SECTIONS[1:]
        row = 0
        for section_title, shortcuts in sections:
            ctk.CTkLabel(
                body,
                text=section_title,
                font=font_for("title"),
                anchor="w",
            ).grid(
                row=row,
                column=0,
                columnspan=2,
                sticky="w",
                pady=(10 if row else 0, 4),
            )
            row += 1
            for label, shortcut in shortcuts:
                ctk.CTkLabel(body, text=label, anchor="w").grid(
                    row=row, column=0, sticky="w", padx=(12, 24), pady=2
                )
                ctk.CTkLabel(
                    body,
                    text=shortcut,
                    anchor="e",
                    font=font_for("mono"),
                ).grid(row=row, column=1, sticky="e", pady=2)
                row += 1

        ctk.CTkButton(self, text="Close", width=scaled(90), command=self.destroy).pack(
            padx=16, pady=(0, 16), anchor="e"
        )

        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Return>", lambda e: self.destroy())
        self.bind("<Escape>", lambda e: self.destroy())

        # DIALOG_WIDTH is for the default font; a larger font widens it, and
        # it is never narrower than the shortcut list needs.
        fit_dialog(self, DIALOG_WIDTH)
