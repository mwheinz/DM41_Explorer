"""Tests for PX41_Explorer's Firmware window (gui/px41/firmware_window.py,
#97) and its slot dialog, on synthetic firmware images (tests/px41_images.py;
real ones are copyrighted). Requires a display (Xvfb in CI).
"""

import json
from pathlib import Path
from unittest import mock

import pytest

pytest.importorskip("customtkinter")

from config import ProjectConfig, PX41Config
from gui.px41 import firmware_window
from gui.px41.app import PX41ExplorerApp
from gui.px41.firmware_menu import OPEN_LABEL
from gui.px41.firmware_slot_dialog import SlotDialog
from px41 import Firmware
from px41 import firmware as fw
from gui.px41.module_dialog import ModuleDialog
from px41.mod_file import LOWER, UPPER, place_module, read_mod_file
from px41.splash import load_image
from tests.px41_images import image, mod_file


@pytest.fixture(scope="module")
def _shared_app(tmp_path_factory):
    folder = tmp_path_factory.mktemp("prefs")
    px41_prefs = folder / ".px41_test_prefs.json"
    px41_prefs.write_text(json.dumps({"log_directory": str(folder / "logs")}))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(PX41Config, "PREFS_FILE", px41_prefs)
        patch.setattr(ProjectConfig, "PREFS_FILE", folder / ".dm41_test_prefs.json")
        instance = PX41ExplorerApp()
        yield instance
        instance.destroy()


@pytest.fixture
def app(_shared_app):
    yield _shared_app
    for window in list(_shared_app.firmware.windows):
        window.destroy()
    _shared_app.firmware.windows.clear()
    # Lets Tk finish the closes. Without it each window opened after them
    # was slower, and the file's tests went from 0.4 s to almost 4 s each.
    _shared_app.update()


@pytest.fixture
def ask(monkeypatch):
    """The window's yes/no questions, answered yes unless a test says no."""
    answer = mock.Mock(return_value=True)
    monkeypatch.setattr(firmware_window, "ask_yes_no", answer)
    return answer


def _save(firmware, path):
    firmware.save(path)
    return path


def _open(app, tmp_path, firmware=None, name="stock.hex"):
    path = _save(firmware or image(), tmp_path / name)
    window = app.firmware.open(path)
    app.update_idletasks()
    return window


def _select(window, index):
    window.tree.selection_set(str(index))
    window._on_select()


def _row(window, index):
    return window.tree.item(str(index), "values")


# -- Opening ----------------------------------------------------------------------


def test_the_firmware_menu_opens_images(app):
    menubar = app.firmware_menu.menu.master
    # Linux and Windows menubars start with a tear-off entry, which has no
    # label.
    labels = [
        menubar.entrycget(i, "label")
        for i in range(menubar.index("end") + 1)
        if menubar.type(i) == "cascade"
    ]
    assert "Firmware" in labels
    menu = app.firmware_menu.menu
    assert menu.entrycget(0, "label") == OPEN_LABEL


def test_an_image_opens_in_a_window(app, tmp_path):
    window = _open(app, tmp_path)
    assert window.title() == "stock.hex - Firmware"
    details = window._details.cget("text")
    assert "Firmware 0.905" in details and "English dates" in details
    assert len(window.tree.get_children()) == 18
    assert not window.read_only


def test_the_slot_list_gives_way_before_the_buttons(app, tmp_path):
    """#98: a long list of clashes squeezed the buttons at the bottom off
    the window. Tk's packer squeezes what is packed last, so the slot list
    is packed last, with everything under it packed from the bottom."""
    window = _open(app, tmp_path)
    slaves = window.pack_slaves()
    assert slaves[-1] is window._tree_frame
    assert window.save_button.master in slaves
    assert window.save_button.master.pack_info()["side"] == "bottom"
    assert window.clashes.pack_info()["side"] == "bottom"


