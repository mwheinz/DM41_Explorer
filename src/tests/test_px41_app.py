"""Tests for PX41_Explorer's main window (gui/px41/app.py, #93): the shared
window in its one mode, PX-41CX, with its own name, log and preferences
file, and none of DM41_Explorer's serial console.

One PX41ExplorerApp is shared by the module, as in test_app.py, since each
Tk root a process builds makes the next one slower. Requires a display
(Xvfb in CI).
"""

import json
from pathlib import Path
from unittest import mock

import pytest

pytest.importorskip("customtkinter")

import customtkinter as ctk

from config import ProjectConfig, PX41Config
from memory import PX41CX, DeviceMode, Memory
from gui.px41.app import PX41ExplorerApp

DATA_DIR = Path(__file__).parent / "data"


def _write_prefs(path, **prefs):
    path.write_text(json.dumps({"log_directory": str(path.parent / "logs"), **prefs}))


@pytest.fixture(autouse=True)
def no_unexpected_questions(monkeypatch):
    """PX41_Explorer has one mode, so opening a file never asks to switch.
    A real dialog would hang the run, so any question fails the test."""
    monkeypatch.setattr(
        "gui.common.device_mode.ask_yes_no",
        mock.Mock(side_effect=AssertionError("unexpected ask_yes_no() question")),
    )


@pytest.fixture(scope="module")
def _shared_app(tmp_path_factory):
    folder = tmp_path_factory.mktemp("prefs")
    px41_prefs = folder / ".px41_test_prefs.json"
    _write_prefs(px41_prefs)
    # DM41_Explorer's file too, so a mix-up between the two would write to
    # the test folder, never to the real home folder.
    dm41_prefs = folder / ".dm41_test_prefs.json"
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(PX41Config, "PREFS_FILE", px41_prefs)
        patch.setattr(ProjectConfig, "PREFS_FILE", dm41_prefs)
        instance = PX41ExplorerApp()
        instance.test_prefs = (px41_prefs, dm41_prefs)
        yield instance
        instance.destroy()


@pytest.fixture
def app(_shared_app):
    """The app, with an empty buffer and no dialogs open."""
    dialog = getattr(_shared_app, "_preferences_dialog", None)
    if dialog is not None and dialog.winfo_exists():
        dialog.destroy()
    _shared_app.replace_memory(Memory(profile=_shared_app.profile))
    return _shared_app


def _all_widgets(widget):
    for child in widget.winfo_children():
        yield child
        yield from _all_widgets(child)


# -- What the app is -----------------------------------------------------------


def test_it_names_itself_px41_explorer(app):
    assert app.title() == "PX41_Explorer"
    with mock.patch("gui.common.main_window.messagebox.showinfo") as info:
        app.show_about()
    title, text = info.call_args.args
    assert title == "About PX41_Explorer"
    assert "PX-41CX memory states" in text


def test_it_logs_to_its_own_file(app):
    assert app.LOG_BASENAME == "px41_explorer"


def test_it_keeps_its_own_preferences_file(app):
    px41_prefs, dm41_prefs = app.test_prefs
    assert isinstance(app.config_store, PX41Config)
    assert app.config_store.PREFS_FILE == px41_prefs
    app.persist_config("a test")
    assert json.loads(px41_prefs.read_text())["mode"] == "PX-41CX"
    assert not dm41_prefs.exists(), "DM41_Explorer's file is left alone"


def test_it_works_in_px41cx_mode(app):
    assert app.mode is DeviceMode.PX41CX
    assert app.profile is PX41CX
    assert app.memory.profile is PX41CX
    assert not app.mode_is_temporary


# -- What it doesn't have: the DM41L serial console -------------------------


def test_it_has_no_connect_menu(app):
    menubar = app.nametowidget(app.cget("menu"))
    labels = [
        menubar.entrycget(i, "label")
        for i in range(menubar.index("end") + 1)
        if menubar.type(i) == "cascade"
    ]
    assert "Connect" not in labels
    assert "File" in labels
    assert not hasattr(app, "connection")


def test_its_status_bar_has_no_idle_connection_text(app):
    assert app.idle_status() == ""


def test_its_preferences_have_no_connection_tab_or_mode_selector(app):
    dialog = app.show_preferences()
    try:
        assert app.preference_pages() == []
        labels = [
            w.cget("text") for w in _all_widgets(dialog) if isinstance(w, ctk.CTkLabel)
        ]
        assert "Calculator model:" not in labels
        assert "Default serial port:" not in labels
        assert dialog.requested_mode is DeviceMode.PX41CX
    finally:
        dialog.destroy()


def test_keyboard_shortcuts_have_no_connect_section(app):
    assert app.device_shortcut_sections() == []


# -- Opening and saving --------------------------------------------------------


@pytest.mark.parametrize(
    "state", ["px41cx_GTO.px41", "px41cx_SIZE300.px41", "dm41x_xrom_keys.d41"]
)
def test_it_opens_dumps_and_dm41_states_without_asking(app, state):
    """A DM41 header doesn't say which DM41 saved it, and a PX-41CX has the
    DM41X's memory map, so nothing needs another mode. (A question fails
    the test: see no_unexpected_questions.)"""
    app.state_files.load(str(DATA_DIR / state))
    assert app.mode is DeviceMode.PX41CX
    assert app.memory.profile is PX41CX
    assert app.memory_source == DATA_DIR / state


def test_save_as_of_a_new_buffer_offers_px41(app):
    with mock.patch(
        "gui.common.state_files.filedialog.asksaveasfilename", return_value=""
    ) as ask:
        app.state_files.save_as()
    assert ask.call_args.kwargs["defaultextension"] == ".px41"


@pytest.mark.parametrize(
    "source, target, header",
    [
        # A PX-41CX dump named .d41 is written as a DM41 state...
        ("px41cx_GTO.px41", "copy.d41", "DM41"),
        # ...and any other extension gets the PX-41CX's own layout.
        (None, "notes.txt", "PX41"),
        ("dm41x_xrom_keys.d41", "notes.txt", "PX41"),
    ],
)
def test_the_extension_saved_to_decides_the_layout(
    app, tmp_path, source, target, header
):
    if source:
        app.state_files.load(str(DATA_DIR / source))
    loaded = Memory.from_string(app.memory.to_string(), profile=app.profile)

    path = tmp_path / target
    with (
        mock.patch(
            "gui.common.state_files.filedialog.asksaveasfilename",
            return_value=str(path),
        ),
        mock.patch("gui.common.main_window.messagebox.showinfo"),
    ):
        app.state_files.save_as()
    written = path.read_text()

    assert written.splitlines()[0] == header
    assert written.endswith("\nEOF\n") is (header == "PX41")
    # Only the layout changed: the registers are the ones loaded.
    saved = Memory.from_string(written, profile=app.profile)
    for addr in set(saved._core_memory) | set(loaded._core_memory):
        assert saved.get_register(addr) == loaded.get_register(addr), hex(addr)
