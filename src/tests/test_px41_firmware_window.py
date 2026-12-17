"""Tests for PX41_Explorer's Firmware window (gui/px41/firmware_window.py,
#97) and its slot dialog, on synthetic firmware images (tests/px41_images.py;
real ones are copyrighted). Requires a display (Xvfb in CI).
"""

import json
from unittest import mock

import pytest

pytest.importorskip("customtkinter")

from config import ProjectConfig, PX41Config
from gui.px41 import firmware_window
from gui.px41.app import PX41ExplorerApp
from gui.px41.firmware_menu import OPEN_LABEL
from gui.px41.firmware_slot_dialog import SlotDialog
from px41 import Firmware, rom_file_bytes
from px41 import firmware as fw
from tests.px41_images import image, rom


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
    assert window.replace_button.cget("state") == "disabled"
    assert window.empty_button.cget("state") == "disabled"
    assert window.export_button.cget("state") == "normal"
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
    assert "Zenrom and Standa share XROM 05" in text


@pytest.mark.parametrize(
    "index, replace, empty, export",
    [
        (None, "disabled", "disabled", "disabled"),
        (3, "disabled", "disabled", "disabled"),  # an HP-41CX ROM
        (9, "normal", "normal", "normal"),
        (10, "normal", "disabled", "disabled"),  # empty
    ],
)
def test_slot_buttons_follow_the_selection(
    app, tmp_path, index, replace, empty, export
):
    window = _open(app, tmp_path)
    if index is not None:
        _select(window, index)
    assert window.replace_button.cget("state") == replace
    assert window.empty_button.cget("state") == empty
    assert window.export_button.cget("state") == export


def test_replace_a_slot_from_a_rom_file(app, tmp_path, monkeypatch):
    window = _open(app, tmp_path)
    words = rom(4, 35, seed=5)
    rom_path = tmp_path / "Financ.rom"
    rom_path.write_bytes(rom_file_bytes(words))
    seen = {}

    def fake_dialog(master, slot, about, initial, group_members, apply):
        seen.update(slot=slot.index, about=about, initial=initial)
        apply({**initial, "page": 0xC})
        return mock.Mock(values=initial)

    monkeypatch.setattr(firmware_window, "SlotDialog", fake_dialog)
    monkeypatch.setattr(window, "wait_window", lambda dialog: None)
    _select(window, 10)
    window.replace_slot(rom_path)

    assert seen["about"].startswith("Financ.rom: XROM 04, 35 functions.")
    assert seen["initial"]["name"] == "Financ"
    assert seen["initial"]["module_group"] == 9, "a group of its own"
    assert window.firmware.rom_words(10) == words
    assert _row(window, 10)[1] == "C"
    assert window.modified and window.title().endswith(" * - Firmware")


def test_a_bad_rom_file_is_refused(app, tmp_path):
    window = _open(app, tmp_path)
    bad = tmp_path / "bad.rom"
    bad.write_bytes(b"\x00" * 10)
    _select(window, 10)
    with mock.patch("gui.px41.firmware_window.messagebox.showerror") as error:
        assert window.replace_slot(bad) is None
    assert "8192 bytes" in error.call_args.args[1]
    assert not window.modified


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


def test_export_a_slot_rom(app, tmp_path):
    window = _open(app, tmp_path)
    _select(window, 12)
    path = window.export_slot(tmp_path / "zen.rom")
    assert path.read_bytes() == rom_file_bytes(window.firmware.rom_words(12))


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
