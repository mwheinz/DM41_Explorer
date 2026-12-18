"""
Getting and sending a PX-41CX's memory over its USB serial port (GitHub
issues #87 and #94), with the calculator's COM DUMP and COM LOAD.

The PX-41CX takes no commands: each transfer needs the user at the
calculator (switch on RUN, COM, then DUMP or LOAD), so both calls here wait
until the calculator acts, or until `cancel` is set. What #87 found about
the link, and how this module allows for it:

- Opening the port doesn't reset the calculator (7.1), so the port is only
  opened when a transfer starts, and closed when it ends.
- A DUMP is a header line `PX41`, register rows, the special-register lines
  (A, S, M) and `EOF`, sent in one burst after an empty line (7.2).
- LOAD answers `OK` once the register rows end, but checks nothing: a
  damaged line can still be answered `OK` (7.4). The only check is to DUMP
  again and compare (`load_differences`).
- LOAD changes the flags the HP-41 changes when it is turned on: flag 25
  (error ignore) was seen cleared (#94), so the check allows for every
  power-up flag (LOAD_POWER_UP_FLAGS). Cancelling LOAD on the calculator once it has
  started clears its memory (MEMORY LOST).
- When LOAD starts, the calculator sends `Waiting for data...`. Seen after
  the state went out, it means LOAD started too late to get it, so the
  state is sent again on the same port (#94); the user can click Send
  before choosing LOAD.
- Moving the RUN/FLASH switch takes the calculator off USB for a moment
  (#87, 2026-12-13), so a port that vanishes before any data arrives is
  looked for again rather than treated as an error.

No Tk, and no logging: like `memory/`, failures are raised as
PX41LinkError with a message for the user, and the GUI logs them once. The
port, the clock and the sleep are passed in, so tests can drive a fake
calculator (tests/test_px41_link.py).
"""

import os
import re
import time
from typing import Callable, List, Optional, Tuple

import serial
from serial.tools import list_ports

from memory import Memory, PX41CX

BAUD = 115200
PX41_USB_ID = (0x1A86, 0x7522)  # the WCH CH340 variant in the PX-41CX

# How long the port may stay quiet after `EOF` before the dump is taken as
# complete, and after the M: line when no `EOF` came.
IDLE_AFTER_EOF = 0.5
IDLE_WITHOUT_EOF = 3.0
# How long LOAD may take to answer OK once the calculator has said
# anything. A full memory goes out in well under a second at 115200 baud
# (7.4). Until it says something, the user may still be choosing LOAD, so
# the wait has no limit but Cancel.
OK_TIMEOUT = 10.0
# What the calculator sends when LOAD starts, and how often the state is
# sent again because LOAD started after it went out.
LOAD_PROMPT = b"Waiting for data"
MAX_RESENDS = 3
# How often to look for the port while the calculator is off USB.
PORT_POLL = 0.2
READ_TIMEOUT = 0.05

_LINE_BREAK = re.compile(r"\r\n|\n|\r")
# One register row: an address, then four 14-digit registers, separated by
# one space (the calculator) or two (a DM41), maybe with trailing spaces.
_REGISTER_ROW = re.compile(r"[0-9a-fA-F]{1,3}(?: {1,2}[0-9a-fA-F]{14}){4} *")
_SPECIAL_ROWS = {
    "A": re.compile(
        r"A: [0-9a-fA-F]{14} {1,2}B: [0-9a-fA-F]{14} {1,2}C: [0-9a-fA-F]{14} *"
    ),
    "S": re.compile(r"S: [0-9a-fA-F]{14} *"),
    "M": re.compile(
        r"M: [0-9a-fA-F]{14} {1,2}N: [0-9a-fA-F]{14} {1,2}G: [0-9a-fA-F]{2} *"
    ),
}


class PX41LinkError(Exception):
    """A transfer failed. The message is written for the user."""


class Cancelled(PX41LinkError):
    """The user cancelled the transfer."""


def find_port(explicit: Optional[str] = None) -> Optional[str]:
    """The calculator's port if it is there now, else None: `explicit` if
    that exists, or the first port with the PX-41CX's USB ID."""
    if explicit:
        return explicit if os.path.exists(explicit) else None
    for port in list_ports.comports():
        if (port.vid, port.pid) == PX41_USB_ID:
            return port.device
    return None


def available_ports() -> List[str]:
    """Every serial port on the computer, for choosing one by hand."""
    return sorted(port.device for port in list_ports.comports())


def open_port(path: str):
    """Opens `path` at 115200 8N1, no flow control, with DTR and RTS low
    (the calculator ignores them, 7.1)."""
    port = serial.Serial()
    port.port = path
    port.baudrate = BAUD
    port.bytesize = serial.EIGHTBITS
    port.parity = serial.PARITY_NONE
    port.stopbits = serial.STOPBITS_ONE
    port.xonxoff = False
    port.rtscts = False
    port.dsrdtr = False
    port.timeout = READ_TIMEOUT
    # Set before open() so pyserial applies them as the port opens.
    port.dtr = False
    port.rts = False
    port.open()
    return port


