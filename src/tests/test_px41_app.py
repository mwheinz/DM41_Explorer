"""Tests for PX41_Explorer's main window (gui/px41/app.py, #93): the shared
window in its one mode, PX-41CX, with its own name, log and preferences
file, and none of DM41_Explorer's serial console; and its Get State and Send
State over USB (#94), against a fake calculator.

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
from memory import PX41CX, DeviceMode, Memory, Register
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
    for dialog in (
        getattr(_shared_app, "_preferences_dialog", None),
        _shared_app.transfer.dialog,
    ):
        if dialog is not None and dialog.winfo_exists():
            dialog.destroy()
    _shared_app.transfer.dialog = None
    # Lets Tk finish the closes, or later windows open slower and slower
    # (see test_px41_firmware_window.py's app fixture).
    _shared_app.update()
    _shared_app.config_store.serial_port = ""
    _shared_app.replace_memory(Memory(profile=_shared_app.profile))
    _shared_app.set_status("")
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
    assert labels.index("File") < labels.index("Calculator") < labels.index("View")
    assert not hasattr(app, "connection")


def test_its_calculator_menu_gets_and_sends_states_and_sets_the_clock(app):
    menu = app.calculator_menu.menu
    labels = [
        menu.entrycget(i, "label")
        for i in range(menu.index("end") + 1)
        if menu.type(i) == "command"
    ]
    assert labels == [
        "Get State from PX-41CX...",
        "Send State to PX-41CX...",
        "Set Clock...",
    ]


def test_its_status_bar_has_no_idle_connection_text(app):
    assert app.idle_status() == ""


def test_its_preferences_have_its_own_connection_tab_and_no_mode_selector(app):
    dialog = app.show_preferences()
    try:
        labels = [
            w.cget("text") for w in _all_widgets(dialog) if isinstance(w, ctk.CTkLabel)
        ]
        assert "Calculator model:" not in labels
        assert "PX-41CX serial port:" in labels
        assert "Default serial port:" not in labels, "DM41_Explorer's tab"
        assert dialog.requested_mode is DeviceMode.PX41CX
    finally:
        dialog.destroy()


@pytest.mark.parametrize(
    "choice, saved", [("Automatic", ""), ("/dev/fake", "/dev/fake")]
)
def test_the_connection_tab_saves_the_port(app, choice, saved):
    from gui.px41.connection_preferences import ConnectionPreferencesPage

    page = ConnectionPreferencesPage(app.config_store, ports=lambda: ["/dev/fake"])
    frame = ctk.CTkFrame(app)
    try:
        page.build(frame)
        assert page._port_menu.cget("values") == ["Automatic", "/dev/fake"]
        assert page._port_var.get() == "Automatic", "the default"
        page._port_var.set(choice)
        page.save()
        assert app.config_store.serial_port == saved
    finally:
        frame.destroy()


def test_preferences_have_a_backups_tab(app):
    assert [page.title for page in app.preference_pages()] == [
        "Connection",
        "Backups",
    ]


def _backups_page(app, config, opened=None):
    from gui.px41.backup_preferences import BackupPreferencesPage

    page = BackupPreferencesPage(config, open_folder=opened or mock.Mock())
    frame = ctk.CTkFrame(app)
    page.build(frame)
    return page, frame


def test_the_backups_tab_shows_the_defaults(app):
    from config import DEFAULT_BACKUP_FOLDER

    config = PX41Config()  # not saved: page.save() only sets it
    page, frame = _backups_page(app, config)
    try:
        assert page._folder_var.get() == str(DEFAULT_BACKUP_FOLDER)
        assert page._keep_var.get() == "10"
        page.save()
        assert config._prefs["backup_folder"] == "", "the default stays implicit"
        assert config.backups_to_keep == 10
    finally:
        frame.destroy()


def test_the_backups_tab_saves_a_folder_and_keep_all(app, tmp_path):
    config = PX41Config()
    page, frame = _backups_page(app, config)
    try:
        page._folder_var.set(str(tmp_path / "flash backups"))
        page._keep_var.set("All")
        page.save()
        assert config.backup_folder == tmp_path / "flash backups"
        assert config.backups_to_keep == 0
    finally:
        frame.destroy()


def test_a_hand_edited_limit_stays_on_offer(app):
    config = PX41Config()
    config.backups_to_keep = 7
    page, frame = _backups_page(app, config)
    try:
        assert page._keep_var.get() == "7"
        page.save()
        assert config.backups_to_keep == 7
    finally:
        frame.destroy()


def test_open_backup_folder_shows_it(app, tmp_path):
    config = PX41Config()
    config.backup_folder = tmp_path
    opened = mock.Mock()
    page, frame = _backups_page(app, config, opened)
    try:
        page._open()
        opened.assert_called_once_with(tmp_path)
    finally:
        frame.destroy()


def test_open_backup_folder_before_the_first_flash(app, tmp_path):
    config = PX41Config()
    config.backup_folder = tmp_path / "not yet"
    opened = mock.Mock()
    page, frame = _backups_page(app, config, opened)
    try:
        with mock.patch("gui.px41.backup_preferences.messagebox.showinfo") as shown:
            page._open()
        opened.assert_not_called()
        assert "first flash" in shown.call_args.args[1]
    finally:
        frame.destroy()


def test_keyboard_shortcuts_have_a_calculator_section(app):
    [(title, shortcuts)] = app.device_shortcut_sections()
    assert title == "Calculator"
    assert [action for action, _key in shortcuts] == [
        "Get State from PX-41CX",
        "Send State to PX-41CX",
    ]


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
    # The macOS save panel takes its format from the first file type (#94).
    assert ask.call_args.kwargs["filetypes"][0] == ("PX-41CX memory dump", "*.px41")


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


# -- Get State and Send State (#94) --------------------------------------------

from engine.px41_link import Cancelled, PX41LinkError, load_text  # noqa: E402

KNOWN_STATE = DATA_DIR / "px41cx_known_state.px41"


class FakeLink:
    """Stands in for engine.px41_link.PX41Link. `dumps` are what each
    receive_dump() returns in turn (text, or an exception to raise);
    `send_error`, if set, is what send_load() raises. Every call is
    recorded on the class, since the app makes a new link per transfer."""

    dumps = []
    send_error = None
    calls = []

    def __init__(self, port, is_cancelled):
        self.port = port
        self.is_cancelled = is_cancelled

    def receive_dump(self):
        FakeLink.calls.append(("receive_dump", self.port))
        item = FakeLink.dumps.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def send_load(self, text):
        FakeLink.calls.append(("send_load", text))
        if FakeLink.send_error is not None:
            raise FakeLink.send_error


@pytest.fixture
def fake_link(app, monkeypatch):
    FakeLink.dumps = []
    FakeLink.send_error = None
    FakeLink.calls = []
    monkeypatch.setattr(app.transfer, "link_factory", FakeLink)
    return FakeLink


def _wait_for(app, condition, seconds=5.0):
    """Runs the Tk loop until `condition()` holds: the transfer runs on a
    worker thread and reports back through after()."""
    import time

    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        app.update()
        time.sleep(0.01)


def _dump_of(path):
    return Path(path).read_text()


def test_get_state_opens_the_dump_as_a_new_buffer(app, fake_link):
    fake_link.dumps = [_dump_of(KNOWN_STATE)]
    dialog = app.transfer.get_state()
    _wait_for(app, lambda: not dialog.winfo_exists())

    expected = Memory.from_file(KNOWN_STATE, profile=PX41CX)
    assert app.memory.to_string() == expected.to_string()
    assert app.memory_source is None, "a new, unsaved buffer"
    assert app._status_label.cget("text") == "Memory state read from the PX-41CX."
    assert fake_link.calls == [("receive_dump", None)], "Automatic: no port named"


def test_the_dialog_says_which_port_it_uses(app, fake_link):
    """A port chosen in Preferences that isn't the calculator's showed
    nothing in #94's device tests: the dialog just waited."""
    app.config_store.serial_port = "/dev/not-the-calculator"
    fake_link.dumps = [Cancelled("Cancelled.")]
    dialog = app.transfer.get_state()
    assert "on /dev/not-the-calculator" in dialog._status.cget("text")
    _wait_for(app, lambda: not dialog.winfo_exists())


