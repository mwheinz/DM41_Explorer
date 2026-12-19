"""Tests for px41/updi.py (#98): flash reads and writes over serial UPDI,
with a fake in place of pymcuprog's Backend."""

import pytest

from px41.updi import CHUNK, DEVICES, FLASH_SIZE, Updi, UpdiCancelled, UpdiError


class Result:
    def __init__(self, data):
        self.data = data


class FakeBackend:
    """pymcuprog's Backend for a calculator whose AVR is `device`."""

    def __init__(self, device="avr128da32", flash=None):
        self.device = device
        self.flash = bytearray(flash or bytes(range(256)) * (FLASH_SIZE // 256))
        self.calls = []
        self.session = None
        self.short_at = None
        self.connect_error = None

    def connect_to_tool(self, connection):
        self.calls.append(("connect", connection.serialport, connection.baudrate))
        if self.connect_error:
            raise self.connect_error

    def disconnect_from_tool(self):
        self.calls.append(("disconnect",))

    def start_session(self, config):
        self.session = config.args[0]

    def read_device_id(self):
        if self.session != self.device:
            raise RuntimeError("Device ID mismatch")
        return b"\x09\x97\x1e"

    def end_session(self):
        self.calls.append(("end", self.session))
        self.session = None

    def read_memory(self, memory_name, offset_byte, numbytes):
        assert memory_name == "flash"
        data = self.flash[offset_byte : offset_byte + numbytes]
        if offset_byte == self.short_at:
            data = data[:-3]
        return [Result(bytearray(data))]

    def erase(self, memory_name):
        self.calls.append(("erase", memory_name))
        self.flash[:] = b"\xff" * FLASH_SIZE

    def write_memory(self, data, memory_name, offset_byte):
        assert memory_name == "flash"
        self.flash[offset_byte : offset_byte + len(data)] = data


def test_open_finds_which_avr_the_board_has():
    backend = FakeBackend(device="avr128da28")
    with Updi("/dev/fake", backend=backend) as updi:
        assert updi.device == "avr128da28"
    assert backend.calls[0] == ("connect", "/dev/fake", 115200)
    assert ("end", "avr128da32") in backend.calls, "the DA32 tried first"
    assert backend.calls[-1] == ("disconnect",)


def test_a_board_that_answers_as_neither_is_refused():
    backend = FakeBackend(device="attiny416")
    with pytest.raises(UpdiError, match="AVR128DA32 or DA28"):
        Updi("/dev/fake", backend=backend).open()
    assert backend.calls[-1] == ("disconnect",)
    assert set(DEVICES) == {"avr128da32", "avr128da28"}


def test_a_port_that_will_not_open_says_to_check_the_switch():
    backend = FakeBackend()
    backend.connect_error = OSError("busy")
    with pytest.raises(UpdiError, match="switch on\\s+FLASH"):
        Updi("/dev/fake", backend=backend).open()


def test_read_flash_reads_all_of_it_with_progress():
    backend = FakeBackend()
    seen = []
    with Updi("/dev/fake", backend=backend) as updi:
        data = updi.read_flash(lambda done, total: seen.append((done, total)))
    assert data == bytes(backend.flash)
    assert seen[0] == (CHUNK, FLASH_SIZE) and seen[-1] == (FLASH_SIZE, FLASH_SIZE)


def test_a_read_that_lost_bytes_is_refused():
    """#87, 7.6: a bad link drops bytes without an error."""
    backend = FakeBackend()
    backend.short_at = 5 * CHUNK
    with Updi("/dev/fake", backend=backend) as updi:
        with pytest.raises(UpdiError, match="0x05000 returned"):
            updi.read_flash()


def test_a_read_can_be_cancelled():
    cancelled = iter([False, False, True])
    with Updi(
        "/dev/fake", backend=FakeBackend(), is_cancelled=lambda: next(cancelled)
    ) as updi:
        with pytest.raises(UpdiCancelled):
            updi.read_flash()


def test_write_flash_erases_then_writes_everything_and_never_the_fuses():
    backend = FakeBackend()
    image = bytes(reversed(range(256))) * (FLASH_SIZE // 256)
    with Updi("/dev/fake", backend=backend) as updi:
        updi.write_flash(image)
    assert bytes(backend.flash) == image
    assert ("erase", "all") in backend.calls


def test_write_flash_wants_a_whole_image():
    with Updi("/dev/fake", backend=FakeBackend()) as updi:
        with pytest.raises(UpdiError, match="128 KB"):
            updi.write_flash(b"\x00" * 100)


def test_pymcuprog_has_a_model_of_each_chip():
    """The built app's --smoke-test runs this (#103)."""
    pytest.importorskip("pymcuprog")
    from px41.updi import check_device_models

    check_device_models()


def test_a_missing_chip_model_is_an_updi_error(monkeypatch):
    pytest.importorskip("pymcuprog")
    from pymcuprog.deviceinfo import deviceinfo

    from px41.updi import check_device_models

    def missing(name):
        raise ModuleNotFoundError(f"No module named '{name}'")

    monkeypatch.setattr(deviceinfo, "getdeviceinfo", missing)
    with pytest.raises(UpdiError, match="no model of the avr128da32"):
        check_device_models()