def test_opening_an_image_twice_raises_its_window(app, tmp_path):
    window = _open(app, tmp_path)
    assert app.firmware.open(tmp_path / "stock.hex") is window
    assert app.firmware.windows == [window]


def test_a_file_that_is_not_firmware_is_refused(app, tmp_path):
    path = tmp_path / "notes.hex"
    path.write_text(":00000001FF\n")
    with mock.patch("gui.px41.firmware_menu.messagebox.showerror") as error:
        assert app.firmware.open(path) is None
    assert "doesn't look like PX-41CX firmware" in error.call_args.args[1]
    assert app.firmware.windows == []


def test_a_damaged_image_opens_read_only(app, tmp_path):
    damaged = image()
    damaged.data[fw.SLOT_TABLE + 4 * 17] = 0x4E
    window = _open(app, tmp_path, damaged)
    assert window.read_only
    assert "Slot 17 isn't a valid table entry." in window._problems.cget("text")
    assert window.save_button.cget("state") == "disabled"
    _select(window, 9)
    assert window.load_button.cget("state") == "disabled"
    assert window.empty_button.cget("state") == "disabled"
    assert window.empty_all_button.cget("state") == "disabled"
    assert all(e.cget("state") == "disabled" for e in window.info_entries)


# -- The slots --------------------------------------------------------------------


def test_modules_are_named_from_the_xrom_libraries(app, tmp_path):
    window = _open(app, tmp_path)
    assert _row(window, 0)[6] == "HP-41CX"
    assert _row(window, 9)[5:] == ("Math1D", "Math Pac (XROM 01)")
    assert _row(window, 8)[6] == "Bank 2 of module group 1"
    # ZENROM has no library; Standard shares its XROM number.
    assert _row(window, 12)[6] == "XROM 05, 13 functions, no library"
    assert _row(window, 16)[6].endswith("(XROM 05)")
    assert _row(window, 10)[1:] == ("", "", "", "", "EMPTY", "")


def test_clashes_are_explained(app, tmp_path):
    text = _open(app, tmp_path).clashes.cget("text")
    assert "Math1D and Circui both use page A: only one of them" in text
    assert "Zenrom and Standa both use XROM 05: only one of them" in text


@pytest.mark.parametrize(
    "index, state",
    [
        (None, "disabled"),
        (3, "disabled"),  # an HP-41CX ROM
        (9, "normal"),
        (10, "disabled"),  # empty
    ],
)
def test_slot_buttons_follow_the_selection(app, tmp_path, index, state):
    window = _open(app, tmp_path)
    if index is not None:
        _select(window, index)
    assert window.empty_button.cget("state") == state
    assert window.edit_button.cget("state") == state
    assert window.load_button.cget("state") == "normal"
    assert window.empty_all_button.cget("state") == "normal"


def test_there_is_no_rom_file_import_or_export(app, tmp_path):
    """#100: .ROM files are gone from the window; MOD files say how a
    module's pages belong together."""
    window = _open(app, tmp_path)
    assert not hasattr(window, "replace_slot")
    assert not hasattr(window, "export_slot")


def test_save_dialogs_never_double_the_extension(app, tmp_path, monkeypatch, ask):
    """#98: Tk 9's macOS panel saved "PPCL R.rom.rom" and "x.hex.hex" when
    the name offered already had its extension."""
    window = _open(app, tmp_path)
    asked = []

    def fake_save(**options):
        asked.append(options)
        name = options["initialfile"] + options["defaultextension"] * 2
        return str(tmp_path / name)

    monkeypatch.setattr(firmware_window.filedialog, "asksaveasfilename", fake_save)
    window.info_vars[1].set("Owner: someone")
    saved = window.save_as()
    assert asked[0]["initialfile"] == "stock-custom", "offered without .hex"
    assert Path(saved).name == "stock-custom.hex"


def test_the_slot_dialog_offers_every_page_but_the_hp41cx_s(app):
    """#100: 4, 6 and 7 are offered again, so they can be tried."""
    from gui.px41.firmware_slot_dialog import PAGES

    assert PAGES == ["4", "6", "7", "8", "9", "A", "B", "C", "D", "E", "F"]


