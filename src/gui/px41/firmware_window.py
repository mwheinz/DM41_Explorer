"""
PX41_Explorer's Firmware window (GitHub issue #97, step 5 of #87): choose
which modules a PX-41CX firmware image holds, and set its Info lines and
date language, through px41/ (#96).

One window per image file, beside the memory editor. It works on files
only: reading firmware from the calculator and flashing it are step 6.

- The ROM slot table, each module named from the XROM libraries by its
  XROM number and function count (module_title()); slots 0-5 are the
  HP-41CX's own ROMs and can't be changed.
- Page and XROM clashes, in words.
- Replace a user slot from a .ROM file (firmware_slot_dialog.py), empty
  a whole module (every slot of its module group), export a slot's ROM.
- The four Info lines and the date language, disabled with the reason for
  versions that can't change them.
- Save As only, after a list of what changed: the opened file is never
  written, so it stays as the recovery image (#87, 7.6).

An image with problems() (a garbled slot table, as from a damaged
read-back) opens read-only.
"""

import logging
import re
import platform
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from gui.common.contrast import SECONDARY_TEXT, WARNING_TEXT
from gui.common.dialog_common import ask_yes_no, fit_dialog, scaled
from gui.common.fonts import font_for
from gui.common.tab_common import (
    apply_row_tags,
    build_tree_with_scrollbar,
    fit_columns,
    highlight_selected_row,
    style_treeview,
)
from gui.px41.firmware_slot_dialog import SlotDialog
from memory.xrom_import import user_library_paths
from memory.xrom_library import load_libraries
from px41 import (
    LANGUAGES,
    FirmwareError,
    info_line_text,
    load_rom_file,
    rom_file_bytes,
)
from px41.firmware import INFO_LINE_LENGTH, MODULE_PAGES, USER_SLOTS

logger = logging.getLogger(__name__)

WINDOW_WIDTH = 820
HEX_TYPES = [("Firmware images", "*.hex"), ("All files", "*.*")]
ROM_TYPES = [("ROM images", "*.rom *.ROM"), ("All files", "*.*")]
# For saving: one pattern per type, as Save As in state_files.py (#94).
ROM_SAVE_TYPES = [("ROM image", "*.rom"), ("All files", "*.*")]


def _ask_save_path(window, *, title, stem, extension, filetypes):
    """asksaveasfilename() for a file named `stem` + `extension`. The name
    is offered without its extension: Tk 9's macOS panel added the
    extension again to one that had it, saving "x.hex.hex" (#98). A doubled
    extension that still comes back is undone."""
    path = filedialog.asksaveasfilename(
        parent=window,
        title=title,
        defaultextension=extension,
        initialfile=stem,
        filetypes=filetypes,
    )
    if path and path.lower().endswith(extension * 2):
        path = path[: -len(extension)]
    return path


_TREE_STYLE = "Firmware.Treeview"
_TREE_COLUMNS = [
    ("slot", "Slot", 50, False),
    ("page", "Page", 50, False),
    ("bank", "Bank", 50, False),
    ("bank_group", "Bank Group", 90, False),
    ("module_group", "Module Group", 100, False),
    ("name", "Name", 80, False),
    ("module", "Module", 260, True),
]


def module_title(slot, libraries) -> str:
    """What a slot holds, in words: the library whose module has the
    slot's XROM number and function count, as "Math 1D (XROM 01)", or
    "XROM 05, 13 functions, no library" when none matches."""
    if slot.empty:
        return ""
    if slot.system:
        return "HP-41CX"
    if slot.bank > 1:
        return f"Bank {slot.bank} of module group {slot.module_group}"
    for library in libraries:
        for module in library.modules:
            if (
                module.xrom == slot.xrom
                and len(module.functions) == slot.function_count
            ):
                return f"{library.title} (XROM {slot.xrom:02d})"
    return f"XROM {slot.xrom:02d}, {slot.function_count} functions, no library"


def _first_free_page(slots) -> int:
    """The first module page (8-F) none of `slots` uses, or 8 when every
    one is taken: the user then picks the page to share, with its clash
    shown (#98)."""
    used = {s.page for s in slots}
    return next((p for p in MODULE_PAGES if p not in used), MODULE_PAGES[0])


