"""Checks for PX-41CX transfers, which have no checksum of their own (#87).

On the PX-41CX's serial link, bytes are occasionally lost without warning
(one LOAD row and one firmware read so far). These helpers catch that:

- check_dump() checks a DUMP line by line against the layout the calculator
  writes, then parses it with the app's own parser. A lost byte almost always
  leaves a row the wrong shape.
- compare_dumps() compares the registers of two dumps, to check a dump
  against a second one, or a LOAD against a DUMP taken right after it.
- read_hex() and compare_images() read Intel hex firmware images and compare
  them, to check one firmware read against another.

Used by px41_capture.py, px41_send.py and px41_read_firmware.py.
"""

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from memory import Memory, PX41CX  # noqa: E402

# One register row: an address, then four 14-digit registers, separated by
# one space (the calculator) or two (a DM41), maybe with trailing spaces.
REGISTER_ROW = re.compile(r"[0-9a-fA-F]{1,3}(?: {1,2}[0-9a-fA-F]{14}){4} *")
SPECIAL_ROWS = {
    "A": re.compile(
        r"A: [0-9a-fA-F]{14} {1,2}B: [0-9a-fA-F]{14} {1,2}C: [0-9a-fA-F]{14} *"
    ),
    "S": re.compile(r"S: [0-9a-fA-F]{14} *"),
    "M": re.compile(
        r"M: [0-9a-fA-F]{14} {1,2}N: [0-9a-fA-F]{14} {1,2}G: [0-9a-fA-F]{2} *"
    ),
}


class DumpCheck:
    """The result of check_dump(): ok, the problems found, and the parse."""

    def __init__(self, problems, memory, register_rows):
        self.problems = problems
        self.memory = memory
        self.register_rows = register_rows

    @property
    def ok(self):
        return not self.problems and self.memory is not None

    def summary(self):
        if self.ok:
            return f"Dump is valid: {self.register_rows} register rows, parses cleanly."
        shown = self.problems[:8]
        more = len(self.problems) - len(shown)
        return (
            "DUMP IS INVALID:\n"
            + "\n".join(f"  {p}" for p in shown)
            + (f"\n  ... and {more} more" if more > 0 else "")
        )


def check_dump(text):
    """Check a dump's text (str or bytes), from its PX41 line on."""
    if isinstance(text, bytes):
        text = text.decode("ascii", errors="replace")
    lines = re.split(r"\r\n|\n|\r", text)
    problems = []
    # Skip anything before the header, as the calculator sends an empty line.
    start = next((i for i, line in enumerate(lines) if line.strip() == "PX41"), None)
    if start is None:
        return DumpCheck(["no PX41 header line"], None, 0)
    rows = 0
    last_address = -1
    specials = []
    for number, line in enumerate(lines[start + 1 :], start + 2):
        if line.strip() == "EOF":
            break
        if not line.strip():
            continue
        if REGISTER_ROW.fullmatch(line):
            rows += 1
            address = int(line.split()[0], 16)
            if address % 4:
                problems.append(
                    f"line {number}: address {address:x} is not a multiple of 4"
                )
            if address <= last_address:
                problems.append(f"line {number}: address {address:x} out of order")
            last_address = address
            if specials:
                problems.append(f"line {number}: register row after special registers")
            continue
        kind = line[:1]
        if kind in SPECIAL_ROWS and SPECIAL_ROWS[kind].fullmatch(line):
            specials.append(kind)
            continue
        problems.append(f"line {number}: malformed: {line[:70]!r}")
    if specials != ["A", "S", "M"]:
        problems.append(f"special-register lines are {specials}, expected A, S, M")
    memory = None
    try:
        memory = Memory.from_string("\n".join(lines[start:]), profile=PX41CX)
    except Exception as exc:  # the parser's own objection, whatever it is
        problems.append(f"the app's parser refuses it: {exc}")
    return DumpCheck(problems, memory, rows)


def compare_dumps(a, b):
    """Registers that differ between two parsed dumps: [(address, a, b)].

    Compares every register either dump holds (a row a dump leaves out is
    all zeros). The CPU's special registers (A, B, C, M, N, G, S) are not
    compared: they describe the calculator's state at the moment of the dump,
    and LOAD does not set them all (7.4)."""
    addresses = sorted(set(a._core_memory) | set(b._core_memory))
    return [
        (addr, a.get_register(addr).get_hex(), b.get_register(addr).get_hex())
        for addr in addresses
        if a.get_register(addr) != b.get_register(addr)
    ]


def describe_differences(differences, limit=10):
    if not differences:
        return ["All registers match."]
    out = [f"{len(differences)} REGISTERS DIFFER:"]
    for addr, x, y in differences[:limit]:
        out.append(f"  {addr:03x}: {x} -> {y}")
    if len(differences) > limit:
        out.append(f"  ... and {len(differences) - limit} more")
    return out


def read_hex(path):
    """An Intel hex file as {address: byte}, checking every record's checksum."""
    data = {}
    base = 0
    for number, line in enumerate(Path(path).read_text().splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        if not line.startswith(":"):
            raise ValueError(f"{path}, line {number}: not an Intel hex record")
        raw = bytes.fromhex(line[1:])
        if sum(raw) & 0xFF:
            raise ValueError(f"{path}, line {number}: bad checksum")
        length, address, kind = raw[0], (raw[1] << 8) | raw[2], raw[3]
        payload = raw[4 : 4 + length]
        if kind == 0x00:
            for i, byte in enumerate(payload):
                data[base + address + i] = byte
        elif kind == 0x01:
            break
        elif kind == 0x02:
            base = int.from_bytes(payload, "big") << 4
        elif kind == 0x04:
            base = int.from_bytes(payload, "big") << 16
        # 0x03 and 0x05 (start addresses) carry no data
    return data


def compare_images(a, b, size=0x20000, blank=0xFF):
    """Addresses below size where two images differ (a missing byte is blank)."""
    return [addr for addr in range(size) if a.get(addr, blank) != b.get(addr, blank)]