def test_edit_placement_keeps_the_rom(app, tmp_path, monkeypatch):
    """#98: a slot's page, bank and groups can change without loading its
    ROM again."""
    window = _open(app, tmp_path)
    words = window.firmware.rom_words(9)
    seen = {}

    def fake_dialog(master, slot, about, initial, group_members, apply, action):
        seen.update(initial=initial, about=about, action=action)
        apply({**initial, "page": 0xC})
        return mock.Mock(values=initial)

    monkeypatch.setattr(firmware_window, "SlotDialog", fake_dialog)
    monkeypatch.setattr(window, "wait_window", lambda dialog: None)
    _select(window, 9)
    assert window.edit_button.cget("state") == "normal"
    window.edit_slot()
    assert seen["initial"]["page"] == 0xA and seen["initial"]["module_group"] == 2
    assert "Its ROM stays" in seen["about"] and seen["action"] == "Move"
    assert window.firmware.slot(9).page == 0xC
    assert window.firmware.rom_words(9) == words
    assert window.modified


def test_edit_placement_needs_a_filled_user_slot(app, tmp_path):
    window = _open(app, tmp_path)
    _select(window, 10)  # empty
    assert window.edit_button.cget("state") == "disabled"
    _select(window, 0)  # the HP-41CX's own
    assert window.edit_button.cget("state") == "disabled"


def test_empty_a_whole_module(app, tmp_path, ask):
    """Advantage is three slots in module group 1 (#87, 7.5)."""
    window = _open(app, tmp_path)
    _select(window, 7)
    assert window.empty_module()
    assert "Slot 6: AdvL1" in ask.call_args.args[2]
    assert [window.firmware.slot(i).empty for i in (6, 7, 8)] == [True] * 3
    assert not window.firmware.slot(9).empty


def test_emptying_can_be_declined(app, tmp_path, ask):
    ask.return_value = False
    window = _open(app, tmp_path)
    _select(window, 7)
    assert not window.empty_module()
    assert not window.modified


def test_empty_all_modules(app, tmp_path, ask):
    window = _open(app, tmp_path)
    assert window.empty_all()
    assert "Empty all 7 filled user slots?" in ask.call_args.args[2]
    assert all(s.empty for s in window.firmware.slots[6:])
    assert not any(s.empty for s in window.firmware.slots[:6])
    assert window.modified
    assert window.empty_all_button.cget("state") == "disabled"


def test_emptying_all_can_be_declined(app, tmp_path, ask):
    ask.return_value = False
    window = _open(app, tmp_path)
    assert not window.empty_all()
    assert not window.modified


# -- The slot dialog --------------------------------------------------------------


def _dialog(app, apply, module_group=2):
    firmware = image()
    initial = {
        "page": 0xA,
        "bank": 1,
        "bank_group": 0,
        "module_group": module_group,
        "name": "Math1D",
    }
    members = lambda g: [s for s in firmware.slots if s.module_group == g]  # noqa: E731
    return SlotDialog(app, firmware.slot(9), "about", initial, members, apply)


def test_the_slot_dialog_warns_when_a_module_moves_to_page_4(app):
    dialog = _dialog(app, apply=mock.Mock())
    try:
        assert dialog._page_warning.cget("text") == ""
        dialog.page.set("4")
        assert dialog._page_warning.cget("text").startswith("Math1D on page 4")
    finally:
        dialog.destroy()


def test_the_slot_dialog_does_not_warn_for_a_module_already_on_page_4(app):
    firmware = image()
    initial = {
        "page": 4,
        "bank": 1,
        "bank_group": 0,
        "module_group": 9,
        "name": "LIBRAR",
    }
    dialog = SlotDialog(
        app, firmware.slot(10), "about", initial, lambda g: [], mock.Mock()
    )
    try:
        assert dialog._page_warning.cget("text") == ""
    finally:
        dialog.destroy()


