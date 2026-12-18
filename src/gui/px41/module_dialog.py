"""
The Firmware window's Load Module dialog (GitHub issue #100): where the
pages of a MOD file go, before they are written.

px41.mod_file.place_module() works out a starting placement from the
file's own page fields: the first free pages from 8 up. The dialog shows
one row per page and lets the user change every field of it: the slot
(any empty user slot), the page (4 or 6-F), the bank, the bank and module
groups and the name, so a module can be tried anywhere on the calculator.
`apply(placements)` writes them all or none, and raises px41.FirmwareError
for a mapping the firmware refuses, which the dialog shows without
closing.
"""

import dataclasses
import logging
import platform

import customtkinter as ctk

from gui.common.contrast import SECONDARY_TEXT, WARNING_TEXT
from gui.common.dialog_common import build_dialog_button_row, fit_dialog, scaled
from gui.px41.firmware_slot_dialog import BANKS, PAGES
from px41 import FirmwareError
from px41.firmware import SERVICE_PAGE, page_warning

logger = logging.getLogger(__name__)

DIALOG_WIDTH = 720
HEADINGS = ("Slot", "Page", "Bank", "Bank group", "Module group", "Name", "MOD says")


class ModuleDialog(ctk.CTkToplevel):
    """Shows `placements` (px41.mod_file.Placement, one per page of
    `module`, a ModFile) and writes them with `apply`. `slots` are the
    slot numbers a page may go in (the empty user slots). `note`, if
    given, says why the starting pages clash with other modules.
    `applied`, once applied, is what was written."""

    def __init__(self, master, module, file_name, placements, apply, slots, note=""):
        super().__init__(master)
        self.applied = None
        self._placements = placements
        self._apply = apply
        self.title("Load Module")
        self.resizable(False, False)
        self.transient(master)
        if platform.system() == "Darwin" and hasattr(master, "_menubar"):
            self.config(menu=master._menubar)

        about = (
            f"{file_name}: {module.title}, {len(module.pages)} "
            f"page{'s' if len(module.pages) != 1 else ''}. They go in these "
            "slots, placed by the file's own page fields on the first free "
            "pages from 8 up. You can change any of it."
        )
        ctk.CTkLabel(
            self, text=about, justify="left", wraplength=scaled(DIALOG_WIDTH - 40)
        ).pack(padx=20, pady=(20, 8), anchor="w")

        table = ctk.CTkFrame(self, fg_color="transparent")
        table.pack(padx=20, fill="x")
        for column, heading in enumerate(HEADINGS):
            ctk.CTkLabel(table, text=heading, text_color=SECONDARY_TEXT).grid(
                row=0, column=column, sticky="w", padx=(0, 12)
            )
        slot_values = [str(s) for s in slots]
        self.rows = []
        for row, (placement, page) in enumerate(zip(placements, module.pages), 1):
            variables = {
                "slot": ctk.StringVar(value=str(placement.slot)),
                "page": ctk.StringVar(value=f"{placement.page:X}"),
                "bank": ctk.StringVar(value=str(placement.bank)),
                "bank_group": ctk.StringVar(value=str(placement.bank_group)),
                "module_group": ctk.StringVar(value=str(placement.module_group)),
                "name": ctk.StringVar(value=placement.name.rstrip()),
            }
            self.rows.append(variables)
            widgets = (
                self._menu(table, slot_values, variables["slot"]),
                self._menu(table, PAGES, variables["page"]),
                self._menu(table, BANKS, variables["bank"]),
                self._entry(table, variables["bank_group"], 56),
                self._entry(table, variables["module_group"], 56),
                self._entry(table, variables["name"], 80),
                ctk.CTkLabel(table, text=page.placement_text),
            )
            for column, widget in enumerate(widgets):
                widget.grid(row=row, column=column, sticky="w", padx=(0, 12), pady=2)

        self._page_warning = ctk.CTkLabel(
            self,
            text="",
            justify="left",
            text_color=WARNING_TEXT,
            wraplength=scaled(DIALOG_WIDTH - 40),
        )
        self._page_warning.pack(padx=20, pady=(8, 0), anchor="w")
        self._modules_pages = module.pages
        for variables in self.rows:
            variables["page"].trace_add("write", lambda *_: self._warn_pages())
        self._warn_pages()

        self._note = ctk.CTkLabel(
            self,
            text=note,
            justify="left",
            text_color=SECONDARY_TEXT,
            wraplength=scaled(DIALOG_WIDTH - 40),
        )
        self._note.pack(padx=20, pady=(8, 0), anchor="w")
        self._error = ctk.CTkLabel(
            self,
            text="",
            justify="left",
            text_color=WARNING_TEXT,
            wraplength=scaled(DIALOG_WIDTH - 40),
        )
        self._error.pack(padx=20, anchor="w")

        build_dialog_button_row(
            self,
            primary_text="Load",
            on_primary=self._on_load,
            on_cancel=self.destroy,
            pack_kwargs={"padx": 20, "pady": (12, 20), "fill": "x"},
        )
        self.bind("<Escape>", lambda _event: self.destroy())
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        fit_dialog(self, DIALOG_WIDTH)
        self.grab_set()

    @staticmethod
    def _menu(table, values, variable):
        return ctk.CTkOptionMenu(
            table, values=values, variable=variable, width=scaled(64)
        )

    @staticmethod
    def _entry(table, variable, width):
        return ctk.CTkEntry(table, textvariable=variable, width=scaled(width))

    def _warn_pages(self):
        """The page-4 warning (#100), for pages put there that the MOD
        file doesn't place there itself."""
        names = [
            v["name"].get() or page.name
            for v, page in zip(self.rows, self._modules_pages)
            if v["page"].get() == f"{SERVICE_PAGE:X}" and page.placement != SERVICE_PAGE
        ]
        self._page_warning.configure(text=page_warning(SERVICE_PAGE, names))

    def chosen(self) -> list:
        """The placements as the user set them. Raises ValueError for a
        group that isn't a whole number."""
        return [
            dataclasses.replace(
                p,
                slot=int(v["slot"].get()),
                page=int(v["page"].get(), 16),
                bank=int(v["bank"].get()),
                bank_group=int(v["bank_group"].get()),
                module_group=int(v["module_group"].get()),
                name=v["name"].get(),
            )
            for p, v in zip(self._placements, self.rows)
        ]

    def _on_load(self):
        try:
            placements = self.chosen()
        except ValueError:
            self._error.configure(text="The groups are whole numbers, 0-254.")
            return
        try:
            self._apply(placements)
        except FirmwareError as e:
            logger.error("Module not loaded: %s", e)
            self._error.configure(text=str(e))
            return
        self.applied = placements
        self.destroy()
