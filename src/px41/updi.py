"""
Reading and writing a PX-41CX's flash over serial UPDI (GitHub issue #98,
step 6 of #87), through Microchip's pymcuprog.

With the calculator's switch on FLASH, its USB serial port reaches the
AVR's UPDI pin, as in #87's experiments (7.5, 7.6) with DxCore's prog.py,
which wraps its own copy of pymcuprog. What those found:

- Every UPDI session resets the AVR, and the firmware then clears the
  HP-41 memory and sets the clock to 2021-03-05 01:00. Dump the memory
  before, LOAD it after.
- The board is an AVR128DA32 or AVR128DA28. A session for the wrong one
  fails its device-ID check before touching flash.
- A read can silently lose bytes on a bad link (#87, 7.6): a read is
  refused unless it is exactly 128 KB, and callers compare two.
- The fuses are already as Paxer Labs sets them; this module never
  writes them.

Reads and writes go in CHUNK-byte pieces so the caller can show progress,
and a read can be cancelled between pieces. A write can't: once the chip
is erased, stopping would leave no firmware.

No Tk and no logging (pymcuprog logs through its own loggers): errors are
raised as UpdiError, a cancel as UpdiCancelled.
"""

FLASH_SIZE = 0x20000
CHUNK = 0x1000  # a multiple of the AVR128DA's 512-byte flash page
BAUD = 115200
# Tried in turn until one passes the device-ID check (#87, 7.5).
DEVICES = ("avr128da32", "avr128da28")
# pymcuprog's names (MemoryNames.FLASH, MemoryNameAliases.ALL).
FLASH = "flash"
ALL_MEMORIES = "all"


class UpdiError(Exception):
    """A UPDI session or transfer that failed."""


class UpdiCancelled(UpdiError):
    """The user cancelled a read."""


def _pymcuprog():
    """pymcuprog's backend, session config and serial connection, imported
    when first used, so the rest of the app starts without it."""
    from pymcuprog.backend import Backend, SessionConfig
    from pymcuprog.toolconnection import ToolSerialConnection

    return Backend(), SessionConfig, ToolSerialConnection


def check_device_models():
    """Loads pymcuprog's model of each chip in DEVICES, or raises UpdiError.
    pymcuprog imports them by name when a session starts, so a built app
    can be missing them and fail only at a flash; the built app's
    --smoke-test calls this (#103)."""
    from pymcuprog.deviceinfo.deviceinfo import getdeviceinfo

    for device in DEVICES:
        try:
            getdeviceinfo(device)
        except Exception as e:  # ImportError, or pymcuprog's own
            raise UpdiError(f"pymcuprog has no model of the {device}: {e}") from e


class _Settings:
    """What SessionConfig and ToolSerialConnection hold, for a fake
    backend passed in by a test."""

    def __init__(self, *args, **kwargs):
        self.args = args
        self.__dict__.update(kwargs)


class Updi:
    """One UPDI session with the calculator on `port`.

    `backend` defaults to pymcuprog's Backend; tests pass a fake with the
    same methods. `is_cancelled()` is checked between read chunks;
    `progress(done, total)` is called after each chunk."""

    def __init__(self, port, *, backend=None, is_cancelled=None, baud=BAUD):
        self.port = port
        self.baud = baud
        self.device = None
        self._is_cancelled = is_cancelled or (lambda: False)
        if backend is None:
            backend, self._SessionConfig, self._Connection = _pymcuprog()
        else:
            self._SessionConfig = self._Connection = _Settings
        self._backend = backend

    # -- Session --

    def open(self) -> str:
        """Connects and starts a session, finding which AVR the board has.
        Returns its name. This resets the calculator (see above)."""
        try:
            self._backend.connect_to_tool(
                self._Connection(serialport=self.port, baudrate=self.baud)
            )
        except Exception as e:
            raise UpdiError(
                f"Couldn't open {self.port} for flashing: {e}. Is the switch on "
                "FLASH, and the calculator plugged in?"
            ) from e
        errors = []
        for device in DEVICES:
            try:
                self._backend.start_session(self._SessionConfig(device))
                self._backend.read_device_id()
            except Exception as e:
                errors.append(f"{device}: {e}")
                self._end_session()
                continue
            self.device = device
            return device
        self.close()
        raise UpdiError(
            "The calculator didn't answer as an AVR128DA32 or DA28 ("
            + "; ".join(errors)
            + "). Is the switch on FLASH?"
        )

    def _end_session(self):
        try:
            self._backend.end_session()
        except Exception:
            pass  # the session is being dropped anyway

    def close(self):
        """Ends the session and lets the port go; safe to call twice."""
        self._end_session()
        try:
            self._backend.disconnect_from_tool()
        except Exception:
            pass

    def __enter__(self):
        self.open()
        return self

    def __exit__(self, *exc):
        self.close()

    # -- Flash --

    def read_flash(self, progress=None) -> bytes:
        """All 128 KB of flash. Refused unless every chunk came back whole."""
        data = bytearray()
        for offset in range(0, FLASH_SIZE, CHUNK):
            if self._is_cancelled():
                raise UpdiCancelled("Cancelled.")
            try:
                result = self._backend.read_memory(
                    memory_name=FLASH, offset_byte=offset, numbytes=CHUNK
                )
            except Exception as e:
                raise UpdiError(f"Reading flash at 0x{offset:05X} failed: {e}") from e
            chunk = bytes(result[0].data) if result else b""
            if len(chunk) != CHUNK:
                raise UpdiError(
                    f"Reading flash at 0x{offset:05X} returned {len(chunk)} bytes, "
                    f"not {CHUNK}: the link lost some. Read again."
                )
            data += chunk
            if progress:
                progress(len(data), FLASH_SIZE)
        return bytes(data)

    def write_flash(self, data, progress=None):
        """Erases the chip and writes all 128 KB of `data`. Can't be
        cancelled; check it afterwards by reading it back."""
        if len(data) != FLASH_SIZE:
            raise UpdiError(f"A PX-41CX image is {FLASH_SIZE // 1024} KB.")
        try:
            self._backend.erase(memory_name=ALL_MEMORIES)
        except Exception as e:
            raise UpdiError(f"Erasing the chip failed: {e}") from e
        for offset in range(0, FLASH_SIZE, CHUNK):
            try:
                self._backend.write_memory(
                    data=bytearray(data[offset : offset + CHUNK]),
                    memory_name=FLASH,
                    offset_byte=offset,
                )
            except Exception as e:
                raise UpdiError(
                    f"Writing flash at 0x{offset:05X} failed: {e}. The calculator "
                    "has no complete firmware now: flash the recovery image."
                ) from e
            if progress:
                progress(offset + CHUNK, FLASH_SIZE)
