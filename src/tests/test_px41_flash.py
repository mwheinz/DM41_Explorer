"""Tests for flashing firmware from PX41_Explorer (gui/px41/flash.py, #98),
with a fake calculator in place of UPDI. Requires a display (Xvfb in CI)."""

import datetime
import json
import time
from unittest import mock

import pytest

pytest.importorskip("customtkinter")

from config import ProjectConfig, PX41Config
from gui.px41 import firmware_menu, firmware_window, flash
from gui.px41.app import PX41ExplorerApp
from gui.px41.firmware_menu import READ_LABEL, RECOVERY_LABEL
from px41 import Firmware, UpdiError, backups
from px41 import firmware as fw
from px41.updi import FLASH_SIZE
from tests.px41_images import image


class Calculator:
    """A PX-41CX's flash. `reads` are what reads return instead of the
    flash (None: the flash), in turn."""

    def __init__(self, firmware):
        self.flash = bytearray(firmware.data)
        self.reads = []
        self.writes = 0
        self.write_delay = 0
        self.cleared = False

    # px41.Updi
    def updi(self, port, is_cancelled=None):
        calculator = self

        class Session:
            device = "avr128da32"

            def __enter__(self):
                calculator.cleared = True  # every session resets the AVR
                return self

            def __exit__(self, *exc):
                pass

            def read_flash(self, progress=None):
                if progress:
                    progress(FLASH_SIZE, FLASH_SIZE)
                read = calculator.reads.pop(0) if calculator.reads else None
                if isinstance(read, Exception):
                    raise read
                return bytes(read if read is not None else calculator.flash)

            def write_flash(self, data, progress=None):
                calculator.writes += 1
                time.sleep(calculator.write_delay)
                calculator.flash[:] = data

        return Session()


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
def ask(monkeypatch):
    answer = mock.Mock(return_value=True)
    monkeypatch.setattr(flash, "ask_yes_no", answer)
    return answer


@pytest.fixture
def calculator():
    return Calculator(image())


@pytest.fixture
def app(_shared_app, calculator, tmp_path, ask):
    flasher = _shared_app.flash
    flasher.updi_factory = calculator.updi
    flasher.find = lambda explicit: "/dev/fake"
    flasher.backup_root = tmp_path / "backups"
    flasher._sleep = lambda seconds: None
    # The clock step (#99) has tests of its own below.
    _shared_app.config_store.set_clock_after_flash = False
    yield _shared_app
    if flasher.dialog is not None and flasher.dialog.winfo_exists():
        flasher.dialog.destroy()
    for window in list(_shared_app.firmware.windows):
        window.destroy()
    _shared_app.firmware.windows.clear()
    # Lets Tk finish the closes, or later windows open slower and slower
    # (see test_px41_firmware_window.py's app fixture).
    _shared_app.update()


def _wait_for(app, condition, seconds=10.0):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        app.update()
        time.sleep(0.01)


def _primary(dialog):
    return dialog._primary.cget("text") if dialog._primary else None


def _press(app, dialog, text):
    _wait_for(app, lambda: _primary(dialog) == text and not dialog._busy)
    dialog._primary.invoke()


def _edited():
    firmware = image()
    firmware.set_info_line(2, "| Built by: You")
    return firmware


def _done(dialog):
    return dialog._primary is None and not dialog._busy


def _flash_through(app, firmware, name="edited.hex"):
    """Runs a flash to the end: Continue, and yes to every question."""
    dialog = app.flash.start(firmware, name)
    _press(app, dialog, "Continue")
    _wait_for(app, lambda: _done(dialog))
    return dialog


def test_the_start_warns_that_the_memory_is_erased(app, ask):
    app.flash.start(_edited(), "edited.hex")
    assert "ERASES THE CALCULATOR'S MEMORY" in ask.call_args.args[2]
    assert "Get State first" in ask.call_args.args[2]


