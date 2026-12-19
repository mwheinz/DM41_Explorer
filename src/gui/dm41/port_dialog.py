"""
Modal dialog for choosing a serial port to connect to the DM41L. Ports with
the DM41L's USB ID come first, marked (#106).
"""

import platform
import customtkinter as ctk

from gui.common.dialog_common import build_dialog_button_row, fit_dialog, scaled
from gui.common.contrast import WARNING_TEXT

PLATFORM_SYSTEM = platform.system()

DIALOG_WIDTH = 420
DM41L_MARK = " (DM41L)"


def port_choices(ports, dm41l_ports) -> list:
    """The dialog's choices, as (label, port): the ports with the DM41L's
    USB ID first, marked, then the others, each in the order given."""
    marked = [(f"{port}{DM41L_MARK}", port) for port in dm41l_ports]
    return marked + [(port, port) for port in ports if port not in dm41l_ports]


def preselected_port(ports, dm41l_ports, default_port):
    """The port the dialog selects first: `default_port` if it is there,
    or else the first with the DM41L's USB ID, or else the first port."""
    if default_port and (default_port in ports or default_port in dm41l_ports):
        return default_port
    if dm41l_ports:
        return dm41l_ports[0]
    return ports[0] if ports else None


class PortSelectionDialog(ctk.CTkToplevel):
    """
    Blocking modal dialog that uses a dropdown menu to let the user pick
    a serial port (or rescan, or cancel). The result is available via
    `.result` after the dialog is closed (None if cancelled).
    """

    def __init__(
        self, master, serial_manager, default_port: str = None, message: str = None
    ):
        super().__init__(master)
        self.title("Connect to DM41L")
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        if PLATFORM_SYSTEM == "Darwin" and hasattr(master, "_menubar"):
            self.config(menu=master._menubar)

        self._serial_manager = serial_manager
        self.result = None
        self._default_port = default_port
        self._port_by_label = {}

        if message:
            ctk.CTkLabel(
                self,
                text=message,
                wraplength=scaled(DIALOG_WIDTH - 40),
                justify="left",
                text_color=WARNING_TEXT,
            ).pack(padx=16, pady=(16, 8), anchor="w")

        ctk.CTkLabel(self, text="Available serial ports:").pack(
            padx=16, pady=(4, 4), anchor="w"
        )

        self._selected_port = ctk.StringVar(value="")
        self._port_menu = ctk.CTkOptionMenu(self, variable=self._selected_port)
        self._port_menu.pack(padx=16, pady=(0, 20), fill="x")

        self._populate_ports()

        _, self._connect_button = build_dialog_button_row(
            self,
            primary_text="Connect",
            on_primary=self._on_connect,
            on_cancel=self._on_cancel,
            extra_buttons=[("Rescan", self._populate_ports)],
            pack_kwargs={"padx": 16, "pady": (0, 16), "fill": "x"},
        )

        self.protocol("WM_DELETE_WINDOW", self._on_cancel)

        # Fix the dialog to a constant width so short status messages don't
        # leave the buttons jammed together; height still adapts to whether
        # a message is shown.
        fit_dialog(self, DIALOG_WIDTH)

    def _populate_ports(self):
        """Refreshes the dropdown options with current available ports."""
        ports = self._serial_manager.get_available_ports()
        dm41l_ports = self._serial_manager.find_dm41l_ports()
        choices = port_choices(ports, dm41l_ports)
        self._port_by_label = dict(choices)

        if not choices:
            self._port_menu.configure(values=["No ports found"], state="disabled")
            self._selected_port.set("")
            return

        self._port_menu.configure(
            values=[label for label, _ in choices], state="normal"
        )
        preselect = preselected_port(ports, dm41l_ports, self._default_port)
        label = next(label for label, port in choices if port == preselect)
        self._selected_port.set(label)

    def _on_connect(self):
        port = self._port_by_label.get(self._selected_port.get())
        if port:
            self.result = port
            self.grab_release()
            self.destroy()

    def _on_cancel(self):
        self.result = None
        self.grab_release()
        self.destroy()
