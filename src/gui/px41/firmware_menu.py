"""
PX41_Explorer's Firmware menu (GitHub issue #97): Open Firmware Image...,
which opens a PX-41CX firmware image in a Firmware window of its own
(firmware_window.py), and the bookkeeping of the windows open.
"""

import logging
from pathlib import Path
from tkinter import filedialog, messagebox

from gui.common.menus import AppMenu
from gui.px41.firmware_window import HEX_TYPES, FirmwareWindow
from px41 import Firmware, FirmwareError

logger = logging.getLogger(__name__)

OPEN_LABEL = "Open Firmware Image..."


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
        )
        self.windows.append(window)
        return window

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
        self.menu = menu
        menubar.add_cascade(label="Firmware", menu=menu)
