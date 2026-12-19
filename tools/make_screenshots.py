#!/usr/bin/env python3
"""Regenerates the READMEs' screenshots (resources/screenshots/*.png).

Run from the repository root, with the project's environment active:

    python3 tools/make_screenshots.py [OUTPUT_DIR] [--app px41] [--only NAME ...]

It starts the real app in this process (DM41_Explorer, or PX41_Explorer
with --app px41), with a throwaway preferences file (your own
~/.dm41_explorer.json or ~/.px41_explorer.json is not read or written) and
no serial port, loads a sample state from src/tests/data, selects each tab,
and photographs the window from the screen. PX41_Explorer's Firmware
window shows a synthetic image (src/tests/px41_images.py), since the real
firmware is copyrighted, with the app's icon as its power-off image. Each window must really be on
screen while it is captured, so do not cover it while the script runs.

The pictures are of the actual window with whatever look your platform
gives it (on a Mac that includes the title bar). They are written at the
screen's own pixel density, so a Retina Mac produces 2x images.
"""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from PIL import ImageGrab  # noqa: E402

from memory import DeviceMode  # noqa: E402

# Short names for the two modes, for the table below.
DM41L_MODE = DeviceMode.DM41L
DM41X_MODE = DeviceMode.DM41X

DATA = ROOT / "src" / "tests" / "data"
DEFAULT_OUT = ROOT / "resources" / "screenshots"

# Ports offered in the connection picture: made up, so the picture does not
# depend on what is plugged into the machine that takes it. The first has
# the DM41L's USB ID (#106).
SAMPLE_PORTS = ["/dev/cu.usbserial-0001", "/dev/cu.Bluetooth-Incoming-Port"]

# name -> (state file or None, tab, mode, options)
# options: "size" is the window size; "first_row" scrolls the Hex View so
# that register address `first_row` is at the top.
#
# The mode matters since GitHub issue #43: it picks
# the memory map a state is opened with, which keyboard the Key
# Assignments tab draws, and whether the serial actions are available at
# all. The two keyboards used to be sub-tabs of one view and were chosen
# by name; now each needs its own mode.
SHOTS = {
    "overview": ("dm41x_manyfiles.dm41", "Overview", DM41X_MODE, {}),
    "flags_view": ("dm41x_manyfiles.dm41", "Flags", DM41X_MODE, {}),
    "program_view": ("dm41x_manyfiles.dm41", "Programs", DM41X_MODE, {}),
    "key_assigns_dm41l": ("keyassigns.dm41", "Key Assignments", DM41L_MODE, {}),
    "key_assigns_dm41x": ("keyassigns.dm41", "Key Assignments", DM41X_MODE, {}),
    "registers_view": ("dm41x_manyfiles.dm41", "Data Registers", DM41X_MODE, {}),
    "xm_files": ("dm41x_manyfiles.dm41", "XM Files", DM41X_MODE, {}),
    "hex_view": ("dm41x_manyfiles.dm41", "Hex View", DM41X_MODE, {"first_row": 0x178}),
    "alarms_view": ("alarmtest3.dm41", "Alarms", DM41X_MODE, {}),
    # The alarm dialog over the Alarms tab: adding a control alarm
    # (ALARM_ADD_SAMPLE), and editing the repeating DAILY ALARM.
    "alarm_add": ("alarmtest3.dm41", "Alarms", DM41X_MODE, {}),
    "alarm_edit": ("alarmtest3.dm41", "Alarms", DM41X_MODE, {}),
    # The empty buffer plus the port dialog, so DM41L mode: a DM41X has
    # no serial console and the Connect action refuses outright.
    "connection": (None, "Overview", DM41L_MODE, {}),
    # The XROM library manager (GitHub issue #53), with a few pacs
    # arranged (XROM_SAMPLE) so the list and the conflict panel show
    # something.
    "xrom_libraries": ("dm41x_manyfiles.dm41", "Overview", DM41X_MODE, {}),
    # Preferences, one picture per tab, over the Overview.
    "prefs_general": ("dm41x_manyfiles.dm41", "Overview", DM41X_MODE, {}),
    "prefs_appearance": ("dm41x_manyfiles.dm41", "Overview", DM41X_MODE, {}),
    "prefs_fonts": ("dm41x_manyfiles.dm41", "Overview", DM41X_MODE, {}),
    "prefs_connection": ("dm41x_manyfiles.dm41", "Overview", DM41X_MODE, {}),
    # The key-assignment dialog's XROM tab (issue #49), on ABSP.
    "key_assign_xrom": ("keyassigns.dm41", "Key Assignments", DM41X_MODE, {}),
}

