"""
The Firmware window's Edit Placement dialog (GitHub issues #97, #98):
where a slot's ROM image goes in the PX-41CX's memory map.

A slot maps one 4K ROM image to a page and bank. A module of several pages
(Advantage, PPC) shares one module group, so the calculator plugs in and
ejects its pages as one; the dialog names the other slots in the group
chosen, so moving one page of such a module doesn't come as a surprise.

The dialog doesn't touch the firmware itself: `apply(values)` does, and
raises px41.FirmwareError for a mapping the firmware refuses, which the
dialog shows without closing.
"""

import logging
import platform

import customtkinter as ctk

from gui.common.contrast import SECONDARY_TEXT, WARNING_TEXT
from gui.common.dialog_common import build_dialog_button_row, fit_dialog, scaled
from px41 import FirmwareError
from px41.firmware import NAME_LENGTH, SERVICE_PAGE, USER_PAGES, page_warning

logger = logging.getLogger(__name__)

DIALOG_WIDTH = 460
# Pages a user module can use: 4 and 6-F. Load Module starts from 8 up
# (#98), but 4, 6 and 7 are offered so they can be tried (#100).
PAGES = [f"{p:X}" for p in USER_PAGES]
BANKS = ["1", "2", "3", "4"]


class SlotDialog(ctk.CTkToplevel):
    """Asks where the ROM image `about` (a line describing it) goes in slot
    `slot` (a px41.Slot). `initial` holds the starting values (page, bank,
    bank_group, module_group, name); `group_members(module_group)` names
    the other slots in a module group; `apply(values)` makes the change.
    `values` is the dict apply() was given, once it succeeded. `action`
    names what the dialog does, on its title and button."""

    def __init__(
        self, master, slot, about, initial, group_members, apply, action="Move"
    ):
        super().__init__(master)
        self.values = None
        self._slot = slot
        self._group_members = group_members
        self._apply = apply
        self.title(f"{action} Slot {slot.index}")
        self.resizable(False, False)
        self.transient(master)
        if platform.system() == "Darwin" and hasattr(master, "_menubar"):
            self.config(menu=master._menubar)

        ctk.CTkLabel(
            self, text=about, justify="left", wraplength=scaled(DIALOG_WIDTH - 40)
        ).pack(padx=20, pady=(20, 8), anchor="w")

        form = ctk.CTkFrame(self, fg_color="transparent")
        form.pack(padx=20, fill="x")
        self.page = ctk.StringVar(value=f"{initial['page']:X}")
        self.bank = ctk.StringVar(value=str(initial["bank"]))
        self.bank_group = ctk.StringVar(value=str(initial["bank_group"]))
        self.module_group = ctk.StringVar(value=str(initial["module_group"]))
        self.name = ctk.StringVar(value=initial["name"].rstrip())
        rows = (
            ("Page:", ctk.CTkOptionMenu(form, values=PAGES, variable=self.page)),
            ("Bank:", ctk.CTkOptionMenu(form, values=BANKS, variable=self.bank)),
            ("Bank group:", ctk.CTkEntry(form, textvariable=self.bank_group)),
            ("Module group:", ctk.CTkEntry(form, textvariable=self.module_group)),
            (
                f"Name (up to {NAME_LENGTH}):",
                ctk.CTkEntry(form, textvariable=self.name),
            ),
        )
        for row, (text, widget) in enumerate(rows):
            ctk.CTkLabel(form, text=text).grid(row=row, column=0, sticky="w", pady=3)
            widget.grid(row=row, column=1, sticky="ew", padx=(12, 0), pady=3)
        form.columnconfigure(1, weight=1)

        self._group_note = ctk.CTkLabel(
            self,
            text="",
            justify="left",
            text_color=SECONDARY_TEXT,
            wraplength=scaled(DIALOG_WIDTH - 40),
        )
        self._group_note.pack(padx=20, pady=(8, 0), anchor="w")
        # A slot already on page 4 holds a module written for it, most
        # likely: warn only when one is moved there (#100).
        self._started_on_4 = initial["page"] == SERVICE_PAGE
        self._page_warning = ctk.CTkLabel(
            self,
            text="",
            justify="left",
            text_color=WARNING_TEXT,
            wraplength=scaled(DIALOG_WIDTH - 40),
        )
        self._page_warning.pack(padx=20, anchor="w")
        self.page.trace_add("write", lambda *_: self._warn_page())
        self._warn_page()
        self._error = ctk.CTkLabel(
            self,
            text="",
            justify="left",
            text_color=WARNING_TEXT,
            wraplength=scaled(DIALOG_WIDTH - 40),
        )
        self._error.pack(padx=20, anchor="w")
        self.module_group.trace_add("write", lambda *_: self._describe_group())
        self._describe_group()

        build_dialog_button_row(
            self,
            primary_text=action,
            on_primary=self._on_replace,
            on_cancel=self.destroy,
            pack_kwargs={"padx": 20, "pady": (12, 20), "fill": "x"},
        )
        self.bind("<Escape>", lambda _event: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        fit_dialog(self, DIALOG_WIDTH)
        self.grab_set()

    def _warn_page(self):
        moved_to_4 = self.page.get() == f"{SERVICE_PAGE:X}" and not self._started_on_4
        name = self.name.get().strip() or f"Slot {self._slot.index}"
        self._page_warning.configure(
            text=page_warning(SERVICE_PAGE, [name] if moved_to_4 else [])
        )

    def _describe_group(self):
        try:
            group = int(self.module_group.get())
        except ValueError:
            self._group_note.configure(text="")
            return
        others = [s for s in self._group_members(group) if s.index != self._slot.index]
        if not others:
            text = f"Module group {group} holds no other slot: a module of its own."
        else:
            names = ", ".join(f"slot {s.index} ({s.name.rstrip()})" for s in others)
            text = (
                f"Module group {group} also holds {names}: they are plugged in "
                "and ejected together with this one, as one module."
            )
        self._group_note.configure(text=text)

    def _on_replace(self):
        try:
            values = {
                "page": int(self.page.get(), 16),
                "bank": int(self.bank.get()),
                "bank_group": int(self.bank_group.get()),
                "module_group": int(self.module_group.get()),
                "name": self.name.get(),
            }
        except ValueError:
            self._error.configure(text="The groups are whole numbers, 0-254.")
            return
        try:
            self._apply(values)
        except FirmwareError as e:
            logger.error("Slot %d not replaced: %s", self._slot.index, e)
            self._error.configure(text=str(e))
            return
        self.values = values
        self.destroy()
