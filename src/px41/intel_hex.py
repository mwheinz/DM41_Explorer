"""
Intel HEX for PX-41CX firmware images (GitHub issue #96).

A PX-41CX's flash is 128 KB. Its firmware comes as Intel HEX in two
layouts, and both must read the same:

- Paxer Labs' releases: 16-byte records with extended *segment* address
  records (type 02), CRLF line ends, and gaps where the image defines
  nothing.
- prog.py's read-backs: 16-byte records with extended *linear* address
  records (type 04) and LF line ends, covering all 128 KB.

So an image is its bytes plus which addresses the file defined. Writing
uses the read-back layout (linear records, LF) and keeps the gaps of the
file that was read, so an image saved unchanged holds the same bytes at the
same addresses as its source, whatever its layout.

No Tk and no logging: errors are raised as HexError.
"""

FLASH_SIZE = 0x20000
BLANK = 0xFF
RECORD_LENGTH = 16

DATA = 0x00
END_OF_FILE = 0x01
EXTENDED_SEGMENT_ADDRESS = 0x02
START_SEGMENT_ADDRESS = 0x03
EXTENDED_LINEAR_ADDRESS = 0x04
START_LINEAR_ADDRESS = 0x05


class HexError(ValueError):
    """A file that isn't Intel HEX, is damaged, or doesn't fit the flash."""


def read(text: str, size: int = FLASH_SIZE):
    """Parses Intel HEX `text` into (data, defined): `size` bytes of flash,
    BLANK where the file says nothing, and a bytearray holding 1 at every
    address the file defines."""
    data = bytearray([BLANK]) * size
    defined = bytearray(size)
    base = 0
    ended = False
    for number, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        if ended:
            raise HexError(f"Line {number}: data after the end-of-file record.")
        record = _record(line, number)
        kind, address, payload = record[3], record[1] << 8 | record[2], record[4:-1]
        if kind == DATA:
            start = base + address
            end = start + len(payload)
            if end > size:
                raise HexError(
                    f"Line {number}: data at 0x{start:05X} runs past the "
                    f"{size // 1024} KB flash."
                )
            data[start:end] = payload
            defined[start:end] = b"\x01" * len(payload)
        elif kind == END_OF_FILE:
            ended = True
        elif kind == EXTENDED_SEGMENT_ADDRESS:
            base = _address_payload(payload, number) << 4
        elif kind == EXTENDED_LINEAR_ADDRESS:
            base = _address_payload(payload, number) << 16
        elif kind in (START_SEGMENT_ADDRESS, START_LINEAR_ADDRESS):
            pass  # a start address means nothing to the flash
        else:
            raise HexError(f"Line {number}: unknown record type {kind:02X}.")
    if not ended:
        raise HexError("The file ends without an end-of-file record; is it cut short?")
    return data, defined


def _record(line: str, number: int) -> bytes:
    if not line.startswith(":"):
        raise HexError(f"Line {number} isn't an Intel HEX record.")
    try:
        record = bytes.fromhex(line[1:])
    except ValueError:
        raise HexError(f"Line {number} holds something other than hex digits.")
    if len(record) < 5 or len(record) != record[0] + 5:
        raise HexError(f"Line {number} has the wrong length.")
    if sum(record) & 0xFF:
        raise HexError(f"Line {number} fails its checksum.")
    return record


def _address_payload(payload: bytes, number: int) -> int:
    if len(payload) != 2:
        raise HexError(f"Line {number}: an address record needs 2 bytes.")
    return payload[0] << 8 | payload[1]


def write(data, defined) -> str:
    """Formats the defined bytes of `data` as Intel HEX: 16-byte records,
    aligned to 16, an extended linear address record before each 64 KB
    that holds data, and an end-of-file record. LF line ends."""
    lines = []
    upper = None
    for start in range(0, len(data), RECORD_LENGTH):
        chunk_end = min(start + RECORD_LENGTH, len(data))
        position = start
        while position < chunk_end:
            if not defined[position]:
                position += 1
                continue
            run_end = position
            while run_end < chunk_end and defined[run_end]:
                run_end += 1
            if position >> 16 != upper:
                upper = position >> 16
                lines.append(
                    _format(EXTENDED_LINEAR_ADDRESS, 0, upper.to_bytes(2, "big"))
                )
            lines.append(
                _format(DATA, position & 0xFFFF, bytes(data[position:run_end]))
            )
            position = run_end
    lines.append(_format(END_OF_FILE, 0, b""))
    return "\n".join(lines) + "\n"


def _format(kind: int, address: int, payload: bytes) -> str:
    record = bytes([len(payload), address >> 8, address & 0xFF, kind]) + payload
    checksum = -sum(record) & 0xFF
    return ":" + (record + bytes([checksum])).hex().upper()