# PX41_Explorer's pictures (--app px41, GitHub issue #104): name -> (state
# file or None, tab). The main window shows a PX-41CX dump; the others are
# a window or dialog of PX41_Explorer's own, over the Overview.
PX41_SHOTS = {
    "px41_main": ("px41cx_known_state.px41", "Programs"),
    # The Firmware window, on a synthetic image with a module selected.
    "px41_firmware": ("px41cx_known_state.px41", "Overview"),
    # Get State's dialog, waiting for the DUMP. No transfer is started.
    "px41_get_state": ("px41cx_known_state.px41", "Overview"),
    "px41_prefs_connection": ("px41cx_known_state.px41", "Overview"),
    # The Backups tab (#107), showing PX41_SAMPLE_BACKUPS.
    "px41_prefs_backups": ("px41cx_known_state.px41", "Overview"),
}
# The Preferences tab each "px41_prefs_*" picture shows.
PX41_PREFS_TABS = {
    "px41_prefs_connection": "Connection",
    "px41_prefs_backups": "Backups",
}
# The backup folder the Backups picture shows: made up, so the picture
# doesn't show the home folder of whoever takes it.
PX41_SAMPLE_BACKUPS = "/Users/you/PX41_Explorer Backups"
# What the PX-41CX's port looks like on a Mac with WCH's driver.
PX41_SAMPLE_PORTS = ["/dev/cu.wchusbserial210", "/dev/cu.Bluetooth-Incoming-Port"]
# The firmware image the "px41_firmware" picture opens, and the slot it
# selects: the Advantage Pac's lower half.
PX41_FIRMWARE_NAME = "PX41CX_0.905.hex"
PX41_FIRMWARE_SLOT = 6

# The libraries the "xrom_libraries" picture shows arranged: the Standard
# Applications Pac and the Math Pac on, Advantage off. Standard's LOG and
# Math's SOLVE give the conflict panel its notices.
XROM_SAMPLE = [("standard", True), ("math", True), ("advantage", False)]

# The Preferences tab each "prefs_*" picture shows.
PREFS_TABS = {
    "prefs_general": "General",
    "prefs_appearance": "Appearance",
    "prefs_fonts": "Fonts",
    "prefs_connection": "Connection",
}

# What the "alarm_add" picture has typed into the Add Alarm dialog: a
# control alarm, which runs a program, at a fixed time (the dialog would
# otherwise show the moment the picture was taken).
ALARM_ADD_SAMPLE = {
    "date": "2026-12-01",
    "time": "08:00:00",
    "type": "Control (runs a program)",
    "label": "REPORT",
}
# The alarm the "alarm_edit" picture opens: alarmtest3.dm41's daily one,
# so the dialog shows a repeat interval.
ALARM_EDIT_TEXT = "DAILY ALARM"


def find_dialog(app, cls):
    """The open `cls` dialog among `app`'s toplevel windows."""
    return next(w for w in app.winfo_children() if isinstance(w, cls))


def settle(app, seconds=0.6):
    """Lets Tk finish drawing: several event-loop passes over `seconds`."""
    end = time.time() + seconds
    while time.time() < end:
        app.update_idletasks()
        app.update()
        time.sleep(0.02)


