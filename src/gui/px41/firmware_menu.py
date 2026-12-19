"""
PX41_Explorer's Firmware menu (GitHub issue #97): Open Firmware Image...,
which opens a PX-41CX firmware image in a Firmware window of its own
(firmware_window.py), Read Installed Firmware... (#113), which reads the
calculator's and opens that, and the bookkeeping of the windows open.
"""

import logging
from pathlib import Path
from tkinter import filedialog, messagebox

from gui.common.menus import AppMenu
from gui.px41.firmware_window import HEX_TYPES, FirmwareWindow
from px41 import Firmware, FirmwareError

logger = logging.getLogger(__name__)

OPEN_LABEL = "Open Firmware Image..."
READ_LABEL = "Read Installed Firmware..."
RECOVERY_LABEL = "Flash Recovery Image..."


class FirmwareWindows:
    """The Firmware windows open in `app`, one per image file."""

    def __init__(self, app):
        self.app = app
        self.windows = []

    def open(self, path=None):
        """Opens the image at `path`, or one the user chooses, in a window;
        an image already open has its window raised instead. Returns the
        window, or None."""
        path = path or filedialog.askopenfilename(
            title="Open Firmware Image", filetypes=HEX_TYPES
        )
        if not path:
            return None
        resolved = Path(path).resolve()
        for window in self.windows:
            if window.source_path == resolved or window.path == resolved:
                window.deiconify()
                window.lift()
                window.focus_force()
                return window
        try:
            firmware = Firmware.from_file(resolved)
        except (OSError, FirmwareError) as e:
            logger.error("Could not open firmware image %s: %s", resolved, e)
            messagebox.showerror("Could Not Open Firmware Image", str(e))
            return None
        problems = firmware.problems()
        if problems:
            logger.warning(
                "Firmware image %s opened read-only: %s", resolved, "; ".join(problems)
            )
        logger.info("Firmware image %s opened (version %s)", resolved, firmware.version)
        window = FirmwareWindow(
            self.app,
            firmware,
            resolved,
            self.app.config_store,
            on_closed=self.windows.remove,
            on_flash=self.app.flash.start,
        )
        self.windows.append(window)
        return window

    def read_installed(self):
        """Firmware > Read Installed Firmware... (#113): reads the firmware
        off the calculator (keeping it in the backup folder) and opens it
        in a window, to edit and flash back."""
        return self.app.flash.read(on_read=self.open)

    def flash_recovery(self, path=None):
        """Firmware > Flash Recovery Image...: puts an image back, typically
        the installed.hex an earlier flash saved (#98). The file dialog
        starts in the backup folder, if there is one yet (#107)."""
        if not path:
            folder = self.app.flash.root()
            start = {"initialdir": str(folder)} if folder.is_dir() else {}
            path = filedialog.askopenfilename(
                title="Flash Recovery Image", filetypes=HEX_TYPES, **start
            )
        if not path:
            return None
        try:
            firmware = Firmware.from_file(path)
        except (OSError, FirmwareError) as e:
            logger.error("Could not open recovery image %s: %s", path, e)
            messagebox.showerror("Could Not Open Firmware Image", str(e))
            return None
        return self.app.flash.start(firmware, Path(path).name, recovery=True)

    def close_all(self) -> bool:
        """Closes every window, each asking about unsaved changes first.
        False if one was kept open."""
        for window in list(self.windows):
            if not window.close():
                return False
        return True


class FirmwareMenu:
    """The Firmware menu, added to `menubar`, for `firmware` (a
    FirmwareWindows)."""

    def __init__(self, menubar, firmware: FirmwareWindows):
        menu = AppMenu(menubar, tearoff=0)
        menu.add_command(label=OPEN_LABEL, command=firmware.open, underline=0)
        menu.add_command(label=READ_LABEL, command=firmware.read_installed, underline=0)
        menu.add_separator()
        menu.add_command(
            label=RECOVERY_LABEL, command=firmware.flash_recovery, underline=0
        )
        self.menu = menu
        menubar.add_cascade(label="Firmware", menu=menu)