def test_the_slot_dialog_names_the_rest_of_the_module(app):
    dialog = _dialog(app, apply=mock.Mock(), module_group=1)
    try:
        note = dialog._group_note.cget("text")
        assert "slot 6 (AdvL1), slot 7 (AdvU1), slot 8 (AdvU2)" in note
        dialog.module_group.set("2")
        assert "holds no other slot" in dialog._group_note.cget("text")
    finally:
        dialog.destroy()


def test_the_slot_dialog_applies_what_was_chosen(app):
    apply = mock.Mock()
    dialog = _dialog(app, apply)
    dialog.page.set("C")
    dialog.name.set("Fin")
    dialog._on_replace()
    assert apply.call_args.args[0] == {
        "page": 0xC,
        "bank": 1,
        "bank_group": 0,
        "module_group": 2,
        "name": "Fin",
    }
    assert not dialog.winfo_exists()


def test_the_slot_dialog_shows_a_refusal_and_stays_open(app):
    from px41 import FirmwareError

    dialog = _dialog(app, apply=mock.Mock(side_effect=FirmwareError("No room.")))
    try:
        dialog._on_replace()
        assert dialog._error.cget("text") == "No room."
        dialog.bank_group.set("x")
        dialog._on_replace()
        assert "whole numbers" in dialog._error.cget("text")
        assert dialog.winfo_exists()
    finally:
        dialog.destroy()


# -- MOD files (#100) -------------------------------------------------------------

TWO_PAGES = [("NavL-1B", LOWER, 1, 1, 0, None), ("NavU-1B", UPPER, 1, 1, 0, None)]


def _mod(tmp_path, pages, name="navigation.mod", **kwargs):
    path = tmp_path / name
    path.write_bytes(mod_file("Navigation Pac", pages, **kwargs))
    return path


def test_load_module_places_every_page(app, tmp_path, monkeypatch):
    window = _open(app, tmp_path)
    seen = {}

    def fake_dialog(master, module, file_name, placements, apply, slots, note):
        seen.update(
            title=module.title,
            file_name=file_name,
            placements=placements,
            slots=slots,
            note=note,
        )
        apply(placements)
        return mock.Mock(applied=placements)

    monkeypatch.setattr(firmware_window, "ModuleDialog", fake_dialog)
    monkeypatch.setattr(window, "wait_window", lambda dialog: None)
    window.load_module(_mod(tmp_path, TWO_PAGES))

    assert (seen["title"], seen["file_name"]) == ("Navigation Pac", "navigation.mod")
    assert [(p.slot, p.page) for p in seen["placements"]] == [(10, 0xE), (11, 0xF)]
    assert seen["slots"] == [10, 11, 13, 14, 17] and seen["note"] == ""
    assert [_row(window, i)[1] for i in (10, 11)] == ["E", "F"]
    assert window.firmware.slot(10).module_group == 3
    assert window.modified


def test_a_module_with_no_free_pages_still_opens_the_dialog(app, tmp_path, monkeypatch):
    """#100: the user picks the pages, rather than being refused."""
    window = _open(app, tmp_path)
    three = [(str(n), 0x6F, 1, 1, 0, None) for n in range(3)]  # in order
    seen = {}

    def fake_dialog(master, module, file_name, placements, apply, slots, note):
        seen.update(placements=placements, note=note)
        return mock.Mock(applied=None)

    monkeypatch.setattr(firmware_window, "ModuleDialog", fake_dialog)
    monkeypatch.setattr(window, "wait_window", lambda dialog: None)
    assert window.load_module(_mod(tmp_path, three)) is None
    assert [p.page for p in seen["placements"]] == [0xC, 0xD, 0xE]
    assert "3 free pages in a row" in seen["note"]
    assert not window.modified


