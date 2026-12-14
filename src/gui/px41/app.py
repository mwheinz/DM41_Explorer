"""
PX41_Explorer: a CustomTkinter GUI for PX-41CX calculator memory states
(GitHub issues #87 and #93).

`PX41ExplorerApp` is the shared main window (gui/common/main_window.py) in
its one mode, PX-41CX, with its own preferences file (config.PX41Config).
The PX-41CX has no serial console the app can drive yet, so it fills in
none of the window's hooks: no Connect menu, no battery or clock, no
Connection tab in Preferences. Its Firmware window comes later in #87.

Run it from src/ with `python -m gui.px41.app`.
"""

from config import PX41Config
from gui.common import main_window
from gui.common.main_window import MainWindow

APP_NAME = "PX41_Explorer"


class PX41ExplorerApp(MainWindow):
    """PX41_Explorer's main window: the shared window, PX-41CX mode only."""

    APP_NAME = APP_NAME
    LOG_BASENAME = "px41_explorer"
    ABOUT_TEXT = "Read, Write and Manipulate\nPX-41CX memory states"
    CONFIG_CLASS = PX41Config


def main():
    main_window.run(PX41ExplorerApp, APP_NAME)


if __name__ == "__main__":
    main()
