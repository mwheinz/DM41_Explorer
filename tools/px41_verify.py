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

Used by px41_capture.py, px41_send.py and px41_read_firmware.py. The dump
checks are the app's own, from engine/px41_link.py (#94), so the tools and
PX41_Explorer judge a dump the same way.
"""

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))

from engine.px41_link import differing_registers, dump_problems  # noqa: E402

# One register row: an address, then four 14-digit registers, separated by
# one space (the calculator) or two (a DM41), maybe with trailing spaces.
REGISTER_ROW = re.compile(r"[0-9a-fA-F]{1,3}(?: {1,2}[0-9a-fA-F]{14}){4} *")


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
    problems, memory = dump_problems(text)
    rows = sum(
        1 for line in re.split(r"\r\n|\n|\r", text) if REGISTER_ROW.fullmatch(line)
    )
    return DumpCheck(problems, memory, rows)


def compare_dumps(a, b):
    """Registers that differ between two parsed dumps: [(address, a, b)].
    The CPU's special registers are not compared (see
    engine.px41_link.differing_registers)."""
    return differing_registers(a, b)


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