def window_box(app):
    """(left, top, right, bottom) of `app`'s window on the screen in Tk
    units, including the title bar and borders the window manager adds."""
    # X11: ask for the window manager's frame window directly.
    frame = app.wm_frame()
    if isinstance(frame, str) and frame.startswith("0x"):
        try:
            out = subprocess.run(
                ["xwininfo", "-id", frame], capture_output=True, text=True, check=True
            ).stdout
            values = {}
            for line in out.splitlines():
                key, _, value = line.partition(":")
                values[key.strip()] = value.strip()
            left = int(values["Absolute upper-left X"])
            top = int(values["Absolute upper-left Y"])
            return left, top, left + int(values["Width"]), top + int(values["Height"])
        except (OSError, subprocess.CalledProcessError, KeyError, ValueError):
            pass  # fall through to the generic answer
    # macOS and Windows: the frame sits above the content area by the
    # difference between the content's and the frame's y.
    left = app.winfo_rootx()
    top = app.winfo_rooty()
    title = max(0, app.winfo_rooty() - app.winfo_y())
    return left, top - title, left + app.winfo_width(), top + app.winfo_height()


def park_pointer(app):
    """Moves the mouse pointer off the window so nothing shows as hovered."""
    try:
        app.event_generate(
            "<Motion>",
            rootx=app.winfo_screenwidth() - 2,
            rooty=app.winfo_screenheight() - 2,
            warp=True,
        )
    except Exception:  # not every platform allows warping the pointer
        pass


def grab(app, path, window=None):
    """Saves a picture of `window` (the main window by default) to `path`."""
    window = window or app
    park_pointer(app)
    settle(app, 0.4)
    left, top, right, bottom = window_box(window)
    full = ImageGrab.grab()
    # Tk reports points; the screen picture is in pixels (2x on a Retina Mac).
    scale = full.width / app.winfo_screenwidth()
    box = tuple(round(v * scale) for v in (left, top, right, bottom))
    full.crop(box).save(path)
    print("wrote", path)


def use_mode(app, app_module, mode):
    """Puts the app in `mode`, which erases the open state -- so this runs
    before the shot's own state is loaded.

    Goes through the application's real set_mode() rather than poking
    app.mode, so these pictures show what the app actually does; the
    confirmation it asks for is answered yes, there being nobody here to
    click it.

    persist=True so the status bar reads plainly "DM41L mode" rather than
    "DM41L mode (this session)", which is how an auto-switch override is
    marked and would be a distraction in a picture. The preferences file
    is the throwaway one in `scratch`."""
    if app.mode is mode:
        return
    # The question is asked in the app's own wide dialog since GitHub
    # issue #55 (ask_yes_no); the discard prompt before it is still a
    # native message box.
    from gui.common import device_mode

    original = app_module.messagebox.askyesno, device_mode.ask_yes_no
    app_module.messagebox.askyesno = lambda *args, **kwargs: True
    device_mode.ask_yes_no = lambda *args, **kwargs: True
    try:
        app.mode_switcher.set_mode(mode, persist=True)
    finally:
        app_module.messagebox.askyesno, device_mode.ask_yes_no = original


def scratch_folder(states):
    """A short, neutral place for the sample states `states`, because the
    window shows the path of the file that is open."""
    base = Path("/tmp") if Path("/tmp").is_dir() else Path(tempfile.gettempdir())
    scratch = base / "DM41_Explorer"
    shutil.rmtree(scratch, ignore_errors=True)
    scratch.mkdir(parents=True)
    for state in states:
        shutil.copy(DATA / state, scratch / state)
    return scratch


def show_dialog(app, dialog):
    """Brings `dialog` to the front over `app` and lets it draw."""
    # Closing the previous modal dialog can leave macOS showing another
    # application in front; bring this one back.
    app.lift()
    dialog.lift()
    dialog.focus_force()
    settle(app, 1.2)


def close_dialog(app, dialog):
    try:
        dialog.grab_release()
    except Exception:
        pass
    dialog.destroy()
    app.lift()


