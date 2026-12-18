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
- Load a .mod file (module_dialog.py, #100): every page at once, placed
  by its own page fields on the first free pages from 8 up, every field
  open to change. Move a slot (Edit Placement, firmware_slot_dialog.py);
  empty a whole module (every slot of its module group), or every user
  slot. .ROM files are neither read nor written: a MOD file says how its
  pages belong together, which a .ROM file doesn't (#100).
- The four Info lines and the date language, disabled with the reason for
  versions that can't change them.
- The power-off image (#102): a preview, Choose Image... (0.904 and
  later; any picture, scaled to fit and dithered) and Export Image....
- Save As only, after a list of what changed: the opened file is never
  written, so it stays as the recovery image (#87, 7.6).

An image with problems() (a garbled slot table, as from a damaged
read-back) opens read-only.
"""

import logging
import platform
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import ImageOps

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
from gui.px41.module_dialog import ModuleDialog
from memory.xrom_import import user_library_paths
from memory.xrom_library import load_libraries
from px41 import LANGUAGES, FirmwareError, info_line_text
from px41 import splash
from px41.firmware import INFO_LINE_LENGTH, USER_SLOTS
from px41.mod_file import apply_placements, load_mod_file, place_module

logger = logging.getLogger(__name__)

WINDOW_WIDTH = 820
# For saving: one pattern per type, as Save As in state_files.py (#94).
HEX_TYPES = [("Firmware images", "*.hex"), ("All files", "*.*")]
MOD_TYPES = [("Module files", "*.mod *.MOD"), ("All files", "*.*")]
PICTURE_TYPES = [
    ("Pictures", "*.png *.bmp *.gif *.jpg *.jpeg *.tif *.tiff"),
    ("All files", "*.*"),
]
EXPORT_TYPES = [("PNG pictures", "*.png"), ("BMP pictures", "*.bmp")]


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
        self.load_button = ctk.CTkButton(
            buttons, text="Load Module...", command=self.load_module
        )
        self.load_button.pack(side="left")
        self.edit_button = ctk.CTkButton(
            buttons, text="Edit Placement...", command=self.edit_slot
        )
        self.edit_button.pack(side="left", padx=(8, 0))
        self.empty_button = ctk.CTkButton(
            buttons, text="Empty Module", command=self.empty_module
        )
        self.empty_button.pack(side="left", padx=(8, 0))
        self.empty_all_button = ctk.CTkButton(
            buttons, text="Empty All Modules...", command=self.empty_all
        )
        self.empty_all_button.pack(side="left", padx=(8, 0))

        self.clashes = ctk.CTkLabel(
            self,
            text="",
            anchor="w",
            justify="left",
            wraplength=scaled(WINDOW_WIDTH - 40),
        )
        self.clashes.pack(padx=16, pady=(8, 0), fill="x")

    def _build_settings(self):
        """The Info lines and date language, with the power-off image
        beside them."""
        columns = ctk.CTkFrame(self, fg_color="transparent")
        columns.pack(padx=16, pady=(12, 0), fill="x")
        right = ctk.CTkFrame(columns, fg_color="transparent")
        right.pack(side="right", anchor="n", padx=(16, 0))
        left = ctk.CTkFrame(columns, fg_color="transparent")
        left.pack(side="left", anchor="n", fill="x", expand=True)
        self._build_info(left)
        self._build_splash(right)

    def _build_info(self, parent):
        ctk.CTkLabel(parent, text="Info Lines", font=font_for("title")).pack(
            pady=(0, 4), anchor="w"
        )
        self.info_note = ctk.CTkLabel(
            parent,
            text="",
            anchor="w",
            justify="left",
            text_color=SECONDARY_TEXT,
            wraplength=scaled(WINDOW_WIDTH - splash.WIDTH - 90),
        )
        self.info_note.pack(fill="x")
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
            entry = ctk.CTkEntry(parent, textvariable=var, font=font_for("mono"))
            entry.pack(pady=2, fill="x")
            var.trace_add("write", lambda *_a, n=number: self._on_info_changed(n))
            self.info_vars.append(var)
            self.info_entries.append(entry)

        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(pady=(12, 0), fill="x")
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

    def _build_splash(self, parent):
        ctk.CTkLabel(parent, text="Power-Off Image", font=font_for("title")).pack(
            pady=(0, 4), anchor="w"
        )
        # The picture, with a thin border so a light one shows its edges.
        self.splash_preview = ctk.CTkLabel(
            parent,
            text="",
            width=splash.WIDTH + 2,
            height=splash.HEIGHT + 2,
            text_color=SECONDARY_TEXT,
        )
        self.splash_preview.pack(anchor="w")
        self._splash_image = None
        self.splash_note = ctk.CTkLabel(
            parent,
            text="",
            anchor="w",
            justify="left",
            text_color=SECONDARY_TEXT,
            wraplength=scaled(splash.WIDTH),
        )
        self.splash_note.pack(pady=(4, 0), fill="x")
        buttons = ctk.CTkFrame(parent, fg_color="transparent")
        buttons.pack(pady=(6, 0), anchor="w")
        self.choose_splash_button = ctk.CTkButton(
            buttons, text="Choose Image...", width=120, command=self.choose_splash
        )
        self.choose_splash_button.pack(side="left")
        self.export_splash_button = ctk.CTkButton(
            buttons, text="Export Image...", width=120, command=self.export_splash
        )
        self.export_splash_button.pack(side="left", padx=(8, 0))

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
        self._render_splash()
        self.save_button.configure(state="disabled" if self.read_only else "normal")
        self.flash_button.configure(state="disabled" if self.read_only else "normal")
        self.state_label.configure(text="Unsaved changes" if self.modified else "")
        self._update_buttons()

    def _render_splash(self):
        fw = self.firmware
        pixels = fw.splash
        if pixels is None:
            self._splash_image = None
            self.splash_preview.configure(image="", text="No image to show")
        else:
            picture = ImageOps.expand(
                splash.to_image(pixels).convert("L"), border=1, fill=128
            )
            self._splash_image = ctk.CTkImage(
                light_image=picture, dark_image=picture, size=picture.size
            )
            self.splash_preview.configure(image=self._splash_image, text="")
        if fw.can_set_splash:
            note = (
                f"Shown when the calculator is turned off, if that's on in its "
                f"configuration menu. {splash.WIDTH}\u00a0x\u00a0{splash.HEIGHT} pixels: "
                "another size is scaled to fit, and colour or grey is dithered."
            )
        elif fw.splash_format == splash.RUNS:
            note = (
                "Firmware before 0.904 stores the image in another format, so "
                "here it can be exported but not changed."
            )
        else:
            note = (
                f"Where firmware {fw.version} keeps its power-off image isn't "
                "known, so it can't be shown or changed."
            )
        self.splash_note.configure(text=note)
        can_choose = fw.can_set_splash and not self.read_only
        self.choose_splash_button.configure(
            state="normal" if can_choose else "disabled"
        )
        self.export_splash_button.configure(
            state="normal" if pixels is not None else "disabled"
        )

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
            lines.append(  # worded like the page clash (#111)
                f"{_join([names[i] for i in indexes])} "
                f"{'both' if len(indexes) == 2 else 'all'} use XROM {xrom:02d}: "
                "only one of them can be plugged in at a time."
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
        self.load_button.configure(state="disabled" if self.read_only else "normal")
        any_filled = bool(self.group_members_all())
        self.empty_all_button.configure(
            state="normal" if any_filled and not self.read_only else "disabled"
        )
        filled = user and not slot.empty
        self.empty_button.configure(
            state="normal" if editable and filled else "disabled"
        )
        self.edit_button.configure(
            state="normal" if editable and filled else "disabled"
        )

    # -- Changing -----------------------------------------------------------------

    def _changed(self):
        self.render()

    def group_members(self, module_group):
        return [
            s
            for s in self.firmware.slots
            if s.index in USER_SLOTS and not s.empty and s.module_group == module_group
        ]

    def load_module(self, mod_path=None):
        """Load Module... (#100): every page of a .mod file, in empty user
        slots, placed by the file's own page fields on the first free
        pages from 8 up. When no free pages fit, the dialog starts from
        pages other modules use, says so, and the user picks."""
        if self.read_only:
            return None
        mod_path = mod_path or filedialog.askopenfilename(
            parent=self, title="Choose a Module File", filetypes=MOD_TYPES
        )
        if not mod_path:
            return None
        note = ""
        try:
            module = load_mod_file(mod_path)
            try:
                placements = place_module(module, self.firmware)
            except FirmwareError as e:
                placements = place_module(module, self.firmware, free_only=False)
                logger.info("%s placed over other modules: %s", mod_path, e)
                note = (
                    f"{e} These pages are shared with other modules: change "
                    "them, or load it anyway and only one can be plugged in "
                    "at a time."
                )
        except (OSError, FirmwareError) as e:
            logger.error("Could not load module %s: %s", mod_path, e)
            messagebox.showerror("Could Not Load Module", str(e), parent=self)
            return None
        empty = [
            s.index for s in self.firmware.slots if s.index in USER_SLOTS and s.empty
        ]

        def apply(chosen):
            apply_placements(self.firmware, chosen)
            logger.info(
                "Module %s loaded: %s",
                mod_path,
                [(p.slot, p.slot_values()) for p in chosen],
            )

        dialog = ModuleDialog(
            self, module, Path(mod_path).name, placements, apply, empty, note
        )
        self.wait_window(dialog)
        self._changed()
        return dialog.applied

    def edit_slot(self):
        """Edit Placement... (#98): changes a filled slot's page, bank, bank
        group, module group or name, keeping its ROM, so a module can be
        moved without loading its ROM file again."""
        slot = self._selected_slot()
        if slot is None or slot.empty or slot.index not in USER_SLOTS or self.read_only:
            return None
        words = self.firmware.rom_words(slot.index)
        initial = {
            "page": slot.page,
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

    def empty_all(self):
        """Empty All Modules... (#100): every user slot, leaving only the
        HP-41CX's own ROMs, to load modules into from the start."""
        filled = self.group_members_all()
        if not filled or self.read_only:
            return False
        question = (
            f"Empty all {len(filled)} filled user slots?\n\n"
            "Only the HP-41CX's own ROMs stay in the firmware. Nothing is "
            "written until you save."
        )
        if not ask_yes_no(self, "Empty All Modules", question):
            return False
        self.firmware.clear_user_slots()
        logger.info("Firmware user slots emptied: %s", [s.index for s in filled])
        self._changed()
        return True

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

    def choose_splash(self, path=None):
        """Choose Image... (#102): makes a picture file the power-off
        image. Returns the file chosen, or None."""
        if self.read_only or not self.firmware.can_set_splash:
            return None
        path = path or filedialog.askopenfilename(
            parent=self, title="Choose a Power-Off Image", filetypes=PICTURE_TYPES
        )
        if not path:
            return None
        try:
            self.firmware.set_splash(splash.load_image(path))
        except (OSError, splash.SplashError, FirmwareError) as e:
            logger.error("Power-off image not set from %s: %s", path, e)
            messagebox.showerror("Could Not Use Picture", str(e), parent=self)
            return None
        logger.info("Power-off image set from %s", path)
        self._changed()
        return path

    def export_splash(self, path=None):
        """Export Image... (#102): saves the power-off image as a 1-bit
        PNG or BMP, by the name's extension. Returns the path, or None."""
        pixels = self.firmware.splash
        if pixels is None:
            return None
        path = path or _ask_save_path(
            self,
            title="Export Power-Off Image",
            stem=f"{self.path.stem}-power-off",
            extension=".png",
            filetypes=EXPORT_TYPES,
        )
        if not path:
            return None
        try:
            splash.to_image(pixels).save(path)
        except (OSError, ValueError) as e:
            logger.error("Could not export the power-off image to %s: %s", path, e)
            messagebox.showerror("Could Not Export", str(e), parent=self)
            return None
        logger.info("Power-off image exported to %s", path)
        return path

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