def test_declining_the_start_does_nothing(app, calculator, ask):
    ask.return_value = False
    assert app.flash.start(_edited(), "edited.hex") is None
    assert not calculator.cleared


def test_an_edit_is_flashed(app, calculator, ask):
    dialog = _flash_through(app, _edited())

    assert bytes(calculator.flash) == bytes(_edited().data)
    assert dialog.error is None
    assert "set the time and date" in dialog._steps.cget("text")
    assert app._status_label.cget("text") == "Firmware flashed."
    # Start, then one confirmation listing the change.
    assert ask.call_count == 2
    assert "Info line 2" in ask.call_args_list[1].args[2]


def test_the_recovery_image_and_report_are_kept(app, calculator):
    _flash_through(app, _edited())
    folder = app.flash.folder
    installed = Firmware.from_file(folder / "installed.hex")
    assert installed.data == image().data
    report = (folder / "report.txt").read_text()
    for line in ("recovery image", "read back", "Done"):
        assert line in report


def test_other_firmware_needs_a_second_confirmation(app, calculator, ask):
    other = image(version="0.904")
    _flash_through(app, other, "other.hex")
    assert ask.call_count == 3
    assert "other firmware" in ask.call_args_list[1].args[2]
    assert "0.904 over 0.905" in ask.call_args_list[2].args[2]
    assert bytes(calculator.flash) == bytes(other.data)


def test_declining_the_write_writes_nothing(app, calculator, ask):
    ask.side_effect = [True, False]
    dialog = _flash_through(app, _edited())
    assert calculator.writes == 0
    assert bytes(calculator.flash) == bytes(image().data)
    assert "Not flashed" in dialog._status.cget("text")


def test_the_installed_image_is_not_written_again(app, calculator, ask):
    dialog = _flash_through(app, image(), "same.hex")
    assert calculator.writes == 0
    assert ask.call_count == 1
    assert "already holds this image" in dialog._status.cget("text")


def test_reads_that_disagree_are_read_again(app, calculator):
    """#87, 7.6: the link can lose bytes, so the installed firmware is
    whatever two reads agree on."""
    garbled = bytearray(image().data)
    garbled[0x100] ^= 1
    calculator.reads = [bytes(garbled), UpdiError("short"), None, None]
    _flash_through(app, _edited())
    installed = Firmware.from_file(app.flash.folder / "installed.hex")
    assert installed.data == image().data


def test_a_failed_write_check_offers_the_recovery_image(app, calculator):
    wrong = bytearray(_edited().data)
    wrong[0x2000] ^= 0xFF
    # Two reads of the installed firmware, then two after the write that
    # agree on something other than the image.
    calculator.reads = [None, None, bytes(wrong), bytes(wrong)]
    dialog = app.flash.start(_edited(), "edited.hex")
    _press(app, dialog, "Continue")
    _wait_for(app, lambda: _primary(dialog) == "Flash Recovery Image")
    assert "recovery image" in dialog._status.cget("text")
    dialog._primary.invoke()
    _wait_for(app, lambda: _done(dialog))
    assert calculator.writes == 2
    assert bytes(calculator.flash) == bytes(image().data)


def test_cancel_is_held_while_writing(app, calculator):
    calculator.write_delay = 1.0
    dialog = app.flash.start(_edited(), "edited.hex")
    _press(app, dialog, "Continue")
    _wait_for(app, lambda: not dialog._cancellable)
    dialog.cancel()
    assert dialog.winfo_exists()
    assert dialog._cancel_button.cget("state") == "disabled"
    _wait_for(app, lambda: _done(dialog))


def test_cancelling_the_read_says_the_memory_may_be_gone(app, calculator):
    dialog = app.flash.start(_edited(), "edited.hex")
    app.flash.find = lambda explicit: None  # waiting for the port...
    app.flash._sleep = lambda seconds: time.sleep(0.05)
    dialog._primary.invoke()
    dialog.cancel()
    _wait_for(app, lambda: _done(dialog))
    assert "memory may have been cleared" in dialog._status.cget("text")
    assert calculator.writes == 0


