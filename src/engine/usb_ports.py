"""
Serial ports and the USB IDs behind them (GitHub issues #94 and #106).

A calculator's USB-serial chip has a USB ID (vendor:product) that pyserial
reports on macOS, Linux and Windows alike, while the port's name differs
from one computer to the next. The apps find their calculator by that ID:
PX41_Explorer the PX-41CX's CH340 (engine/px41_link.py), DM41_Explorer
the DM41L's CP2102 (engine/serial_manager.py).

An ID is the chip maker's, not the calculator's, so other devices can share
it: the DM41L's is Silicon Labs' generic CP2102 ID. A match only says a
port could be the calculator; the caller confirms it by talking to it.

No Tk and no logging. `comports` is pyserial's port list unless a test
passes its own.
"""

from typing import Callable, Iterable, List, Optional, Tuple

from serial.tools import list_ports

UsbId = Tuple[int, int]
"""A USB vendor ID and product ID."""

DM41L_USB_ID: UsbId = (0x10C4, 0xEA60)
"""The DM41L's USB-serial chip, a Silicon Labs CP2102, recorded on macOS,
Linux and Windows in #106. It is Silicon Labs' generic ID."""

PX41_USB_ID: UsbId = (0x1A86, 0x7522)
"""The WCH CH340 variant in the PX-41CX (#94)."""


def _ports(comports: Optional[Callable[[], Iterable]]) -> Iterable:
    # Looked up at call time, so a test that patches
    # serial.tools.list_ports.comports reaches this too.
    return (comports or list_ports.comports)()


def all_ports(comports: Optional[Callable[[], Iterable]] = None) -> List[str]:
    """Every serial port on the computer, sorted by name."""
    return sorted(port.device for port in _ports(comports))


def ports_with_id(
    usb_id: UsbId, comports: Optional[Callable[[], Iterable]] = None
) -> List[str]:
    """The ports whose USB ID is `usb_id`, sorted by name. Ports that
    aren't USB (a Bluetooth or built-in serial port) have no ID and never
    match."""
    return sorted(
        port.device for port in _ports(comports) if (port.vid, port.pid) == usb_id
    )