def test_a_module_the_px41cx_cannot_hold_is_refused(app, tmp_path):
    window = _open(app, tmp_path)
    printer = _mod(tmp_path, [("P", 6, 0, 1, 0, None)], "printer.mod", hardware=1)
    with mock.patch("gui.px41.firmware_window.messagebox.showerror") as error:
        assert window.load_module(printer) is None
    assert "printer" in error.call_args.args[1]
    assert not window.modified


def _module_dialog(app, tmp_path, apply, note=""):
    firmware = image()
    module = read_mod_file(mod_file("Navigation Pac", TWO_PAGES))
    placements = place_module(module, firmware)
    slots = [10, 11, 13, 14, 17]
    return ModuleDialog(app, module, "navigation.mod", placements, apply, slots, note)


def test_the_module_dialog_loads_what_was_chosen(app, tmp_path):
    """#100: every field can be changed, page 6 included."""
    apply = mock.Mock()
    dialog = _module_dialog(app, tmp_path, apply)
    assert [v["page"].get() for v in dialog.rows] == ["E", "F"]
    first = dialog.rows[0]
    first["slot"].set("13")
    first["page"].set("6")
    first["bank"].set("2")
    first["bank_group"].set("4")
    first["module_group"].set("9")
    first["name"].set("Nav")
    dialog._on_load()
    chosen = apply.call_args.args[0]
    assert (chosen[0].slot, chosen[0].page, chosen[0].bank) == (13, 0x6, 2)
    assert (chosen[0].bank_group, chosen[0].module_group, chosen[0].name) == (
        4,
        9,
        "Nav",
    )
    assert (chosen[1].slot, chosen[1].page) == (11, 0xF)
    assert not dialog.winfo_exists()


def test_the_module_dialog_warns_about_page_4(app, tmp_path):
    """#100: Math on page 4 never showed up in CAT 2."""
    dialog = _module_dialog(app, tmp_path, mock.Mock())
    try:
        assert dialog._page_warning.cget("text") == ""
        dialog.rows[1]["page"].set("4")
        assert dialog._page_warning.cget("text").startswith("NavU1B on page 4")
        dialog.rows[1]["page"].set("6")
        assert dialog._page_warning.cget("text") == ""
    finally:
        dialog.destroy()


def test_a_page_written_for_page_4_gets_no_warning(app, tmp_path):
    firmware = image()
    firmware.clear_user_slots()
    module = read_mod_file(mod_file("OS4", [("OS4", 4, 0, 1, 1, None)]))
    placements = place_module(module, firmware)
    dialog = ModuleDialog(app, module, "os4.mod", placements, mock.Mock(), [6])
    try:
        assert dialog.rows[0]["page"].get() == "4"
        assert dialog._page_warning.cget("text") == ""
    finally:
        dialog.destroy()


def test_the_module_dialog_explains_a_bad_group(app, tmp_path):
    dialog = _module_dialog(app, tmp_path, mock.Mock(), note="Shared pages.")
    try:
        assert dialog._note.cget("text") == "Shared pages."
        dialog.rows[0]["bank_group"].set("x")
        dialog._on_load()
        assert "whole numbers" in dialog._error.cget("text")
        assert dialog.winfo_exists()
    finally:
        dialog.destroy()


def test_the_module_dialog_shows_a_refusal_and_stays_open(app, tmp_path):
    from px41 import FirmwareError

    dialog = _module_dialog(app, tmp_path, mock.Mock(side_effect=FirmwareError("No.")))
    try:
        dialog._on_load()
        assert dialog._error.cget("text") == "No."
        assert dialog.applied is None and dialog.winfo_exists()
    finally:
        dialog.destroy()


# -- Info lines and language ------------------------------------------------------