def test_a_port_that_does_not_come_back_is_explained(app, calculator):
    app.flash.find = lambda explicit: None
    dialog = app.flash.start(_edited(), "edited.hex")
    _press(app, dialog, "Continue")
    _wait_for(app, lambda: dialog.error is not None)
    assert "didn't come back on USB" in dialog.error
    assert calculator.writes == 0


def test_the_dialog_grows_to_fit_each_step(app, calculator, monkeypatch):
    """#98: the read step's dialog cut off its buttons. Checks the size the
    dialog asks for, not the size it ends up with: window managers apply
    that later, Windows' especially."""
    dialog = app.flash.start(_edited(), "edited.hex")
    app.update()
    asked = []
    monkeypatch.setattr(dialog, "geometry", lambda size=None: asked.append(size))
    monkeypatch.setattr(dialog, "minsize", lambda *size: None)
    dialog.set_status("A long outcome. " * 40)
    assert asked, "a taller status should resize the dialog"
    width, height = (int(n) for n in asked[-1].split("x"))
    undo = dialog._reverse_window_scaling
    assert height >= undo(dialog.winfo_reqheight())
    assert width >= undo(dialog.winfo_reqwidth())


def test_a_damaged_image_is_not_flashed(app, calculator, monkeypatch):
    damaged = image()
    damaged.data[fw.SLOT_TABLE + 4 * 9] = 0x42  # no page 0x42: a garbled table
    shown = mock.Mock()
    monkeypatch.setattr(flash.messagebox, "showerror", shown)
    assert app.flash.start(damaged, "damaged.hex") is None
    assert shown.called and calculator.writes == 0


# -- Where flashing starts --------------------------------------------------------


def test_the_firmware_window_comes_back_to_the_front(app, tmp_path, monkeypatch):
    """#98: closing the flash dialog raised the main window over the
    Firmware window the flash started from."""
    path = tmp_path / "edited.hex"
    _edited().save(path)
    window = app.firmware.open(path)
    dialog = app.flash.start(_edited(), "edited.hex", parent=window)
    assert dialog.master is window
    lifted = mock.Mock()
    monkeypatch.setattr(window, "lift", lifted)
    monkeypatch.setattr(window, "focus_force", lambda: None)
    dialog.destroy()
    app.update()
    lifted.assert_called()


def test_the_firmware_window_flashes_the_saved_image(app, tmp_path, monkeypatch):
    path = tmp_path / "edited.hex"
    _edited().save(path)
    window = app.firmware.open(path)
    started = mock.Mock()
    monkeypatch.setattr(window, "_on_flash", started)
    window.flash()
    started.assert_called_once()
    assert started.call_args.args[1] == "edited.hex"
    assert started.call_args.kwargs == {"parent": window}


def test_unsaved_changes_are_saved_before_flashing(app, tmp_path, monkeypatch):
    path = tmp_path / "stock.hex"
    image().save(path)
    window = app.firmware.open(path)
    window.firmware.clear_slot(12)
    started = mock.Mock()
    monkeypatch.setattr(window, "_on_flash", started)
    shown = mock.Mock()
    monkeypatch.setattr(firmware_window.messagebox, "showerror", shown)
    window.flash()
    assert shown.called and not started.called


def test_the_firmware_menu_flashes_a_recovery_image(app, tmp_path, monkeypatch):
    labels = [
        app.firmware_menu.menu.entrycget(i, "label")
        for i in range(app.firmware_menu.menu.index("end") + 1)
        if app.firmware_menu.menu.type(i) == "command"
    ]
    assert RECOVERY_LABEL in labels
    path = tmp_path / "installed.hex"
    image().save(path)
    started = mock.Mock()
    monkeypatch.setattr(app.flash, "start", started)
    app.firmware.flash_recovery(path)
    assert started.call_args.kwargs == {"recovery": True}