def main_px41(args):
    """PX41_Explorer's pictures (GitHub issue #104)."""
    from config import PX41Config
    from gui.px41.app import PX41ExplorerApp
    from gui.px41.backup_preferences import BackupPreferencesPage
    from gui.px41.connection_preferences import ConnectionPreferencesPage
    from gui.px41.transfer import GET_STEPS
    from gui.px41.transfer_dialog import TransferDialog
    from px41.splash import load_image
    from tests import px41_images

    scratch = scratch_folder({shot[0] for shot in PX41_SHOTS.values() if shot[0]})
    PX41Config.PREFS_FILE = scratch / "px41_prefs.json"
    PX41Config.PREFS_FILE.write_text(
        json.dumps(
            {
                "log_directory": str(scratch / "logs"),
                "backup_folder": PX41_SAMPLE_BACKUPS,
            }
        )
    )
    firmware_path = scratch / PX41_FIRMWARE_NAME
    firmware = px41_images.image()
    # The app's own icon as its power-off image (#102): the stock one is
    # copyrighted, like the rest of the firmware.
    firmware.set_splash(load_image(ROOT / "resources" / "icon.png"))
    firmware_path.write_text(firmware.to_hex())

    app = PX41ExplorerApp()
    # The port list doesn't depend on what is plugged into this machine.
    app.preference_pages = lambda: [
        ConnectionPreferencesPage(app.config_store, ports=lambda: PX41_SAMPLE_PORTS),
        BackupPreferencesPage(app.config_store),
    ]
    app.geometry("1080x768+40+40")
    app.lift()
    settle(app, 1.0)
    try:
        for name in args.only or PX41_SHOTS:
            state, tab = PX41_SHOTS[name]
            app.tabview.set(tab)
            app._on_tab_changed()
            settle(app)
            app.state_files.load(str(scratch / state))
            app.tabview.set(tab)
            app._on_tab_changed()
            settle(app, 1.0)
            if name == "px41_firmware":
                window = app.firmware.open(str(firmware_path))
                window.geometry("+%d+%d" % (app.winfo_rootx() + 80, app.winfo_rooty()))
                window.tree.selection_set(str(PX41_FIRMWARE_SLOT))
                window.tree.see(str(PX41_FIRMWARE_SLOT))
                window.lift()
                window.focus_force()
                settle(app, 1.2)
                grab(app, args.out / f"{name}.png", window)
                window.close()
                app.lift()
            elif name == "px41_get_state":
                dialog = TransferDialog(app, "Get State from PX-41CX", GET_STEPS)
                dialog.set_status("Waiting for the dump on the PX-41CX's USB port...")
                show_dialog(app, dialog)
                grab(app, args.out / f"{name}.png")
                close_dialog(app, dialog)
            elif name in PX41_PREFS_TABS:
                import customtkinter as ctk

                dialog = app.show_preferences()
                [tabs] = [
                    w for w in dialog.winfo_children() if isinstance(w, ctk.CTkTabview)
                ]
                tabs.set(PX41_PREFS_TABS[name])
                show_dialog(app, dialog)
                grab(app, args.out / f"{name}.png")
                close_dialog(app, dialog)
            else:
                grab(app, args.out / f"{name}.png")
    finally:
        app.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("out", nargs="?", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--app", choices=("dm41", "px41"), default="dm41")
    parser.add_argument("--only", nargs="+", choices=sorted({*SHOTS, *PX41_SHOTS}))
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.app == "px41":
        return main_px41(args)

    from config import ProjectConfig
    from engine.serial_manager import SerialManager
    from gui.common import main_window as app_module
    from gui.dm41.app import DM41ExplorerApp

    scratch = scratch_folder({shot[0] for shot in SHOTS.values() if shot[0]})
    ProjectConfig.PREFS_FILE = scratch / "prefs.json"
    # The serial port stays Automatic, the default (#106).
    ProjectConfig.PREFS_FILE.write_text('{"log_directory": "%s"}' % (scratch / "logs"))
    SerialManager.get_available_ports = lambda self: SAMPLE_PORTS
    SerialManager.find_dm41l_ports = lambda self: SAMPLE_PORTS[:1]

    app = DM41ExplorerApp()
    app.geometry("1080x768+40+40")
    app.lift()
    settle(app, 1.0)
    try:
        for name in args.only or SHOTS:
            state, tab, mode, options = SHOTS[name]
            app.geometry(options.get("size", "1080x768") + "+40+40")
            # The shot's own tab first: a mode switch or a new state
            # re-renders whichever tab is showing, and if that is still
            # the previous shot's (the Hex View's 752 rows, say) the
            # capture can come before macOS repaints over it -- the
            # picture then shows both tabs at once.
            app.tabview.set(tab)
            app._on_tab_changed()
            settle(app)
            use_mode(app, app_module, mode)
            if state is None:
                app.memory_source = None
                app.connection._on_state_received(app_module.Memory().to_string())
                app.set_status("Not connected")
            else:
                app.state_files.load(str(scratch / state))
            app.tabview.set(tab)
            app._on_tab_changed()
            # Long enough for the whole tab to be drawn before a dialog
            # opens over it or the window is captured.
            settle(app, 1.0)
            if "first_row" in options:
                tree = app.hex_view_tab._tree
                rows = tree.get_children()
                tree.yview_moveto(options["first_row"] / len(rows))
                settle(app)
            if name == "xrom_libraries":
                app.config_store.set_xrom_library_entries(mode, XROM_SAMPLE)
                app.xrom_libraries.apply()
                dialog = app.xrom_libraries.show_manager()
                dialog.geometry(
                    "+%d+%d" % (app.winfo_rootx() + 230, app.winfo_rooty() + 40)
                )
                settle(app, 1.2)
                grab(app, args.out / f"{name}.png")
                dialog.destroy()
                app.config_store.set_xrom_library_entries(mode, [])
                app.xrom_libraries.apply()
            elif name == "key_assign_xrom":
                from gui.common.key_assignment_edit_dialog import (
                    KeyAssignmentEditDialog,
                )

                dialog = KeyAssignmentEditDialog(
                    app,
                    key_number=11,
                    shifted=False,
                    assignment=None,
                    program_assignment=None,
                    program_names=[],
                    on_save=lambda *args: None,
                    on_delete=lambda: None,
                    profile=app.profile,
                )
                dialog._tabs.set("XROM")
                dialog._xrom_module_var.set("26")
                dialog._xrom_function_var.set("38")
                dialog.geometry(
                    "+%d+%d" % (app.winfo_rootx() + 330, app.winfo_rooty() + 160)
                )
                settle(app, 1.2)
                grab(app, args.out / f"{name}.png")
                dialog.destroy()
            elif name in PREFS_TABS:
                import customtkinter as ctk

                dialog = app.show_preferences()
                [tabs] = [
                    w for w in dialog.winfo_children() if isinstance(w, ctk.CTkTabview)
                ]
                tabs.set(PREFS_TABS[name])
                app.lift()
                dialog.lift()
                dialog.focus_force()
                settle(app, 1.2)
                grab(app, args.out / f"{name}.png")
                dialog.grab_release()
                dialog.destroy()
                app.lift()
            elif name in ("alarm_add", "alarm_edit"):
                from gui.common.alarm_edit_dialog import AlarmEditDialog

                tab = app.alarms_tab
                if name == "alarm_add":
                    tab._add_alarm()
                    dialog = find_dialog(tab, AlarmEditDialog)
                    sample = ALARM_ADD_SAMPLE
                    dialog._date_var.set(sample["date"])
                    dialog._time_var.set(sample["time"])
                    dialog._type_var.set(sample["type"])
                    dialog._on_type_changed(sample["type"])
                    dialog._text_var.set(sample["label"])
                else:
                    # Select the row first, as a user would, so the
                    # table behind the dialog shows which alarm it is.
                    [row] = [
                        alarm.start_addr
                        for alarm in app.memory.alarms.list_alarms()
                        if alarm.text == ALARM_EDIT_TEXT
                    ]
                    tab._tree.selection_set(str(row))
                    tab._tree.see(str(row))
                    settle(app)
                    tab._edit_selected()
                    dialog = find_dialog(tab, AlarmEditDialog)
                # Closing the previous modal dialog can leave macOS showing
                # another application in front; bring this one back.
                app.lift()
                dialog.lift()
                dialog.focus_force()
                settle(app, 1.2)
                grab(app, args.out / f"{name}.png")
                dialog.grab_release()
                dialog.destroy()
                app.lift()
            elif name == "connection":
                from gui.dm41.port_dialog import PortSelectionDialog

                dialog = PortSelectionDialog(app, app.connection.serial)
                dialog.geometry(
                    "+%d+%d" % (app.winfo_rootx() + 330, app.winfo_rooty() + 220)
                )
                settle(app, 1.2)
                grab(app, args.out / f"{name}.png")
                dialog.destroy()
            else:
                grab(app, args.out / f"{name}.png")
    finally:
        app.destroy()


if __name__ == "__main__":
    main()
