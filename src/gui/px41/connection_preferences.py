"""
PX41_Explorer's Connection tab in Preferences (GitHub issue #94): which
serial port the PX-41CX is on.

Automatic, the default, finds the calculator by its USB ID each time, which
copes with it moving to another USB socket (the port's name follows the
socket on macOS). A port chosen by hand is for anything else.
"""

import customtkinter as ctk

from engine.px41_link import available_ports
from gui.common.contrast import SECONDARY_TEXT
from gui.common.fonts import font_for

AUTOMATIC = "Automatic"


class ConnectionPreferencesPage:
    """The Connection tab, for `config` (a PX41Config). `ports` lists the
    computer's serial ports; tests replace it."""

    title = "Connection"

    def __init__(self, config, ports=available_ports):
        self._config = config
        self._ports = ports

    def _options(self):
        current = self._config.serial_port
        ports = self._ports()
        if current and current not in ports:
            ports = [current] + ports  # a port that isn't plugged in now
        return [AUTOMATIC] + ports

    def build(self, tab):
        ctk.CTkLabel(tab, text="PX-41CX serial port:").pack(
            anchor="w", padx=8, pady=(12, 4)
        )
        self._port_var = ctk.StringVar(value=self._config.serial_port or AUTOMATIC)
        self._port_menu = ctk.CTkOptionMenu(
            tab, values=self._options(), variable=self._port_var
        )
        self._port_menu.pack(anchor="w", padx=8, pady=(0, 4), fill="x")
        ctk.CTkLabel(
            tab,
            text="Automatic finds the calculator by its USB ID.",
            justify="left",
            text_color=SECONDARY_TEXT,
            font=font_for("small"),
        ).pack(anchor="w", padx=8, pady=(0, 12))
        ctk.CTkButton(tab, text="Rescan Ports", command=self._rescan_ports).pack(
            anchor="w", padx=8
        )

    def _rescan_ports(self):
        self._port_menu.configure(values=self._options())

    def save(self):
        value = self._port_var.get()
        self._config.serial_port = "" if value == AUTOMATIC else value