# -- The backup folder and its limit (#107) ------------------------------------


@pytest.fixture
def keep(app):
    """Sets how many backups the shared app keeps, for one test."""
    config = app.config_store
    before = config.backups_to_keep

    def set_keep(count):
        config.backups_to_keep = count

    yield set_keep
    config.backups_to_keep = before


def _old_backups(root, count):
    """Backup folders left by earlier flashes, oldest first."""
    folders = []
    for day in range(1, count + 1):
        folder = root / f"2020-01-{day:02d}_120000"
        folder.mkdir(parents=True)
        (folder / backups.RECOVERY_IMAGE).write_text(":00000001FF\n")
        (folder / backups.REPORT).write_text("old\n")
        folders.append(folder)
    return folders


def test_the_backup_folder_comes_from_preferences(app, tmp_path, monkeypatch):
    app.flash.backup_root = None
    monkeypatch.setattr(PX41Config, "backup_folder", tmp_path / "chosen")
    _flash_through(app, _edited())
    assert app.flash.folder.parent == tmp_path / "chosen"
    assert (app.flash.folder / "installed.hex").exists()


def test_a_folder_that_cant_be_written_stops_the_flash(app, calculator, tmp_path):
    """A flash must never run without its recovery image."""
    blocker = tmp_path / "not a folder"
    blocker.write_text("")
    app.flash.backup_root = blocker
    with mock.patch.object(flash.messagebox, "showerror") as shown:
        assert app.flash.start(_edited(), "edited.hex") is None
    assert "can't be written" in shown.call_args.args[1]
    assert not calculator.cleared  # no UPDI session started
    assert app.flash.dialog is None or not app.flash.dialog.winfo_exists()


def test_old_backups_beyond_the_limit_are_deleted(app, keep):
    keep(3)
    old = _old_backups(app.flash.backup_root, 5)
    _flash_through(app, _edited())
    remaining = backups.backups(app.flash.backup_root)
    assert remaining == old[3:] + [app.flash.folder]
    report = (app.flash.folder / "report.txt").read_text()
    assert "Deleted 3 old backup(s)" in report


def test_keep_all_deletes_nothing(app, keep):
    keep(0)
    old = _old_backups(app.flash.backup_root, 12)
    _flash_through(app, _edited())
    assert backups.backups(app.flash.backup_root) == old + [app.flash.folder]


def test_a_good_flash_isnt_marked_to_be_kept(app, keep):
    _flash_through(app, _edited())
    assert not backups.is_kept(app.flash.folder)


def test_a_write_that_doesnt_read_back_is_kept(app, calculator, keep):
    keep(1)
    wrong = bytearray(_edited().data)
    wrong[0x2000] ^= 0xFF
    calculator.reads = [None, None, bytes(wrong), bytes(wrong)]
    dialog = app.flash.start(_edited(), "edited.hex")
    _press(app, dialog, "Continue")
    _wait_for(app, lambda: _primary(dialog) == "Flash Recovery Image")
    assert "This backup is kept" in dialog._status.cget("text")
    failed = app.flash.folder
    assert backups.is_kept(failed)
    dialog._primary.invoke()  # the recovery image goes back on
    _wait_for(app, lambda: _done(dialog))
    assert backups.is_kept(failed), "kept even after the recovery"


def test_a_kept_backup_survives_later_flashes(app, keep):
    keep(1)
    kept = _old_backups(app.flash.backup_root, 2)[0]
    backups.mark_kept(kept, "the write didn't read back")
    _flash_through(app, _edited())
    assert backups.backups(app.flash.backup_root) == [kept, app.flash.folder]


