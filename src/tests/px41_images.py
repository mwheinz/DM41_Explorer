"""Synthetic PX-41CX firmware images for tests (GitHub issues #96, #97).

Real firmware is Paxer Labs' and HP's copyrighted work, so the tests build
images with the same layout: the stock ROM slot table (a few user modules,
with the page and XROM clashes stock firmware has), the Info block, the
version and build strings, a date table and a font.
"""

from px41 import Firmware, pack_rom
from px41 import firmware as fw

USER_MODULES = {
    # slot: (page, bank, bank group, module group, name, xrom, functions)
    6: (0x8, 1, 2, 1, "AdvL1 ", 22, 64),
    7: (0x9, 1, 2, 1, "AdvU1 ", 24, 57),
    8: (0x9, 2, 2, 1, "AdvU2 ", 0, 0),
    9: (0xA, 1, 0, 2, "Math1D", 1, 46),
    12: (0xD, 1, 0, 5, "Zenrom", 5, 13),
    15: (0xA, 1, 0, 7, "Circui", 6, 64),
    16: (0xB, 1, 0, 8, "Standa", 5, 64),
}


def rom(xrom, functions, seed=0):
    """A ROM image: XROM number and function count first, as a module's
    is, then words that use all ten bits."""
    return [xrom, functions] + [(seed + i * 37) & 0x3FF for i in range(2, 4096)]


def image(version="0.905", language="English", info=True, built=True):
    """A firmware image laid out as the real ones are, for `version`."""
    data = bytearray([0xFF]) * fw.FLASH_SIZE
    data[0:4] = b"\x0c\x94\x7b\x0f"
    names = bytearray()
    for index in range(fw.SLOT_COUNT):
        entry = b"\xff" * 4
        name = "EMPTY "
        if index in fw.SYSTEM_SLOTS:
            page, bank = fw.SYSTEM_LAYOUT[index]
            entry = bytes([page, bank - 1, 1 if index >= 3 else 0, 0])
            name = ("XNUT0", "XNUT1", "XNUT2", "CXFUN0", "TIMER", "CXFUN1")[index]
        elif index in USER_MODULES:
            page, bank, bank_group, module_group, name, xrom, fns = USER_MODULES[index]
            entry = bytes([page, bank - 1, bank_group, module_group])
            start = fw.ROM_ADDRESSES[index]
            data[start : start + fw.ROM_IMAGE_SIZE] = pack_rom(rom(xrom, fns, index))
        data[fw.SLOT_TABLE + 4 * index : fw.SLOT_TABLE + 4 * index + 4] = entry
        names += name.ljust(6).encode() + b"\x00"
    data[fw.SLOT_NAMES : fw.SLOT_NAMES + len(names)] = names
    address = fw.INFO_LINES_BY_VERSION.get(version, 0xF8E4)
    if info:
        lines = [
            b"\x1a" + b"\x1b" * 29 + b"\x19",
            b"| Built by: Me!".ljust(30) + b"|",
            b"| If found: someone".ljust(30) + b"|",
            b"\x17" + b"\x1b" * 29 + b"\x18",
        ]
        data[address : address + 128] = b"".join(line + b"\x00" for line in lines)
    tail = (b"BUILT: Apr 16 2026 16:50:52\x00" if built else b"") + b"VER: "
    tail += version.encode() + b"\x00"
    data[address + 128 : address + 128 + len(tail)] = tail
    dates = fw.DATE_TABLES[language] if language else fw.DAY_TABLES["English"]
    data[0xF98B : 0xF98B + len(dates)] = dates
    data[0x4000 : 0x4000 + len(fw.FONTS["normal"])] = fw.FONTS["normal"]
    return Firmware(data)


def mod_file(title, pages, hardware=0, page_count=None):
    """A MOD1 module file (#100). `pages` are (name, placement, page group,
    bank, bank group, words) and an optional RAM flag; words default to a
    ROM whose seed is the page's position."""
    from px41 import mod_file as mf

    header = bytearray(mf.HEADER_SIZE)
    header[: len(mf.MAGIC)] = mf.MAGIC
    header[mf.TITLE_AT : mf.TITLE_AT + len(title)] = title.encode("latin-1")
    header[mf.HARDWARE_AT] = hardware
    header[mf.PAGE_COUNT_AT] = len(pages) if page_count is None else page_count
    data = bytes(header)
    for n, spec in enumerate(pages):
        name, placement, page_group, bank, bank_group, words, *ram = spec
        record = bytearray(mf.PAGE_SIZE)
        record[: len(name)] = name.encode("latin-1")
        record[mf.FIELDS_AT : mf.FIELDS_AT + 5] = bytes(
            [placement, page_group, bank, bank_group, 1 if ram and ram[0] else 0]
        )
        words = words or rom(20 + n, 10, seed=n)
        record[mf.IMAGE_AT : mf.IMAGE_AT + mf.PACKED_SIZE] = mf.pack_mod_image(words)
        data += bytes(record)
    return data