# -- Checking a dump --------------------------------------------------------


def dump_text(data: bytes) -> Optional[str]:
    """The dump in `data`, from its `PX41` line, with LF line endings and
    nothing before the header (the calculator sends an empty line first).
    None if there is no `PX41` line."""
    lines = _LINE_BREAK.split(data.decode("ascii", errors="replace"))
    start = next((i for i, line in enumerate(lines) if line.strip() == "PX41"), None)
    if start is None:
        return None
    kept = []
    for line in lines[start:]:
        kept.append(line)
        if line.strip() == "EOF":
            break
    return "\n".join(kept).rstrip("\n") + "\n"


def dump_problems(text: str) -> Tuple[List[str], Optional[Memory]]:
    """What is wrong with a dump's text, line by line, and its parse (None
    if the parser refuses it). A byte lost on the link almost always
    leaves a row the wrong shape, which the parser alone might accept."""
    lines = _LINE_BREAK.split(text)
    problems = []
    start = next((i for i, line in enumerate(lines) if line.strip() == "PX41"), None)
    if start is None:
        return ["there is no PX41 header line"], None
    last_address = -1
    specials = []
    for number, line in enumerate(lines[start + 1 :], start + 2):
        if line.strip() == "EOF":
            break
        if not line.strip():
            continue
        if _REGISTER_ROW.fullmatch(line):
            address = int(line.split()[0], 16)
            if address % 4:
                problems.append(f"line {number}: address {address:x} is not a row")
            if address <= last_address:
                problems.append(f"line {number}: address {address:x} out of order")
            last_address = address
            if specials:
                problems.append(f"line {number}: register row after the A: line")
            continue
        kind = line[:1]
        if kind in _SPECIAL_ROWS and _SPECIAL_ROWS[kind].fullmatch(line):
            specials.append(kind)
            continue
        problems.append(f"line {number}: malformed: {line[:40]!r}")
    if specials != ["A", "S", "M"]:
        problems.append(
            "the special-register lines are "
            f"{', '.join(specials) or 'missing'}, not A, S, M"
        )
    try:
        memory = Memory.from_string("\n".join(lines[start:]), profile=PX41CX)
    except Exception as e:  # the parser's own objection, whatever it is
        problems.append(f"it can't be read: {e}")
        memory = None
    return problems, memory


def differing_registers(a: Memory, b: Memory) -> List[Tuple[int, str, str]]:
    """The registers that differ between two states: [(address, a, b)],
    over every register either holds (a row a dump leaves out is zeros).
    The CPU's special registers are left out: they describe the calculator
    at the moment of the dump, and LOAD doesn't set them all (7.4)."""
    addresses = sorted(set(a._core_memory) | set(b._core_memory))
    return [
        (address, a.get_register(address).get_hex(), b.get_register(address).get_hex())
        for address in addresses
        if a.get_register(address) != b.get_register(address)
    ]


# The flags the HP-41 changes when it is turned on, which a PX-41CX's LOAD
# changes as well: it cleared flag 25 (error ignore) in #94's device tests.
# 11-20 and 22-25 are cleared and 26 (sound) is set at turn-on, 21 (printer
# enable) follows 55, and 45-55 are the system's own status flags. Any
# change in these is allowed for when a LOAD is checked; the user is told
# which changed.
LOAD_POWER_UP_FLAGS = tuple(range(11, 27)) + tuple(range(45, 56))


def load_differences(sent: Memory, received: Memory):
    """Compares a state sent with LOAD with the dump taken after it.
    Returns (differences, changed_flags): the registers that differ, as
    differing_registers() gives them, once the power-up flags are allowed
    for (LOAD_POWER_UP_FLAGS); and those of the power-up flags that
    changed."""
    expected = Memory.from_string(sent.to_string(), profile=sent.profile)
    flags = expected.status_registers
    after = received.status_registers
    changed = [n for n in LOAD_POWER_UP_FLAGS if flags.get_flag(n) != after.get_flag(n)]
    for n in changed:
        flags.set_flag(n, after.get_flag(n))
    return differing_registers(expected, received), changed


def load_text(memory: Memory) -> str:
    """`memory` as the text LOAD takes: a PX-41CX dump (header PX41, one
    space between registers, EOF), whatever layout it was opened in. The
    memory itself is left as it is."""
    copy = Memory.from_string(memory.to_string(), profile=memory.profile)
    copy.header = "PX41"
    return copy.to_string()


# -- The link ----------------------------------------------------------------