def test_a_backup_that_cant_be_deleted_doesnt_stop_the_flash(app, keep, monkeypatch):
    keep(1)
    _old_backups(app.flash.backup_root, 2)
    monkeypatch.setattr(
        backups.shutil, "rmtree", mock.Mock(side_effect=PermissionError("in use"))
    )
    dialog = _flash_through(app, _edited())
    assert dialog.error is None
    report = (app.flash.folder / "report.txt").read_text()
    assert "Could not delete old backup 2020-01-01_120000: in use" in report


def test_the_recovery_dialog_starts_in_the_backup_folder(app, monkeypatch):
    app.flash.backup_root.mkdir(parents=True)
    with mock.patch.object(
        firmware_menu.filedialog, "askopenfilename", return_value=""
    ) as ask:
        app.firmware.flash_recovery()
    assert ask.call_args.kwargs["initialdir"] == str(app.flash.backup_root)


def test_without_a_backup_folder_yet_the_system_chooses(app):
    with mock.patch.object(
        firmware_menu.filedialog, "askopenfilename", return_value=""
    ) as ask:
        app.firmware.flash_recovery()
    assert "initialdir" not in ask.call_args.kwargs


# -- Read Installed Firmware... (#113) -----------------------------------------


def _read_through(app):
    """Reads the installed firmware to the end, then closes the dialog."""
    dialog = app.firmware.read_installed()
    _press(app, dialog, "Continue")
    _wait_for(app, lambda: _done(dialog))
    return dialog


def _close(app, dialog):
    dialog.destroy()
    for _ in range(3):
        app.update()


def test_the_firmware_menu_reads_the_installed_firmware(app):
    labels = [
        app.firmware_menu.menu.entrycget(i, "label")
        for i in range(app.firmware_menu.menu.index("end") + 1)
        if app.firmware_menu.menu.type(i) == "command"
    ]
    assert READ_LABEL in labels


def test_a_read_warns_that_the_memory_is_erased(app, ask, calculator):
    ask.return_value = False
    assert app.firmware.read_installed() is None
    assert "ERASES THE CALCULATOR'S MEMORY" in ask.call_args.args[2]
    assert "Get State first" in ask.call_args.args[2]
    assert not calculator.cleared


def test_the_read_opens_in_a_firmware_window_once_closed(app, calculator):
    dialog = _read_through(app)
    assert dialog.error is None
    assert calculator.writes == 0
    path = app.flash.folder / "installed.hex"
    assert Firmware.from_file(path).data == image().data
    assert path.parent.parent == app.flash.backup_root
    assert str(app.flash.folder) in dialog._status.cget("text")
    assert app.firmware.windows == [], "not over the dialog"
    assert app._status_label.cget("text") == "Installed firmware 0.905 read."

    _close(app, dialog)
    [window] = app.firmware.windows
    assert window.source_path == path.resolve()


def test_the_read_is_a_backup_like_a_flashs(app, keep):
    keep(1)
    _old_backups(app.flash.backup_root, 2)
    _close(app, _read_through(app))
    assert backups.backups(app.flash.backup_root) == [app.flash.folder]
    assert not backups.is_kept(app.flash.folder)
    report = (app.flash.folder / "report.txt").read_text()
    for line in ("Read of the installed firmware started", "Done"):
        assert line in report


def test_reads_that_disagree_are_read_again_for_a_read_too(app, calculator):
    garbled = bytearray(image().data)
    garbled[0x100] ^= 1
    calculator.reads = [bytes(garbled), None, None]
    _close(app, _read_through(app))
    [window] = app.firmware.windows
    assert window.source_path == (app.flash.folder / "installed.hex").resolve()
    installed = Firmware.from_file(app.flash.folder / "installed.hex")
    assert installed.data == image().data