def test_info_lines_edit_the_image(app, tmp_path):
    window = _open(app, tmp_path)
    # Lines 1 and 4 are the box border, shown as Unicode box characters.
    assert window.info_vars[0].get() == "┌" + "─" * 29 + "┐"
    assert window.info_vars[3].get() == "└" + "─" * 29 + "┘"
    assert window.info_vars[1].get() == "| Built by: Me!".ljust(30) + "|"
    assert "An empty line is written blank" in window.info_note.cget("text")
    window.info_vars[1].set("Owner: someone")
    assert window.firmware.info_lines[1] == b"Owner: someone".ljust(31)
    assert window.firmware.info_lines[0].startswith(b"\x1a"), "border kept"
    assert window.modified


def test_an_empty_info_line_is_saved_blank(app, tmp_path, ask):
    """#98: an empty field means a blank line, not the image's old one."""
    window = _open(app, tmp_path)
    window.info_vars[2].set("")
    path = window.save_as(tmp_path / "blank.hex")
    saved = Firmware.from_file(path)
    assert saved.info_lines[2] == b" " * 31
    assert saved.info_lines[0].startswith(b"\x1a"), "a line left alone is kept"


def test_an_info_line_shown_empty_but_holding_text_is_blanked(app, tmp_path, ask):
    window = _open(app, tmp_path)
    window._unshown_lines = []
    # A field emptied without the change reaching the image (as for a line
    # never typed in that shows nothing).
    window.info_vars[1].trace_remove("write", window.info_vars[1].trace_info()[0][1])
    window.info_vars[1].set("")
    path = window.save_as(tmp_path / "blank.hex")
    assert Firmware.from_file(path).info_lines[1] == b" " * 31
    assert "Info line 2" in ask.call_args.args[2]


def test_the_border_can_be_typed_back(app, tmp_path):
    window = _open(app, tmp_path)
    window.info_vars[0].set("┌" + "─" * 29 + "┐")
    assert window.firmware.info_lines[0] == b"\x1a" + b"\x1b" * 29 + b"\x19"


def test_a_bad_info_line_is_explained_not_applied(app, tmp_path):
    window = _open(app, tmp_path)
    window.info_vars[1].set("café")
    assert "plain characters" in window.info_note.cget("text")
    assert not window.modified


def test_info_lines_of_an_unknown_version_are_disabled(app, tmp_path):
    window = _open(app, tmp_path, image(version="0.999"))
    assert all(e.cget("state") == "disabled" for e in window.info_entries)
    assert "can't be changed" in window.info_note.cget("text")


def test_the_date_language(app, tmp_path):
    window = _open(app, tmp_path)
    assert window.language.get() == "English"
    assert window.language_menu.cget("state") == "normal"
    window._on_language("German")
    assert window.firmware.language == "German"
    assert window.modified


def test_old_firmware_cannot_change_its_language(app, tmp_path):
    window = _open(app, tmp_path, image(version="0.902", language=None))
    assert window.language_menu.cget("state") == "disabled"
    assert "before 0.903" in window.language_note.cget("text")


# -- Power-off image (#102) ---------------------------------------------------------


def _picture_file(tmp_path, name="picture.png", size=(250, 122)):
    from PIL import Image, ImageDraw

    picture = Image.new("L", size, 255)
    ImageDraw.Draw(picture).rectangle((10, 10, 60, 40), fill=0)
    picture.save(tmp_path / name)
    return tmp_path / name


def test_the_power_off_image_is_shown(app, tmp_path):
    window = _open(app, tmp_path)
    assert window._splash_image is not None
    assert window.choose_splash_button.cget("state") == "normal"
    assert window.export_splash_button.cget("state") == "normal"
    assert "turned off" in window.splash_note.cget("text")


def test_choosing_a_picture_sets_the_power_off_image(app, tmp_path, ask):
    window = _open(app, tmp_path)
    assert window.choose_splash(_picture_file(tmp_path))
    pixels = window.firmware.splash
    assert pixels[20 * 250 + 20] == 1 and pixels[100 * 250 + 200] == 0
    assert window.modified
    window.save_as(tmp_path / "mine.hex")
    assert "Power-off image" in ask.call_args.args[2]
    assert Firmware.from_file(tmp_path / "mine.hex").splash == pixels


