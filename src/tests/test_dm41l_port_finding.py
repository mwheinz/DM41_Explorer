"""
DM41_Explorer finding the DM41L's port and the DM41X's disk (GitHub issue
#106): Connect with the port on Automatic, the port dialog's order, the
Preferences choice, and where the state-file dialogs start.
"""

import json
from pathlib import Path
from unittest import mock

import pytest

ctk = pytest.importorskip("customtkinter")

from config import ProjectConfig  # noqa: E402
from gui.common.preferences_dialog import PreferencesDialog  # noqa: E402
from gui.common.state_files import StateFiles  # noqa: E402
from gui.dm41.connection import (  # noqa: E402
    Connection,
    connect_failed_message,
    not_found_message,
)
from gui.dm41.connection_preferences import (  # noqa: E402
    AUTOMATIC,
    ConnectionPreferencesPage,
)
from gui.dm41.port_dialog import port_choices, preselected_port  # noqa: E402
from memory import DM41X, DeviceMode, Memory  # noqa: E402

# -- Connect with the port on Automatic ----------------------------------------


@pytest.fixture
def connection():
    """A Connection on a stand-in window, with the steps after finding the
    port replaced, so nothing opens a port or a dialog."""
    app = mock.Mock()
    app.config_store.serial_port = ""
    conn = Connection(app)
    conn._connect_and_verify = mock.Mock()
    conn._prompt_for_port = mock.Mock()
    return conn


def _find(conn, ports):
    conn.serial.find_dm41l_ports = mock.Mock(return_value=ports)


def test_automatic_connects_to_the_only_dm41l_port(connection):
    _find(connection, ["/dev/ttyUSB0"])
    connection._connect_or_prompt()
    connection._connect_and_verify.assert_called_once_with("/dev/ttyUSB0")
    connection._prompt_for_port.assert_not_called()


def test_automatic_with_no_dm41l_says_so(connection):
    _find(connection, [])
    connection._connect_or_prompt()
    connection._connect_and_verify.assert_not_called()
    connection._prompt_for_port.assert_called_once_with(not_found_message())


def test_automatic_with_several_asks_which(connection):
    _find(connection, ["COM4", "COM7"])
    connection._connect_or_prompt()
    connection._connect_and_verify.assert_not_called()
    (message,) = connection._prompt_for_port.call_args.args
    assert "Several ports" in message


def test_a_port_chosen_in_preferences_is_always_asked_for(connection):
    connection.app.config_store.serial_port = "/dev/ttyUSB0"
    _find(connection, ["/dev/ttyUSB0"])
    connection._connect_or_prompt()
    connection._connect_and_verify.assert_not_called()
    connection._prompt_for_port.assert_called_once_with(None)


def test_not_found_names_the_windows_driver():
    assert "CP210x" in not_found_message("Windows")
    assert "CP210x" not in not_found_message("Darwin")
    assert "ON and C" in not_found_message("Linux")


def test_a_refused_port_on_linux_names_the_group():
    error = "[Errno 13] could not open port /dev/ttyUSB0: Permission denied"
    assert "dialout" in connect_failed_message("/dev/ttyUSB0", error, "Linux")
    assert "dialout" not in connect_failed_message("/dev/ttyUSB0", error, "Darwin")
    assert "dialout" not in connect_failed_message("/dev/ttyUSB0", "busy", "Linux")


# -- Remembering the port ------------------------------------------------------


@pytest.fixture
def verifying(connection):
    """The connection, with _connect_and_verify real again and the port
    opening without touching hardware."""
    conn = connection
    conn._connect_and_verify = Connection._connect_and_verify.__get__(conn)
    conn.serial.connect = mock.Mock(return_value=(True, "ok"))
    conn._execute_command = mock.Mock(return_value=True)
    return conn


def test_automatic_stays_automatic_after_connecting(verifying):
    verifying._connect_and_verify("/dev/ttyUSB0")
    assert verifying.app.config_store.serial_port == ""
    verifying.app.config_store.save.assert_not_called()
    assert verifying._last_port == "/dev/ttyUSB0"


def test_a_chosen_port_follows_the_one_that_worked(verifying):
    verifying.app.config_store.serial_port = "/dev/ttyUSB1"
    verifying._connect_and_verify("/dev/ttyUSB0")
    assert verifying.app.config_store.serial_port == "/dev/ttyUSB0"
    verifying.app.config_store.save.assert_called_once()


def test_a_port_that_wont_open_goes_back_to_the_dialog(verifying):
    verifying.serial.connect.return_value = (False, "busy")
    verifying._connect_and_verify("/dev/ttyUSB0")
    (message,) = verifying._prompt_for_port.call_args.args
    assert "'/dev/ttyUSB0' failed: busy" in message


def test_a_port_that_doesnt_answer_goes_back_to_the_dialog(connection):
    """A port with the DM41L's ID can be another CP2102 device: the
    battery command finds out (#106)."""
    connection.app.after = lambda _ms, callback: callback()
    connection._on_verify_failed("timed out")
    (message,) = connection._prompt_for_port.call_args.args
    assert "did not respond" in message


# -- The port dialog's order ---------------------------------------------------


def test_dm41l_ports_come_first_and_are_marked():
    choices = port_choices(["/dev/ttyS0", "/dev/ttyUSB0"], ["/dev/ttyUSB0"])
    assert choices == [
        ("/dev/ttyUSB0 (DM41L)", "/dev/ttyUSB0"),
        ("/dev/ttyS0", "/dev/ttyS0"),
    ]


