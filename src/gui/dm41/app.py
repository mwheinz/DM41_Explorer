"""
DM41_Explorer: a CustomTkinter GUI for DM41-series calculator memory states.

`DM41ExplorerApp` is the shared main window
(gui/common/main_window.py) plus what the DM41L adds (GitHub issue #91):

- `connection` (gui/dm41/connection.py): the DM41L serial connection;
- the Connect menu and its shortcuts (gui/dm41/connect_menu.py);
- the battery and calculator-clock fields of the status bar;
- the Connection tab of Preferences (gui/dm41/connection_preferences.py);
- a mounted DM41X's disk, where Open State... and Save State As... start
  (engine/dm41x_disk.py, #106).

gui/app.py is the entry point that runs it.
"""

import customtkinter as ctk

from engine import dm41x_disk
from gui.common import main_window
from gui.common.fonts import font_for
from gui.common.main_window import MainWindow
from gui.dm41.connect_menu import ConnectMenu
from gui.dm41.connection import Connection
from gui.dm41.connection_preferences import ConnectionPreferencesPage

APP_NAME = "DM41_Explorer"


class DM41ExplorerApp(MainWindow):
    """DM41_Explorer's main window: the shared window plus the DM41L's
    serial console."""

    APP_NAME = APP_NAME
    LOG_BASENAME = "dm41_explorer"
    ABOUT_TEXT = "Read, Write and Manipulate\nDM41-series memory states"

    # -- The serial connection ----------------------------------------------

    def _create_device_parts(self):
        self.connection = Connection(self)

    def _start_device(self):
        self.connection.start()

    def has_open_connection(self) -> bool:
        return self.connection.serial.is_connected

    def close_connection(self):
        self.connection.disconnect()

    def _before_close(self):
        self.connection.close()

    # -- Status bar ---------------------------------------------------------

    def _build_status_extras(self, status_bar):
        self._battery_label = ctk.CTkLabel(status_bar, text="", font=font_for("ui"))
        self._battery_label.pack(side="right", padx=16, pady=6)
        self._calc_time_label = ctk.CTkLabel(status_bar, text="", font=font_for("ui"))
        self._calc_time_label.pack(side="right", padx=16, pady=6)

    def set_battery_text(self, text: str):
        self._battery_label.configure(text=text)

    def set_calc_time_text(self, text: str):
        self._calc_time_label.configure(text=text)

    def idle_status(self) -> str:
        """The status text for "nothing going on": the connection state in
        a mode that has a serial console, and nothing at all in one that
        does not.

        "Not connected" is only meaningful where connecting is possible.
        In DM41X mode there is nothing to connect to,
        so the status bar stays empty until something actually happens
        (a state loaded, a mode changed), rather than reporting the
        absence of a connection the app would refuse to make anyway."""
        return "Not connected" if self.mode.supports_serial else ""

    # -- A DM41X's USB disk (#106) ------------------------------------------

    def state_file_folder(self):
        """The state folder of a mounted DM41X's disk, if there is one."""
        disks = dm41x_disk.find_disks()
        return dm41x_disk.state_folder(disks[0]) if disks else None

    def saved_state_note(self, path) -> str:
        if dm41x_disk.disk_holding(path, dm41x_disk.find_disks()) is None:
            return ""
        return (
            "This file is on the DM41X's disk. Eject the disk from this "
            "computer before you leave USB disk mode on the calculator, so "
            "the file is written completely."
        )

    # -- Menus, shortcuts and Preferences -----------------------------------

    def add_device_menus(self, menubar, accelerator: str):
        self.connect_menu = ConnectMenu(menubar, self.connection, accelerator)

    def bind_device_shortcuts(self, accelerator: str):
        ConnectMenu.bind_shortcuts(self, accelerator)

    def device_shortcut_sections(self) -> list:
        is_mac = main_window.PLATFORM_SYSTEM == "Darwin"
        return [ConnectMenu.shortcut_section("Command" if is_mac else "Control")]

    def preference_pages(self) -> list:
        return [ConnectionPreferencesPage(self.config_store, self.connection.serial)]

    def on_mode_changed(self, mode):
        self.connect_menu.set_serial_enabled(mode.supports_serial)


def main():
    main_window.run(DM41ExplorerApp, APP_NAME)


if __name__ == "__main__":
    main()