def test_a_damaged_read_is_not_opened(app, calculator):
    calculator.flash[fw.SLOT_TABLE] = fw.EMPTY  # slot 0, an HP-41CX ROM
    dialog = _read_through(app)
    assert "looks damaged" in dialog._status.cget("text")
    assert app._status_label.cget("text") == "The firmware read looks damaged."
    assert (app.flash.folder / "installed.hex").exists(), "kept to look at"
    _close(app, dialog)
    assert app.firmware.windows == []


def test_cancelling_a_read_opens_nothing(app, calculator):
    dialog = app.firmware.read_installed()
    app.flash.find = lambda explicit: None  # waiting for the port...
    app.flash._sleep = lambda seconds: time.sleep(0.05)
    dialog._primary.invoke()
    dialog.cancel()
    _wait_for(app, lambda: _done(dialog))
    _close(app, dialog)
    assert app.firmware.windows == []


def test_a_read_needs_a_writable_backup_folder(app, calculator, tmp_path):
    blocker = tmp_path / "not a folder"
    blocker.write_text("")
    app.flash.backup_root = blocker
    with mock.patch.object(flash.messagebox, "showerror") as shown:
        assert app.firmware.read_installed() is None
    assert shown.call_args.args[0] == "Not Read"
    assert "can't be written" in shown.call_args.args[1]
    assert not calculator.cleared


def test_the_read_can_be_edited_and_flashed_back(app, calculator, ask):
    _close(app, _read_through(app))
    [window] = app.firmware.windows
    edited = _edited()
    app.flash.start(edited, "edited.hex")
    dialog = app.flash.dialog
    _press(app, dialog, "Continue")
    _wait_for(app, lambda: _done(dialog))
    assert bytes(calculator.flash) == bytes(edited.data)
    _close(app, dialog)
    assert app.firmware.windows == [window], "a flash opens no window"


# -- Setting the clock afterwards (#99) ----------------------------------------


class ClockLink:
    """A PX41Link that only records LOADs."""

    sent = []

    def __init__(self, port, is_cancelled):
        pass

    def send_load(self, text):
        ClockLink.sent.append(text)


@pytest.fixture
def clock_step(app, monkeypatch):
    """The clock step ticked, with a fake link and a computer clock that
    stays at 21:29:10."""
    ClockLink.sent = []
    app.config_store.set_clock_after_flash = True
    monkeypatch.setattr(app.clock, "link_factory", ClockLink)
    monkeypatch.setattr(
        app.clock, "now", lambda: datetime.datetime(2026, 12, 16, 21, 29, 10)
    )
    yield app.clock
    app.clock.dialog = None


def test_a_flash_goes_on_to_set_the_clock(app, calculator, clock_step):
    dialog = app.flash.start(_edited(), "edited.hex")
    assert dialog.option
    _press(app, dialog, "Continue")
    assert dialog._option_box.cget("state") == "disabled", "locked (#109)"
    _wait_for(app, lambda: _primary(dialog) == "Send" and not dialog._busy)
    assert "choose COM, then LOAD" in dialog._steps.cget("text")
    assert bytes(calculator.flash) == bytes(_edited().data)

    dialog._primary.invoke()
    _wait_for(app, lambda: clock_step.moment is not None)
    assert len(ClockLink.sent) == 1
    assert "R/S AT 21:30" in dialog._steps.cget("text")

    clock_step.now = lambda: datetime.datetime(2026, 12, 16, 21, 30, 5)
    clock_step.tick()
    assert _done(dialog)
    assert str(app.flash.folder) in dialog._status.cget("text")


def test_unticking_the_clock_step_is_remembered(app, calculator, clock_step):
    dialog = app.flash.start(_edited(), "edited.hex")
    dialog._option_var.set(False)
    _press(app, dialog, "Continue")
    _wait_for(app, lambda: _done(dialog))
    assert "set the time and date" in dialog._steps.cget("text")
    assert ClockLink.sent == []
    assert app.config_store.set_clock_after_flash is False
    saved = json.loads(PX41Config.PREFS_FILE.read_text())
    assert saved["set_clock_after_flash"] is False