def test_a_file_that_is_not_a_picture_is_explained(app, tmp_path):
    window = _open(app, tmp_path)
    path = tmp_path / "notes.png"
    path.write_text("not a picture")
    with mock.patch("gui.px41.firmware_window.messagebox.showerror") as error:
        assert window.choose_splash(path) is None
    assert "isn't a picture" in error.call_args.args[1]
    assert not window.modified


def test_the_power_off_image_is_exported(app, tmp_path):
    window = _open(app, tmp_path)
    window.choose_splash(_picture_file(tmp_path, size=(500, 244)))
    for name in ("out.png", "out.bmp"):
        assert window.export_splash(tmp_path / name) == tmp_path / name
        assert load_image(tmp_path / name) == window.firmware.splash


def test_old_firmware_cannot_change_its_power_off_image(app, tmp_path):
    window = _open(app, tmp_path, image(version="0.902", language=None))
    assert window.choose_splash_button.cget("state") == "disabled"
    assert "before 0.904" in window.splash_note.cget("text")
    assert window.choose_splash(_picture_file(tmp_path)) is None


def test_an_unknown_version_shows_no_power_off_image(app, tmp_path):
    window = _open(app, tmp_path, image(version="0.999"))
    assert window._splash_image is None
    assert window.export_splash_button.cget("state") == "disabled"
    assert window.export_splash(tmp_path / "out.png") is None


# -- Saving and closing -----------------------------------------------------------


def test_save_as_lists_the_changes_and_writes_a_new_file(app, tmp_path, ask):
    window = _open(app, tmp_path)
    window.info_vars[1].set("Owner: someone")
    window._on_language("German")
    target = window.save_as(tmp_path / "mine.hex")
    question = ask.call_args.args[2]
    assert "Info line 2" in question and "Date language" in question
    assert target == (tmp_path / "mine.hex").resolve()
    saved = Firmware.from_file(target)
    assert saved.language == "German"
    assert window.firmware.differences(saved) == []
    assert not window.modified
    assert window.title() == "mine.hex - Firmware"
    assert Firmware.from_file(tmp_path / "stock.hex").language == "English"


def test_save_as_never_overwrites_the_image_opened(app, tmp_path, ask):
    window = _open(app, tmp_path)
    window._on_language("German")
    with mock.patch("gui.px41.firmware_window.messagebox.showerror") as error:
        assert window.save_as(tmp_path / "stock.hex") is None
    assert "stays as the image to go back to" in error.call_args.args[1]
    ask.assert_not_called()
    assert Firmware.from_file(tmp_path / "stock.hex").language == "English"


def test_a_declined_save_writes_nothing(app, tmp_path, ask):
    ask.return_value = False
    window = _open(app, tmp_path)
    window._on_language("German")
    assert window.save_as(tmp_path / "mine.hex") is None
    assert not (tmp_path / "mine.hex").exists()


def test_a_change_outside_the_known_regions_is_not_saved(app, tmp_path, ask):
    window = _open(app, tmp_path)
    window.firmware.data[0x100] ^= 0xFF
    with mock.patch("gui.px41.firmware_window.messagebox.showerror") as error:
        assert window.save_as(tmp_path / "mine.hex") is None
    assert "0x00100" in error.call_args.args[1]
    assert not (tmp_path / "mine.hex").exists()


def test_closing_with_unsaved_changes_asks(app, tmp_path, ask):
    window = _open(app, tmp_path)
    window._on_language("German")
    ask.return_value = False
    assert not window.close()
    assert window.winfo_exists()
    ask.return_value = True
    assert window.close()
    assert app.firmware.windows == []


def test_a_kept_firmware_window_keeps_the_app_open(app, tmp_path, ask):
    window = _open(app, tmp_path)
    window._on_language("German")
    ask.return_value = False
    with mock.patch.object(app, "confirm_discard") as discard:
        app.on_close()
    discard.assert_not_called()
    assert app.winfo_exists() and window.winfo_exists()