def test_the_send_steps_warn_against_cancelling_load(app):
    from gui.px41.transfer import SEND_STEPS

    assert "MEMORY LOST" in SEND_STEPS


def test_get_state_uses_the_port_from_preferences(app, fake_link):
    app.config_store.serial_port = "/dev/fake"
    fake_link.dumps = [_dump_of(KNOWN_STATE)]
    dialog = app.transfer.get_state()
    _wait_for(app, lambda: not dialog.winfo_exists())
    assert fake_link.calls == [("receive_dump", "/dev/fake")]


def test_a_failed_get_state_says_why_and_leaves_the_buffer(app, fake_link):
    app.state_files.load(str(DATA_DIR / "px41cx_GTO.px41"))
    fake_link.dumps = [PX41LinkError("The dump arrived damaged. DUMP again.")]
    dialog = app.transfer.get_state()
    _wait_for(app, lambda: dialog.error is not None)

    assert dialog.winfo_exists(), "left open, so the message can be read"
    assert dialog.error == "The dump arrived damaged. DUMP again."
    assert app.memory_source == DATA_DIR / "px41cx_GTO.px41"


def test_a_cancelled_get_state_closes_and_leaves_the_buffer(app, fake_link):
    app.state_files.load(str(DATA_DIR / "px41cx_GTO.px41"))
    fake_link.dumps = [Cancelled("Cancelled.")]
    dialog = app.transfer.get_state()
    _wait_for(app, lambda: not dialog.winfo_exists())
    assert app.memory_source == DATA_DIR / "px41cx_GTO.px41"


def test_get_state_asks_before_discarding_changes(app, fake_link):
    app.memory.mark_modified()
    with mock.patch(
        "gui.common.main_window.messagebox.askyesno", return_value=False
    ) as ask:
        assert app.transfer.get_state() is None
    ask.assert_called_once()
    assert fake_link.calls == []


