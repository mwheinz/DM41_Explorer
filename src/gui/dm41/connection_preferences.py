"""
DM41_Explorer's Connection tab in Preferences: the default serial port, the
baud rate and the DM41L's console timeout (GitHub issues #43 and #91).

The port is Automatic by default (#106): Connect finds the DM41L by its USB
ID. A port chosen here is the one Connect offers first.

The shared Preferences dialog (gui/common/preferences_dialog.py) builds the tabs
every app has, then any pages the main window adds through its
preference_pages() hook. A page has a `title`, builds its widgets in
build(tab), and writes its settings to the config in save(), just before
the dialog saves the file.
"""

import logging

import customtkinter as ctk

from gui.common.contrast import SECONDARY_TEXT
from gui.common.fonts import font_for

logger = logging.getLogger(__name__)

# The console timeout choices, in minutes. 10 is the default (config.py),
# so it has to be one of them, or a new install shows a value that can't be
# chosen again once changed.
CONSOLE_TIMEOUTS = ["1", "2", "3", "4", "5", "10"]

AUTOMATIC = "Automatic"


class ConnectionPreferencesPage:
    """The Connection tab, for `config` (a ProjectConfig) and the serial
    manager `serial_manager`, which lists the ports on offer."""

    title = "Connection"

    def __init__(self, config, serial_manager):
        self._config = config
        self._serial_manager = serial_manager

    def _port_options(self):
        """Automatic, then the computer's ports, with the saved port first
        among them if it isn't plugged in now."""
        current = self._config.serial_port
        ports = self._serial_manager.get_available_ports()
        if current and current not in ports:
            ports = [current] + ports
        return [AUTOMATIC] + ports

    def build(self, tab):
        ctk.CTkLabel(tab, text="Default serial port:").pack(
            anchor="w", padx=8, pady=(12, 4)
        )
        self._port_var = ctk.StringVar(value=self._config.serial_port or AUTOMATIC)
        self._port_menu = ctk.CTkOptionMenu(
            tab, values=self._port_options(), variable=self._port_var
        )
        self._port_menu.pack(anchor="w", padx=8, pady=(0, 4), fill="x")
        ctk.CTkLabel(
            tab,
            text="Automatic finds the DM41L by its USB ID.",
            justify="left",
            text_color=SECONDARY_TEXT,
            font=font_for("small"),
        ).pack(anchor="w", padx=8, pady=(0, 12))

        ctk.CTkButton(tab, text="Rescan Ports", command=self._rescan_ports).pack(
            anchor="w", padx=8
        )

        ctk.CTkLabel(tab, text="Baud rate:").pack(anchor="w", padx=8, pady=(16, 4))
        self._baud_var = ctk.StringVar(value=str(self._config.baudrate))
        ctk.CTkOptionMenu(
            tab,
            values=["9600", "19200", "38400", "57600", "115200"],
            variable=self._baud_var,
        ).pack(anchor="w", padx=8, fill="x")

        ctk.CTkLabel(tab, text="Calculator console timeout (minutes):").pack(
            anchor="w", padx=8, pady=(16, 4)
        )
        current_timeout = str(self._config.console_timeout_minutes)
        self._timeout_var = ctk.StringVar(value=current_timeout)
        timeouts = list(CONSOLE_TIMEOUTS)
        if current_timeout not in timeouts:
            # e.g. a value typed into the preferences file: kept on offer,
            # so opening and saving the dialog doesn't lose it.
            timeouts.append(current_timeout)
        ctk.CTkOptionMenu(
            tab,
            values=timeouts,
            variable=self._timeout_var,
        ).pack(anchor="w", padx=8, fill="x")

    def _rescan_ports(self):
        self._port_menu.configure(values=self._port_options())

    def save(self):
        value = self._port_var.get()
        self._config.serial_port = "" if value == AUTOMATIC else value
        try:
            self._config.baudrate = int(self._baud_var.get())
            self._config.console_timeout_minutes = int(self._timeout_var.get())
        except ValueError as e:
            # Silently discarded, matching this dialog's existing
            # behavior (no messagebox for these two fields) -- logged so
            # a preference that silently failed to save is at least
            # visible after the fact instead of leaving no trace at all.
            logger.warning("Invalid baud rate or console timeout, not saved: %s", e)