def _first_free_group(slots) -> int:
    """The lowest module group, from 1, that none of `slots` uses: a group
    freed by emptying a module is used again (#98)."""
    used = {s.module_group for s in slots}
    return next(n for n in range(1, 256) if n not in used)


def _module_key(name: str) -> str:
    """A ROM file's or slot's name without a page suffix ("-1", "_2", "L",
    "U"), cut to a slot name's 6 characters: the same for every page of a
    module loaded from files named alike."""
    base = re.sub(r"[-_ ]?(\d+|[LUlu])$", "", name.strip())
    return base[:6].lower()


class FirmwareWindow(ctk.CTkToplevel):
    """The Firmware window for `firmware` (a px41.Firmware) read from
    `path`. `config` is the app's preferences (for the user's XROM
    libraries); `on_closed(window)` is called once it has closed."""

    def __init__(self, master, firmware, path, config, on_closed=None, on_flash=None):
        super().__init__(master)
        self.firmware = firmware
        self.source_path = Path(path).resolve()
        self.path = self.source_path
        self._original = firmware.copy()
        self._saved = firmware.copy()
        self._on_closed = on_closed
        self._on_flash = on_flash
        self.read_only = bool(firmware.problems())
        if platform.system() == "Darwin" and hasattr(master, "_menubar"):
            self.config(menu=master._menubar)
        self._libraries, errors = load_libraries(
            user_paths=user_library_paths(config.xrom_directory)
        )
        for error in errors:
            logger.warning("XROM library not loaded: %s", error)

        self._header = ctk.CTkLabel(self, text="", font=font_for("title"), anchor="w")
        self._header.pack(padx=16, pady=(16, 0), fill="x")
        self._details = ctk.CTkLabel(
            self, text="", anchor="w", text_color=SECONDARY_TEXT
        )
        self._details.pack(padx=16, fill="x")
        self._problems = ctk.CTkLabel(
            self,
            text="",
            anchor="w",
            justify="left",
            text_color=WARNING_TEXT,
            wraplength=scaled(WINDOW_WIDTH - 40),
        )
        self._problems.pack(padx=16, fill="x")

        self._build_slots()
        self._build_settings()
        self._build_bottom()
        self._keep_the_bottom_whole()

        self.protocol("WM_DELETE_WINDOW", self.close)
        self.render()
        fit_dialog(self, WINDOW_WIDTH)

    # -- Building ---------------------------------------------------------------

    def _build_slots(self):
        ctk.CTkLabel(self, text="ROM Slots", font=font_for("title")).pack(
            padx=16, pady=(12, 4), anchor="w"
        )
        frame = self._tree_frame = ctk.CTkFrame(self, fg_color="transparent")
        frame.pack(padx=16, fill="both", expand=True)
        stripe = style_treeview(_TREE_STYLE)
        self.tree, _ = build_tree_with_scrollbar(
            frame, _TREE_COLUMNS, style=_TREE_STYLE
        )
        self.tree.configure(height=18)
        apply_row_tags(self.tree, stripe)
        self.tree.bind("<<TreeviewSelect>>", self._on_select)

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.pack(padx=16, pady=(6, 0), fill="x")
        self.replace_button = ctk.CTkButton(
            buttons, text="Replace from .ROM File...", command=self.replace_slot
        )
        self.replace_button.pack(side="left")
        self.edit_button = ctk.CTkButton(
            buttons, text="Edit Placement...", command=self.edit_slot
        )
        self.edit_button.pack(side="left", padx=(8, 0))
        self.empty_button = ctk.CTkButton(
            buttons, text="Empty Module", command=self.empty_module
        )
        self.empty_button.pack(side="left", padx=(8, 0))
        self.export_button = ctk.CTkButton(
            buttons, text="Export .ROM File...", command=self.export_slot
        )
        self.export_button.pack(side="left", padx=(8, 0))

        self.clashes = ctk.CTkLabel(
            self,
            text="",
            anchor="w",
            justify="left",
            wraplength=scaled(WINDOW_WIDTH - 40),
        )
        self.clashes.pack(padx=16, pady=(8, 0), fill="x")

    def _build_settings(self):
        ctk.CTkLabel(self, text="Info Lines", font=font_for("title")).pack(
            padx=16, pady=(12, 4), anchor="w"
        )
        self.info_note = ctk.CTkLabel(
            self, text="", anchor="w", justify="left", text_color=SECONDARY_TEXT
        )
        self.info_note.pack(padx=16, fill="x")
        self.info_vars = []
        self.info_entries = []
        # Lines a field can't show (bytes other than text and the box
        # characters): kept as they are unless typed in.
        self._unshown_lines = []
        for number, raw in enumerate(self.firmware.info_lines or [b""] * 4, start=1):
            text = info_line_text(raw)
            if text is None:
                self._unshown_lines.append(number)
            var = ctk.StringVar(value=text or "")
            entry = ctk.CTkEntry(self, textvariable=var, font=font_for("mono"))
            entry.pack(padx=16, pady=2, fill="x")
            var.trace_add("write", lambda *_a, n=number: self._on_info_changed(n))
            self.info_vars.append(var)
            self.info_entries.append(entry)

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(padx=16, pady=(12, 0), fill="x")
        ctk.CTkLabel(row, text="Date language:").pack(side="left")
        self.language = ctk.StringVar(value=self.firmware.language or "")
        self.language_menu = ctk.CTkOptionMenu(
            row,
            values=list(LANGUAGES),
            variable=self.language,
            command=self._on_language,
        )
        self.language_menu.pack(side="left", padx=(8, 0))
        self.language_note = ctk.CTkLabel(row, text="", text_color=SECONDARY_TEXT)
        self.language_note.pack(side="left", padx=(8, 0))

    def _build_bottom(self):
        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(padx=16, pady=(16, 16), fill="x")
        self.state_label = ctk.CTkLabel(row, text="", text_color=SECONDARY_TEXT)
        self.state_label.pack(side="left")
        self.save_button = ctk.CTkButton(row, text="Save As...", command=self.save_as)
        self.save_button.pack(side="right")
        self.flash_button = ctk.CTkButton(
            row, text="Flash to PX-41CX...", command=self.flash
        )
        if self._on_flash is not None:
            self.flash_button.pack(side="right", padx=(0, 8))
        ctk.CTkButton(row, text="Close", command=self.close).pack(
            side="right", padx=(0, 8)
        )

    def _keep_the_bottom_whole(self):
        """Packs everything below the slot list from the bottom up, ahead
        of the list, so when the window is short of room (a long list of
        clashes) the list gives way, not the buttons under it (#98). Tk's
        packer squeezes whatever is packed last."""
        slaves = self.pack_slaves()
        below = slaves[slaves.index(self._tree_frame) + 1 :]
        for widget in reversed(below):
            widget.pack_configure(side="bottom", before=self._tree_frame)

    # -- Showing ----------------------------------------------------------------

    @property
    def modified(self) -> bool:
        """Whether the image differs from the file last opened or saved."""
        return (
            self.firmware.data != self._saved.data
            or self.firmware.defined != self._saved.defined
        )

    def render(self):
        fw = self.firmware
        self.title(f"{self.path.name}{' *' if self.modified else ''} - Firmware")
        self._header.configure(text=self.path.name)
        details = [f"Firmware {fw.version}"]
        if fw.built:
            details.append(f"built {fw.built}")
        details.append(f"{fw.font or 'unknown'} font")
        details.append(f"{fw.language or 'unknown'} dates")
        self._details.configure(text=" · ".join(details))
        problems = fw.problems()
        self._problems.configure(
            text=(
                "This image looks damaged, so it opens read-only:\n"
                + "\n".join(problems)
                if problems
                else ""
            )
        )

        selected = self._selected_index()
        self.tree.delete(*self.tree.get_children())
        for slot in fw.slots:
            empty = slot.empty
            self.tree.insert(
                "",
                "end",
                iid=str(slot.index),
                values=(
                    slot.index,
                    "" if empty else f"{slot.page:X}",
                    "" if empty else slot.bank,
                    "" if empty else slot.bank_group,
                    "" if empty else slot.module_group,
                    slot.name.rstrip(),
                    module_title(slot, self._libraries),
                ),
                tags=("oddrow",) if slot.index % 2 else (),
            )
        fit_columns(self.tree, _TREE_COLUMNS)
        if selected is not None:
            self.tree.selection_set(str(selected))
        self.clashes.configure(text=self.clash_text())

        if not fw.can_set_info_lines:
            self.info_note.configure(
                text=f"The Info lines of firmware {fw.version} can't be changed: "
                "where they are in this version isn't known."
            )
        else:
            self.info_note.configure(text=self._info_hint())
        info_state = (
            "normal" if fw.can_set_info_lines and not self.read_only else "disabled"
        )
        for entry in self.info_entries:
            entry.configure(state=info_state)
        language_ok = fw.can_set_language and not self.read_only
        self.language_menu.configure(state="normal" if language_ok else "disabled")
        self.language_note.configure(
            text="" if fw.can_set_language else "Firmware before 0.903 can't change it."
        )
        self.save_button.configure(state="disabled" if self.read_only else "normal")
        self.flash_button.configure(state="disabled" if self.read_only else "normal")
        self.state_label.configure(text="Unsaved changes" if self.modified else "")
        self._update_buttons()

    def clash_text(self) -> str:
        fw = self.firmware
        names = {s.index: s.name.rstrip() for s in fw.slots}
        lines = []
        for (page, bank), indexes in fw.page_clashes().items():
            lines.append(
                f"{_join([names[i] for i in indexes])} "
                f"{'both' if len(indexes) == 2 else 'all'} use page {page:X}"
                f"{f', bank {bank}' if bank > 1 else ''}: only one of them can "
                "be plugged in at a time."
            )
        for xrom, indexes in fw.xrom_clashes().items():
            lines.append(
                f"{_join([names[i] for i in indexes])} share XROM {xrom:02d}: "
                "plugged in together, the calculator can't tell their "
                "functions apart."
            )
        return "\n".join(lines) or "No clashes between modules."

    def _selected_index(self):
        selection = self.tree.selection() if hasattr(self, "tree") else ()
        return int(selection[0]) if selection else None

    def _selected_slot(self):
        index = self._selected_index()
        return self.firmware.slot(index) if index is not None else None

    def _on_select(self, _event=None):
        highlight_selected_row(self.tree)
        self._update_buttons()

    def _update_buttons(self):
        slot = self._selected_slot()
        user = slot is not None and slot.index in USER_SLOTS
        editable = user and not self.read_only
        self.replace_button.configure(state="normal" if editable else "disabled")
        filled = user and not slot.empty
        self.empty_button.configure(
            state="normal" if editable and filled else "disabled"
        )
        self.edit_button.configure(
            state="normal" if editable and filled else "disabled"
        )
        self.export_button.configure(state="normal" if filled else "disabled")

    # -- Changing -----------------------------------------------------------------

    def _changed(self):
        self.render()

    def group_members(self, module_group):
        return [
            s
            for s in self.firmware.slots
            if s.index in USER_SLOTS and not s.empty and s.module_group == module_group
        ]

    def replace_slot(self, rom_path=None):
        slot = self._selected_slot()
        if slot is None or slot.index not in USER_SLOTS or self.read_only:
            return None
        rom_path = rom_path or filedialog.askopenfilename(
            parent=self, title="Choose a ROM Image", filetypes=ROM_TYPES
        )
        if not rom_path:
            return None
        try:
            words = load_rom_file(rom_path)
        except (OSError, FirmwareError) as e:
            logger.error("Could not read ROM file %s: %s", rom_path, e)
            messagebox.showerror("Could Not Read ROM File", str(e), parent=self)
            return None
        stem = Path(rom_path).stem
        if slot.empty:
            initial = self._new_slot_values(slot, words, stem)
        else:
            # A module left on page 6 or 7 by an older edit moves to a
            # module page (#98).
            others = [s for s in self.group_members_all() if s.index != slot.index]
            initial = {
                "page": slot.page
                if slot.page in MODULE_PAGES
                else _first_free_page(others),
                "bank": slot.bank,
                "bank_group": slot.bank_group,
                "module_group": slot.module_group,
                "name": stem[:6],
            }
        about = (
            f"{Path(rom_path).name}: XROM {words[0]:02d}, {words[1]} functions. "
            f"It replaces what slot {slot.index} holds now"
            f"{f' ({slot.name.rstrip()})' if not slot.empty else ''}."
        )

        def apply(values):
            self.firmware.set_slot(slot.index, words, **values)
            logger.info(
                "Firmware slot %d replaced from %s: %s", slot.index, rom_path, values
            )

        dialog = SlotDialog(self, slot, about, initial, self.group_members, apply)
        self.wait_window(dialog)
        self._changed()
        return dialog.values

    def _new_slot_values(self, slot, words, stem):
        """Starting values for a ROM going into an empty slot. The other
        page of a module already loaded (#98) joins its module group, on
        the page after it: one whose file name differs only by a page
        suffix (navigation-1, navigation-2), or a page with no functions
        and the same XROM number (an upper page). Otherwise the lowest free
        group."""
        others = [s for s in self.group_members_all() if s.index != slot.index]
        key = _module_key(stem)
        partner = next(
            (
                s
                for s in reversed(others)
                if _module_key(s.name) == key
                or (words[1] == 0 and s.xrom == words[0] and s.xrom)
            ),
            None,
        )
        if partner is not None:
            pages = [s.page for s in others if s.module_group == partner.module_group]
            return {
                "page": min(max(pages) + 1, MODULE_PAGES[-1]),
                "bank": 1,
                "bank_group": partner.bank_group,
                "module_group": partner.module_group,
                "name": stem[:6],
            }
        return {
            "page": _first_free_page(others),
            "bank": 1,
            "bank_group": 0,
            "module_group": _first_free_group(others),
            "name": stem[:6],
        }

    def edit_slot(self):
        """Edit Placement... (#98): changes a filled slot's page, bank, bank
        group, module group or name, keeping its ROM, so a module can be
        moved without loading its ROM file again."""
        slot = self._selected_slot()
        if slot is None or slot.empty or slot.index not in USER_SLOTS or self.read_only:
            return None
        words = self.firmware.rom_words(slot.index)
        others = [s for s in self.group_members_all() if s.index != slot.index]
        initial = {
            "page": slot.page
            if slot.page in MODULE_PAGES
            else _first_free_page(others),
            "bank": slot.bank,
            "bank_group": slot.bank_group,
            "module_group": slot.module_group,
            "name": slot.name,
        }
        about = (
            f"Slot {slot.index} ({slot.name.rstrip()}): XROM {words[0]:02d}, "
            f"{words[1]} functions. Its ROM stays; only where it goes changes."
        )

        def apply(values):
            self.firmware.set_slot(slot.index, words, **values)
            logger.info("Firmware slot %d moved: %s", slot.index, values)

        dialog = SlotDialog(
            self, slot, about, initial, self.group_members, apply, action="Move"
        )
        self.wait_window(dialog)
        self._changed()
        return dialog.values

    def group_members_all(self):
        return [s for s in self.firmware.slots if s.index in USER_SLOTS and not s.empty]

    def empty_module(self):
        slot = self._selected_slot()
        if slot is None or slot.empty or slot.index not in USER_SLOTS or self.read_only:
            return False
        members = self.group_members(slot.module_group)
        listing = "\n".join(f"  Slot {s.index}: {s.name.rstrip()}" for s in members)
        question = (
            f"Empty every slot of module group {slot.module_group}?\n\n{listing}\n\n"
            "The module will no longer be in the firmware."
        )
        if not ask_yes_no(self, "Empty Module", question):
            return False
        for member in members:
            self.firmware.clear_slot(member.index)
        logger.info(
            "Firmware module group %d emptied: slots %s",
            slot.module_group,
            [s.index for s in members],
        )
        self._changed()
        return True

    def export_slot(self, path=None):
        slot = self._selected_slot()
        if slot is None or slot.empty or slot.index not in USER_SLOTS:
            return None
        path = path or _ask_save_path(
            self,
            title="Export ROM Image",
            stem=slot.name.strip() or "slot",
            extension=".rom",
            filetypes=ROM_SAVE_TYPES,
        )
        if not path:
            return None
        try:
            Path(path).write_bytes(rom_file_bytes(self.firmware.rom_words(slot.index)))
        except OSError as e:
            logger.error("Could not export slot %d to %s: %s", slot.index, path, e)
            messagebox.showerror("Could Not Export ROM", str(e), parent=self)
            return None
        logger.info("Firmware slot %d exported to %s", slot.index, path)
        return path

    def _on_info_changed(self, number):
        if self.read_only or not self.firmware.can_set_info_lines:
            return
        text = self.info_vars[number - 1].get()
        try:
            self.firmware.set_info_line(number, text)
        except FirmwareError as e:
            self.info_note.configure(text=str(e), text_color=WARNING_TEXT)
            return
        self.info_note.configure(text=self._info_hint(), text_color=SECONDARY_TEXT)
        self._refresh_state()

    def _info_hint(self) -> str:
        hint = (
            f"Up to {INFO_LINE_LENGTH} characters each, shown in the calculator's "
            "Info menu."
        )
        hint += " An empty line is written blank."
        if self._unshown_lines:
            numbers = " and ".join(str(n) for n in self._unshown_lines)
            hint += (
                f" Line{'s' if len(self._unshown_lines) > 1 else ''} {numbers} "
                "hold characters that can't be shown here; they're kept unless "
                "you type in them."
            )
        return hint

    def _on_language(self, language):
        if self.read_only:
            return
        try:
            self.firmware.set_language(language)
        except FirmwareError as e:
            logger.error("Date language not set: %s", e)
            messagebox.showerror("Could Not Set Language", str(e), parent=self)
            return
        self._changed()

    def _refresh_state(self):
        """The title and saved state, without rebuilding the fields being
        typed in."""
        self.title(f"{self.path.name}{' *' if self.modified else ''} - Firmware")
        self.state_label.configure(text="Unsaved changes" if self.modified else "")

    # -- Saving and closing -----------------------------------------------------

    def change_list(self):
        """The changes since the image was opened, by region."""
        return self._original.differences(self.firmware)

    def _blank_empty_lines(self):
        """An empty Info field means a blank line, not the line the image
        had (#98): write it so, except for lines a field can't show."""
        if self.read_only or not self.firmware.can_set_info_lines:
            return
        for number, var in enumerate(self.info_vars, start=1):
            if var.get() or number in self._unshown_lines:
                continue
            if self.firmware.info_lines[number - 1].strip(b" "):
                self.firmware.set_info_line(number, "")
        self._refresh_state()

    def save_as(self, path=None):
        if self.read_only:
            return None
        self._blank_empty_lines()
        changes = self.change_list()
        unknown = [c for c in changes if c.region == "other"]
        if unknown:
            message = (
                "The image has changes outside the parts the Firmware window "
                f"edits (first at 0x{unknown[0].start:05X}), so it isn't saved."
            )
            logger.error(message)
            messagebox.showerror("Not Saved", message, parent=self)
            return None
        path = path or _ask_save_path(
            self,
            title="Save Firmware Image As",
            stem=f"{self.source_path.stem}-custom",
            extension=".hex",
            filetypes=HEX_TYPES,
        )
        if not path:
            return None
        path = Path(path).resolve()
        if path == self.source_path:
            message = (
                f"{path.name} is the image this window opened. It isn't "
                "overwritten, so it stays as the image to go back to: choose "
                "another name."
            )
            logger.error("Firmware not saved over its source %s", path)
            messagebox.showerror("Choose Another Name", message, parent=self)
            return None
        regions = [c.region for c in changes]
        listing = "\n".join(f"  {r[0].upper()}{r[1:]}" for r in dict.fromkeys(regions))
        question = (
            f"Changed since {self.source_path.name} was opened:\n\n"
            f"{listing or '  Nothing'}\n\nSave the image as {path.name}?"
        )
        if not ask_yes_no(self, "Save Firmware Image", question):
            return None
        try:
            self.firmware.save(path)
        except OSError as e:
            logger.error("Could not save firmware to %s: %s", path, e)
            messagebox.showerror("Could Not Save", str(e), parent=self)
            return None
        logger.info("Firmware saved to %s: %s", path, ", ".join(regions) or "unchanged")
        self.path = path
        self._saved = self.firmware.copy()
        self._changed()
        return path

    def flash(self):
        """Flash to PX-41CX... (#98): the image as saved, so a file holds
        what the calculator will."""
        if self.read_only or self._on_flash is None:
            return None
        if self.modified:
            message = "Save the image first, so a file holds what you flash."
            logger.error("Firmware not flashed: %s has unsaved changes", self.path)
            messagebox.showerror("Save First", message, parent=self)
            return None
        return self._on_flash(self.firmware, self.path.name, parent=self)

    def close(self):
        """Closes the window, asking first if it has unsaved changes.
        Returns whether it closed."""
        if self.modified and not ask_yes_no(
            self,
            "Unsaved Changes",
            f"{self.path.name} has changes that aren't saved. Close it anyway?",
        ):
            return False
        if self._on_closed:
            self._on_closed(self)
        self.destroy()
        return True


def _join(names) -> str:
    return ", ".join(names[:-1]) + " and " + names[-1] if len(names) > 1 else names[0]
