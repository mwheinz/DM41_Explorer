"""
Finding a calculator's serial port by its USB ID (GitHub issues #94 and
#106), against fake pyserial port lists.
"""

from types import SimpleNamespace
from unittest import mock

import pytest

from engine import px41_link
from engine.serial_manager import SerialManager
from engine.usb_ports import DM41L_USB_ID, PX41_USB_ID, all_ports, ports_with_id


def port(device, vid=None, pid=None):
    """A pyserial ListPortInfo, as far as the finders look at one."""
    return SimpleNamespace(device=device, vid=vid, pid=pid)


# What #106 recorded on each platform, plus ports with no USB ID.
DM41L_MAC = port("/dev/cu.usbserial-0001", 0x10C4, 0xEA60)
DM41L_LINUX = port("/dev/ttyUSB0", 0x10C4, 0xEA60)
DM41L_WINDOWS = port("COM4", 0x10C4, 0xEA60)
PX41_WINDOWS = port("COM3", 0x1A86, 0x7522)
BLUETOOTH = port("/dev/cu.Bluetooth-Incoming-Port")
BUILT_IN = port("/dev/ttyS0")
OTHER_USB = port("/dev/ttyACM0", 0x2341, 0x0043)


def test_the_recorded_ids():
    assert DM41L_USB_ID == (0x10C4, 0xEA60)
    assert PX41_USB_ID == (0x1A86, 0x7522)


@pytest.mark.parametrize(
    "ports, expected",
    [
        ([], []),
        ([BLUETOOTH, BUILT_IN, OTHER_USB, PX41_WINDOWS], []),
        ([BLUETOOTH, DM41L_MAC], ["/dev/cu.usbserial-0001"]),
        ([BUILT_IN, DM41L_LINUX], ["/dev/ttyUSB0"]),
        ([PX41_WINDOWS, DM41L_WINDOWS], ["COM4"]),
        (
            [port("/dev/ttyUSB1", 0x10C4, 0xEA60), BUILT_IN, DM41L_LINUX],
            ["/dev/ttyUSB0", "/dev/ttyUSB1"],
        ),
    ],
    ids=["none", "no-match", "macos", "linux", "windows", "several"],
)
def test_ports_with_the_dm41l_id(ports, expected):
    assert ports_with_id(DM41L_USB_ID, comports=lambda: ports) == expected


def test_all_ports_are_sorted():
    ports = [DM41L_LINUX, BUILT_IN, OTHER_USB]
    assert all_ports(comports=lambda: ports) == [
        "/dev/ttyACM0",
        "/dev/ttyS0",
        "/dev/ttyUSB0",
    ]


def test_pyserials_list_is_looked_up_when_called():
    """So a test that patches pyserial's list reaches the finders."""
    with mock.patch("serial.tools.list_ports.comports", return_value=[DM41L_MAC]):
        assert ports_with_id(DM41L_USB_ID) == ["/dev/cu.usbserial-0001"]


def test_the_serial_manager_finds_the_dm41l():
    with mock.patch(
        "serial.tools.list_ports.comports",
        return_value=[BLUETOOTH, DM41L_MAC, PX41_WINDOWS],
    ):
        assert SerialManager().find_dm41l_ports() == ["/dev/cu.usbserial-0001"]


def test_the_serial_manager_survives_a_failed_scan():
    with mock.patch("serial.tools.list_ports.comports", side_effect=OSError("no")):
        assert SerialManager().find_dm41l_ports() == []


def test_px41_explorer_still_finds_the_px41cx():
    with mock.patch(
        "serial.tools.list_ports.comports",
        return_value=[DM41L_WINDOWS, PX41_WINDOWS],
    ):
        assert px41_link.find_port() == "COM3"
        assert px41_link.available_ports() == ["COM3", "COM4"]


def test_px41_explorer_finds_nothing_without_the_px41cx():
    with mock.patch("serial.tools.list_ports.comports", return_value=[DM41L_MAC]):
        assert px41_link.find_port() is None