@pytest.mark.parametrize(
    "default, expected",
    [
        ("/dev/ttyS0", "/dev/ttyS0"),  # the preference, while it's there
        ("/dev/gone", "/dev/ttyUSB0"),  # gone: the DM41L is found again
        (None, "/dev/ttyUSB0"),
    ],
)
def test_the_preselected_port(default, expected):
    ports = ["/dev/ttyS0", "/dev/ttyUSB0"]
    assert preselected_port(ports, ["/dev/ttyUSB0"], default) == expected


def test_without_a_dm41l_the_first_port_is_preselected():
    assert preselected_port(["/dev/ttyS0", "/dev/ttyS1"], [], None) == "/dev/ttyS0"
    assert preselected_port([], [], None) is None


# -- Preferences -> Connection ---------------------------------------------------


@pytest.fixture
def prefs_file(tmp_path, monkeypatch):
    path = tmp_path / ".dm41_test_prefs.json"
    path.write_text(json.dumps({"log_directory": str(tmp_path / "logs")}))
    monkeypatch.setattr(ProjectConfig, "PREFS_FILE", path)
    return path


@pytest.fixture
def root():
    r = ctk.CTk()
    r.withdraw()
    yield r
    r.destroy()


def _page(root, config, ports):
    serial = mock.Mock()
    serial.get_available_ports.return_value = ports
    page = ConnectionPreferencesPage(config, serial)
    dialog = PreferencesDialog(root, config, pages=[page])
    dialog.withdraw()
    return dialog, page


def test_preferences_offer_automatic_first(root, prefs_file):
    config = ProjectConfig()
    config.load()
    dialog, page = _page(root, config, ["/dev/ttyUSB0"])
    assert page._port_var.get() == AUTOMATIC
    assert page._port_options() == [AUTOMATIC, "/dev/ttyUSB0"]
    dialog.destroy()


def test_choosing_automatic_saves_no_port(root, prefs_file):
    config = ProjectConfig()
    config.serial_port = "/dev/ttyUSB0"
    dialog, page = _page(root, config, ["/dev/ttyUSB0"])
    assert page._port_var.get() == "/dev/ttyUSB0"
    page._port_var.set(AUTOMATIC)
    page.save()
    assert config.serial_port == ""
    dialog.destroy()


def test_a_chosen_port_that_is_unplugged_stays_on_offer(root, prefs_file):
    config = ProjectConfig()
    config.serial_port = "/dev/ttyUSB3"
    dialog, page = _page(root, config, ["/dev/ttyS0"])
    assert page._port_options() == [AUTOMATIC, "/dev/ttyUSB3", "/dev/ttyS0"]
    page.save()
    assert config.serial_port == "/dev/ttyUSB3"
    dialog.destroy()


# -- The DM41X's disk ----------------------------------------------------------


@pytest.fixture
def files_app(tmp_path):
    """StateFiles on a stand-in window that has a DM41X disk's folder."""
    app = mock.Mock()
    app.confirm_discard.return_value = True
    app.state_file_folder.return_value = tmp_path / "DM41X" / "STATE"
    app.saved_state_note.return_value = ""
    app.memory_source = None
    app.mode = DeviceMode.DM41X
    app.profile = DM41X
    app.memory = Memory(profile=DM41X)
    return app


def test_open_starts_in_the_disk(files_app):
    with mock.patch(
        "gui.common.state_files.filedialog.askopenfilename", return_value=""
    ) as ask:
        StateFiles(files_app).open_dialog()
    assert Path(ask.call_args.kwargs["initialdir"]) == (
        files_app.state_file_folder.return_value
    )


def test_save_as_starts_in_the_disk(files_app):
    with mock.patch(
        "gui.common.state_files.filedialog.asksaveasfilename", return_value=""
    ) as ask:
        StateFiles(files_app).save_as()
    assert Path(ask.call_args.kwargs["initialdir"]) == (
        files_app.state_file_folder.return_value
    )


def test_without_a_disk_the_system_chooses(files_app):
    files_app.state_file_folder.return_value = None
    with mock.patch(
        "gui.common.state_files.filedialog.askopenfilename", return_value=""
    ) as ask:
        StateFiles(files_app).open_dialog()
    assert "initialdir" not in ask.call_args.kwargs


def test_saving_shows_the_apps_note(files_app, tmp_path):
    files_app.saved_state_note.return_value = "Eject the disk."
    path = tmp_path / "work.d41"
    with mock.patch("gui.common.state_files.messagebox.showinfo") as info:
        StateFiles(files_app)._write(str(path))
    assert path.exists()
    assert info.call_args.args[1].endswith("\n\nEject the disk.")


def test_dm41_explorer_points_at_a_mounted_dm41x(tmp_path, monkeypatch):
    """DM41ExplorerApp's hooks, without building its window."""
    from gui.dm41.app import DM41ExplorerApp

    disk = tmp_path / "DM41X"
    (disk / "STATE").mkdir(parents=True)
    monkeypatch.setattr("engine.dm41x_disk.mounted_volumes", lambda system=None: [disk])
    window = object.__new__(DM41ExplorerApp)  # the hooks use no widgets
    assert window.state_file_folder() == disk / "STATE"
    assert "Eject" in window.saved_state_note(disk / "STATE" / "a.d41")
    assert window.saved_state_note(tmp_path / "a.d41") == ""


def test_dm41_explorer_with_no_dm41x(monkeypatch):
    from gui.dm41.app import DM41ExplorerApp

    monkeypatch.setattr("engine.dm41x_disk.mounted_volumes", lambda system=None: [])
    window = object.__new__(DM41ExplorerApp)
    assert window.state_file_folder() is None
