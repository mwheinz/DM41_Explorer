"""
PX41_Explorer: a CustomTkinter GUI for PX-41CX calculator memory states
(GitHub issues #87 and #93).

`PX41ExplorerApp` is the shared main window (gui/common/main_window.py) in
its one mode, PX-41CX, with its own preferences file (config.PX41Config).
It fills in the window's hooks with what the PX-41CX's USB serial port
offers (#94):

- `transfer` (gui/px41/transfer.py): Get State and Send State;
- the Calculator menu and its shortcuts (gui/px41/calculator_menu.py);
- the Connection and Backups tabs of Preferences
  (gui/px41/connection_preferences.py, gui/px41/backup_preferences.py);
- `firmware` and the Firmware menu (gui/px41/firmware_menu.py, #97): a
  window per firmware image, for choosing its modules and Info lines;
- `flash` (gui/px41/flash.py, #98): flashing an image;
- `clock` (gui/px41/clock.py, #99): setting the clock with a loaded
  program, on its own or after a flash.

The PX-41CX reports no battery level or clock over the link, so the status
bar has nothing of its own.

Run it from src/ with `python -m gui.px41.app`.
"""

from config import PX41Config
from gui.common import main_window
from gui.common.main_window import MainWindow
from gui.px41.backup_preferences import BackupPreferencesPage
from gui.px41.calculator_menu import CalculatorMenu
from gui.px41.clock import SetClock
from gui.px41.connection_preferences import ConnectionPreferencesPage
from gui.px41.firmware_menu import FirmwareMenu, FirmwareWindows
from gui.px41.flash import Flash
from gui.px41.transfer import Transfer
from px41.updi import check_device_models

APP_NAME = "PX41_Explorer"


class PX41ExplorerApp(MainWindow):
    """PX41_Explorer's main window: the shared window, PX-41CX mode only."""

    APP_NAME = APP_NAME
    LOG_BASENAME = "px41_explorer"
    ABOUT_TEXT = "Read, Write and Manipulate\nPX-41CX memory states"
    CONFIG_CLASS = PX41Config

    def _create_device_parts(self):
        self.transfer = Transfer(self)
        self.flash = Flash(self)
        self.clock = SetClock(self)
        self.firmware = FirmwareWindows(self)

    def add_device_menus(self, menubar, accelerator: str):
        self.calculator_menu = CalculatorMenu(
            menubar, self.transfer, accelerator, clock=self.clock
        )
        self.firmware_menu = FirmwareMenu(menubar, self.firmware)

    def on_close(self):
        """Firmware windows ask about their unsaved changes before the
        memory buffer does; keeping one open keeps the app open."""
        if not self._closing and not self.firmware.close_all():
            return
        super().on_close()

    def bind_device_shortcuts(self, accelerator: str):
        CalculatorMenu.bind_shortcuts(self, accelerator)

    def device_shortcut_sections(self) -> list:
        is_mac = main_window.PLATFORM_SYSTEM == "Darwin"
        return [CalculatorMenu.shortcut_section("Command" if is_mac else "Control")]

    def preference_pages(self) -> list:
        return [
            ConnectionPreferencesPage(self.config_store),
            BackupPreferencesPage(self.config_store),
        ]

    def smoke_test(self):
        """The flash needs pymcuprog's chip models, which a build can miss."""
        check_device_models()


def main():
    main_window.run(PX41ExplorerApp, APP_NAME)


if __name__ == "__main__":
    main()