class PX41Link:
    """Transfers to and from the PX-41CX on `port` (a path), or on the port
    with its USB ID when `port` is empty.

    `cancel` is a callable returning True once the user has cancelled;
    each call checks it while it waits. `finder`, `opener`, `clock` and
    `sleep` default to the real port and time; tests replace them."""

    def __init__(
        self,
        port: Optional[str] = None,
        cancel: Callable[[], bool] = lambda: False,
        *,
        finder=find_port,
        opener=open_port,
        clock=time.monotonic,
        sleep=time.sleep,
    ):
        self.port = port or None
        self._cancel = cancel
        self._find = finder
        self._open = opener
        self._clock = clock
        self._sleep = sleep
        self.port_used = None
        """The port the last transfer used, once it was found."""

    def _check_cancel(self):
        if self._cancel():
            raise Cancelled("Cancelled.")

    def _open_when_present(self):
        """Waits for the port to appear, then opens it."""
        while True:
            self._check_cancel()
            path = self._find(self.port)
            if path:
                break
            self._sleep(PORT_POLL)
        self.port_used = path
        try:
            return self._open(path)
        except (OSError, serial.SerialException) as e:
            raise PX41LinkError(f"Could not open {path}: {e}") from e

    @staticmethod
    def _close(port):
        try:
            port.close()
        except (OSError, serial.SerialException):
            pass

    # -- DUMP -----------------------------------------------------------------

    def receive_dump(self) -> str:
        """Waits for the calculator's DUMP and returns its text (see
        dump_text), once it has checked out. The port is found again if
        it goes away before the dump starts."""
        while True:
            port = self._open_when_present()
            try:
                data = self._read_dump(port)
            finally:
                self._close(port)
            if data is not None:
                break
            # Gone before anything arrived: the switch moved, most likely.
            self._sleep(1.0)  # let the old device node go before looking again

        text = dump_text(data)
        if text is None:
            raise PX41LinkError(
                "What arrived wasn't a PX-41CX dump (no PX41 line). "
                "Choose COM, then DUMP, on the calculator."
            )
        problems, _ = dump_problems(text)
        if problems:
            raise PX41LinkError(
                "The dump arrived damaged, so it wasn't opened:\n\n"
                + "\n".join(problems[:5])
                + "\n\nDUMP again."
            )
        return text

    def _read_dump(self, port) -> Optional[bytes]:
        """The bytes of one dump, or None if the port went away before any
        arrived."""
        data = bytearray()
        last_data_at = None
        while True:
            self._check_cancel()
            try:
                chunk = port.read(4096)
            except (OSError, serial.SerialException) as e:
                if not data:
                    return None
                raise PX41LinkError(
                    f"The calculator went off USB during the dump: {e}. DUMP again."
                ) from e
            now = self._clock()
            if chunk:
                data += chunk
                last_data_at = now
                continue
            if last_data_at is None:
                continue
            quiet = now - last_data_at
            text = bytes(data)
            if re.search(rb"(?:^|[\r\n])EOF(?:\r\n|\n|\r|$)", text):
                if quiet >= IDLE_AFTER_EOF:
                    return text
            elif quiet >= IDLE_WITHOUT_EOF:
                # No EOF: done if the last special-register line came, else
                # the dump stopped short.
                if re.search(rb"(?:^|[\r\n])M: ", text):
                    return text
                raise PX41LinkError("The dump stopped before its end. DUMP again.")

    # -- LOAD -----------------------------------------------------------------

    def send_load(self, text: str) -> None:
        """Sends `text` (see load_text) to the calculator and waits for its
        OK. The calculator may be in COM LOAD already, or get there after
        the state went out: then it says `Waiting for data...`, and the
        state is sent again. An OK doesn't mean the state arrived intact:
        DUMP and compare to know (7.4)."""
        data = text.encode("ascii")
        port = self._open_when_present()
        try:
            port.reset_input_buffer()
            self._write(port, data)
            self._wait_for_ok(port, data)
        finally:
            self._close(port)

    @staticmethod
    def _write(port, data):
        try:
            port.write(data)
            port.flush()
        except (OSError, serial.SerialException) as e:
            raise PX41LinkError(
                f"The calculator went off USB while sending: {e}. "
                "Nothing may have been loaded; send again."
            ) from e

    def _wait_for_ok(self, port, data):
        received = bytearray()
        deadline = None  # set once the calculator says anything
        resends = 0
        while True:
            self._check_cancel()
            try:
                chunk = port.read(64)
            except (OSError, serial.SerialException) as e:
                raise PX41LinkError(
                    f"The calculator went off USB before answering: {e}."
                ) from e
            now = self._clock()
            if chunk:
                received += chunk
                if deadline is None:
                    deadline = now + OK_TIMEOUT
            if b"OK" in received:
                return
            if LOAD_PROMPT in received:
                # LOAD started after the state went out: it is waiting now.
                if resends == MAX_RESENDS:
                    raise PX41LinkError(
                        "The calculator kept starting LOAD again without "
                        "taking the state. Send again."
                    )
                resends += 1
                received.clear()
                self._write(port, data)
                deadline = self._clock() + OK_TIMEOUT
                continue
            if deadline is not None and now >= deadline:
                answer = bytes(received).strip()
                raise PX41LinkError(
                    "The calculator didn't answer OK"
                    + (f" (it sent {answer[:40]!r})" if answer else "")
                    + ". Was it waiting in COM LOAD?"
                )