def _send(app, *, verify=True):
    """Send State, answering yes to the warning, then clicks Send."""
    with mock.patch("gui.px41.transfer.ask_yes_no", return_value=True) as ask:
        dialog = app.transfer.send_state()
    ask.assert_called_once()
    if not verify:
        dialog._option_var.set(False)
    dialog._primary.invoke()
    return dialog


def test_send_state_sends_a_px41_dump_and_checks_it(app, fake_link):
    app.state_files.load(str(DATA_DIR / "dm41x_xrom_keys.d41"))
    expected = load_text(app.memory)
    fake_link.dumps = [expected]  # the calculator holds what was sent
    dialog = _send(app)
    assert dialog._option_box.cget("state") == "disabled", "locked (#109)"
    _wait_for(app, lambda: dialog._cancel_button.cget("text") == "Close")

    assert fake_link.calls[0] == ("send_load", expected)
    assert expected.startswith("PX41\n"), "sent as a PX-41CX dump"
    assert fake_link.calls[1][0] == "receive_dump", "then checked with a DUMP"
    assert dialog.error is None
    assert app._status_label.cget("text") == (
        "Memory state sent to the PX-41CX and checked."
    )
    assert app.memory.header == "DM41", "the open state isn't changed"


def test_a_load_that_only_changed_power_up_flags_checks_out(app, fake_link):
    """The PX-41CX cleared flag 25 of a state that had it set (#94)."""
    app.state_files.load(str(KNOWN_STATE))
    app.memory.status_registers.set_flag(25, True)
    fake_link.dumps = [_dump_of(KNOWN_STATE)]  # flag 25 clear, as it came back
    dialog = _send(app)
    _wait_for(app, lambda: dialog._cancel_button.cget("text") == "Close")

    assert dialog.error is None
    assert dialog._status.cget("text").endswith("as LOAD changes them: 25.")


def test_a_load_that_did_not_arrive_intact_says_send_again(app, fake_link):
    app.state_files.load(str(KNOWN_STATE))
    damaged = Memory.from_file(KNOWN_STATE, profile=PX41CX)
    damaged.set_register(0x1A0, Register.from_hex("0123456789abcd"))
    fake_link.dumps = [load_text(damaged)]
    dialog = _send(app)
    _wait_for(app, lambda: dialog.error is not None)

    assert "1 registers differ (1a0)" in dialog.error
    assert dialog.error.endswith("Send it again.")


def test_send_state_without_the_check_stops_at_ok(app, fake_link):
    app.state_files.load(str(KNOWN_STATE))
    dialog = _send(app, verify=False)
    _wait_for(app, lambda: dialog._cancel_button.cget("text") == "Close")
    assert [call[0] for call in fake_link.calls] == ["send_load"]
    assert app._status_label.cget("text") == "Memory state sent to the PX-41CX."


def test_a_failed_send_says_why(app, fake_link):
    app.state_files.load(str(KNOWN_STATE))
    fake_link.send_error = PX41LinkError("The calculator didn't answer OK.")
    dialog = _send(app)
    _wait_for(app, lambda: dialog.error is not None)
    assert dialog.error == "The calculator didn't answer OK."
    assert [call[0] for call in fake_link.calls] == ["send_load"], "no check"


def test_send_state_can_be_declined(app, fake_link):
    app.state_files.load(str(KNOWN_STATE))
    with mock.patch("gui.px41.transfer.ask_yes_no", return_value=False):
        assert app.transfer.send_state() is None
    assert fake_link.calls == []


# -- The built app's smoke test (#103) ---------------------------------------


class _FakeWindow:
    """Stands in for an app's window in main_window.run(), without
    building another Tk root."""

    fail = False

    def __init__(self):
        self.calls = []

    def update(self):
        self.calls.append("update")

    def smoke_test(self):
        self.calls.append("smoke_test")
        if self.fail:
            raise RuntimeError("missing")

    def destroy(self):
        self.calls.append("destroy")

    def protocol(self, *args):
        raise AssertionError("a smoke test never runs the main loop")


def _run_smoke_test(monkeypatch, window_class):
    from gui.common import main_window

    windows = []

    def make():
        windows.append(window_class())
        return windows[-1]

    monkeypatch.setattr("sys.argv", ["px41explorer", "--smoke-test"])
    with pytest.raises(SystemExit) as exit_info:
        main_window.run(make, "PX41_Explorer")
    return exit_info.value.code, windows[0].calls


def test_the_smoke_test_draws_the_window_checks_it_and_quits(monkeypatch):
    code, calls = _run_smoke_test(monkeypatch, _FakeWindow)
    assert code == 0
    assert calls == ["update", "smoke_test", "destroy"]


def test_a_failed_smoke_test_exits_with_an_error(monkeypatch):
    class Failing(_FakeWindow):
        fail = True

    code, calls = _run_smoke_test(monkeypatch, Failing)
    assert code == 1
    assert calls[-1] == "destroy", "the window is closed either way"


def test_px41_explorers_smoke_test_loads_the_chip_models(app):
    pytest.importorskip("pymcuprog")
    app.smoke_test()  # raises if pymcuprog's AVR128DA models are missing
