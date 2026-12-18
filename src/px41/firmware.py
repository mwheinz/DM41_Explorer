"""
PX-41CX firmware images (GitHub issue #96, step 4 of #87): read them, and
patch the parts a user may change.

The firmware is one 128 KB AVR flash image (Intel HEX, intel_hex.py). The
HP-41 side of it, found in #87 (7.5) and px41cx-utility's source:

- A ROM slot table at SLOT_TABLE: 18 slots of four bytes (page, bank - 1,
  bank group, module group; FF in an empty slot), the same in every release
  from 0.901 to 0.960. Slots 0-5 hold the HP-41CX's own ROMs, slots 6-17
  user modules. Each slot has a 6-character name at SLOT_NAMES.
- Each user slot's ROM image at a fixed address (ROM_ADDRESSES): 4,096
  10-bit words packed in 5,120 bytes, the low 8 bits of every word first,
  then the top 2 bits four words to a byte (pack_rom).
- Four Info menu lines of 31 characters, each with a closing NUL, at an
  address that moved between releases (INFO_LINES_BY_VERSION).
- The names of the months and days for the date display, in one of six
  languages; from 0.903 on, in one table (DATE_TABLES).
- The power-off image (splash.py, #102): run-length encoded at SPLASH
  before 0.904, display blocks in three pieces from 0.904 on.

Modules are plugged in and ejected on the calculator (ROMS menu), not in
the firmware: the table says which modules are *available* (#87, 7.3).

No Tk and no logging, like memory/: errors are raised as FirmwareError,
which the GUI catches and logs once.
"""

from dataclasses import dataclass
from pathlib import Path

from memory import atomic_write_text

from . import intel_hex
from . import splash as _splash

FLASH_SIZE = intel_hex.FLASH_SIZE
# The AVR's reset vector, a JMP, opens every image.
MAGIC = b"\x0c\x94"
VERSION_PREFIX = b"VER: "
BUILT_PREFIX = b"BUILT: "

SLOT_TABLE = 0xF800
SLOT_COUNT = 18
SLOT_ENTRY = 4
SLOT_NAMES = SLOT_TABLE + SLOT_COUNT * SLOT_ENTRY  # 0xF848
NAME_LENGTH = 6  # plus a NUL
EMPTY = 0xFF
EMPTY_NAME = "EMPTY "
SYSTEM_SLOTS = range(0, 6)
USER_SLOTS = range(6, 18)
# Pages the HP-41CX's own ROMs use: a user module may not go there.
SYSTEM_PAGES = (0, 1, 2, 3, 5)
# Where a module goes unless the user says otherwise: the HP-41's plug-in
# ports. Pages 4, 6 and 7 (service ROMs, printer, HP-IL) may be chosen by
# hand (USER_PAGES). Tested on a PX-41CX (#100): a module works on 6 and 7,
# except the PPC ROM, which crashes CAT 2 there (it works on 8-F). Page 4
# has no function table, so the OS never finds an ordinary module's
# functions there; modules written for it (Library#4, OS4 with its two
# banks, HP's service ROM) do run there.
MODULE_PAGES = tuple(range(0x8, 0x10))
USER_PAGES = tuple(p for p in range(0x10) if p not in SYSTEM_PAGES)
SERVICE_PAGE = 4
# (page, bank) of system slots 0-5 in every release (XNUT0-2, CXFUN0,
# TIMER, CXFUN1).
SYSTEM_LAYOUT = ((0, 1), (1, 1), (2, 1), (3, 1), (5, 1), (5, 2))

# Where each slot's ROM image lies. The system slots (0-5) are packed
# differently (they overlap at 5,120 bytes each), so only user slots are
# decoded.
ROM_ADDRESSES = (
    0x8000, 0x9400, 0xAB00, 0xBC00, 0xD000, 0xE400,
    0x10000, 0x11400, 0x12800, 0x13C00, 0x15000, 0x16400,
    0x18000, 0x19400, 0x1A800, 0x1BC00, 0x1D000, 0x1E400,
)  # fmt: skip
ROM_WORDS = 4096
ROM_IMAGE_SIZE = ROM_WORDS + ROM_WORDS // 4  # 5,120 bytes
ROM_FILE_SIZE = ROM_WORDS * 2  # a .ROM file: big-endian 16-bit words
SPLASH = 0x1F800

INFO_LINE_COUNT = 4
INFO_LINE_LENGTH = 31
INFO_LINE_STRIDE = INFO_LINE_LENGTH + 1
# The calculator's box-drawing characters, which stock Info lines 1 and 4
# use for a border, as the Unicode characters that look like them, so the
# Firmware window can show and keep the border (#98).
BOX_CHARACTERS = {0x17: "└", 0x18: "┘", 0x19: "┐", 0x1A: "┌", 0x1B: "─"}
_BOX_BYTES = {char: code for code, char in BOX_CHARACTERS.items()}
# Found in every public image (#96). px41cx-utility knows only 0.905's
# address and otherwise writes at 0xF8C6, which in 0.904 and 0.960 holds
# other data, so it corrupts those images (#87, 7.5). A version not listed
# here can't have its Info lines changed.
INFO_LINES_BY_VERSION = {
    "0.901": 0xF8C6,
    "0.902": 0xF8C6,
    "0.903": 0xF8C6,
    "0.904": 0xF8E4,
    "0.905": 0xF8E4,
    "0.960": 0xFA99,
}

_MONTHS = {
    "English": "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC",
    "French": "JAN FEV MAR AVR MAI JUN JUL AOU SEP OCT NOV DEC",
    "Spanish": "ENE FEB MAR ABR MAY JUN JUL AGO SEP OCT NOV DEC",
    "German": "JAN FEB MAR APR MAI JUN JUL AUG SEP OKT NOV DEZ",
    "Italian": "GEN FEB MAR APR MAG GIU LUG AGO SET OTT NOV DIC",
    "Portuguese": "JAN FEV MAR ABR MAI JUN JUL AGO SET OCT NOV DEZ",
}
_DAYS = {
    "English": "SUN MON TUE WED THU FRI SAT",
    "French": "DIM LUN MAR MER JEU VEN SAM",
    "Spanish": "DOM LUN MAR MIE JUE VIE SAB",
    "German": "SON MON DIE MIT DON FRE SAM",
    "Italian": "DOM LUN MAR MER GIO VEN SAB",
    "Portuguese": "DOM SEG TER QUA QUI SEX SAB",
}


def _names(text: str) -> bytes:
    return b"".join(name.encode("ascii") + b"\x00" for name in text.split())


LANGUAGES = tuple(_MONTHS)
# From 0.903 on, months then days in one table; it can be changed.
DATE_TABLES = {lang: _names(_MONTHS[lang] + " " + _DAYS[lang]) for lang in LANGUAGES}
# Before, the days stand alone: the language can be read, not changed.
DAY_TABLES = {lang: _names(_DAYS[lang]) for lang in LANGUAGES}

# A stretch of each font as px41cx-utility recognises it.
FONTS = {
    "normal": bytes.fromhex(
        "005fff07a0057807fef03e00f03fffbd2aaa0af555ffd400502b40bfc2"
        "f007c0bcff007cabc0a05f80001fffffffff"
    ),
    "14-segment": bytes.fromhex(
        "005fff07a0057807fef03e00f03fffbd2aaa0affffffd400502b40bfc2"
        "f007c0bcff007cabc0a0ff80006ffff9f6aa"
    ),
}


class FirmwareError(ValueError):
    """An image that isn't PX-41CX firmware, or a change it can't take."""


@dataclass(frozen=True)
class Slot:
    """One entry of the ROM slot table. `bank` counts from 1, as the
    calculator's ROMS menu does. `xrom` and `function_count` come from the
    first two words of a user slot's ROM image; None for system slots and
    empty ones."""

    index: int
    page: int
    bank: int
    bank_group: int
    module_group: int
    name: str
    xrom: int = None
    function_count: int = None

    @property
    def empty(self) -> bool:
        return self.page == EMPTY

    @property
    def system(self) -> bool:
        return self.index in SYSTEM_SLOTS


@dataclass(frozen=True)
class Difference:
    """A run of addresses [start, end) where two images differ, and what
    lies there."""

    start: int
    end: int
    region: str


# -- ROM images -----------------------------------------------------------------


def pack_rom(words) -> bytes:
    """Packs 4,096 10-bit words as the firmware stores them: the low byte
    of every word, then the top two bits of four words to a byte, the first
    word in the lowest bits."""
    words = list(words)
    if len(words) != ROM_WORDS:
        raise FirmwareError(f"A ROM holds {ROM_WORDS} words, not {len(words)}.")
    if any(not 0 <= w <= 0x3FF for w in words):
        raise FirmwareError("A ROM word has more than 10 bits.")
    packed = bytearray(w & 0xFF for w in words)
    for i in range(0, ROM_WORDS, 4):
        packed.append(sum(((words[i + k] >> 8) & 3) << (2 * k) for k in range(4)))
    return bytes(packed)


def unpack_rom(packed) -> list:
    """The 4,096 words of a ROM image packed by pack_rom()."""
    if len(packed) != ROM_IMAGE_SIZE:
        raise FirmwareError(f"A packed ROM is {ROM_IMAGE_SIZE} bytes.")
    return [
        ((packed[ROM_WORDS + i // 4] >> (2 * (i % 4))) & 3) << 8 | packed[i]
        for i in range(ROM_WORDS)
    ]


def page_warning(page: int, names) -> str:
    """Why `names` (slot or page names) may not work on `page`: empty
    unless it is page 4, where an ordinary module's functions are never
    found (#100). Callers leave out pages written for page 4."""
    names = list(names)
    if page != SERVICE_PAGE or not names:
        return ""
    return (
        f"{', '.join(names)} on page 4: the HP-41 never looks for functions "
        "on page 4, so a module's functions there won't be found. Page 4 is "
        "for modules written for it, such as OS4 and Library#4."
    )


def read_rom_file(data: bytes) -> list:
    """The words of a .ROM file: 4,096 big-endian 16-bit words, each
    holding 10 bits."""
    if len(data) != ROM_FILE_SIZE:
        raise FirmwareError(
            f"A .ROM file is {ROM_FILE_SIZE} bytes (one 4K page); this one is "
            f"{len(data)}."
        )
    words = [data[i] << 8 | data[i + 1] for i in range(0, ROM_FILE_SIZE, 2)]
    if any(w > 0x3FF for w in words):
        raise FirmwareError("This isn't an HP-41 ROM: a word has more than 10 bits.")
    return words


def rom_file_bytes(words) -> bytes:
    """A .ROM file holding `words` (the reverse of read_rom_file)."""
    pack_rom(words)  # checks them
    return b"".join(w.to_bytes(2, "big") for w in words)


def load_rom_file(path) -> list:
    """read_rom_file() for the file at `path`."""
    return read_rom_file(Path(path).read_bytes())


# -- The image ------------------------------------------------------------------


class Firmware:
    """A PX-41CX firmware image: its flash bytes and the addresses its file
    defined (see intel_hex.py)."""

    def __init__(self, data, defined=None):
        if len(data) != FLASH_SIZE:
            raise FirmwareError(f"A PX-41CX image is {FLASH_SIZE // 1024} KB.")
        self.data = bytearray(data)
        self.defined = (
            bytearray(defined)
            if defined is not None
            else bytearray(b"\x01" * FLASH_SIZE)
        )
        if bytes(self.data[: len(MAGIC)]) != MAGIC or self._find(VERSION_PREFIX) < 0:
            raise FirmwareError("This doesn't look like PX-41CX firmware.")

    @classmethod
    def from_hex(cls, text: str) -> "Firmware":
        try:
            data, defined = intel_hex.read(text)
        except intel_hex.HexError as e:
            raise FirmwareError(str(e)) from e
        return cls(data, defined)

    @classmethod
    def from_file(cls, path) -> "Firmware":
        try:
            text = Path(path).read_text(encoding="ascii")
        except UnicodeDecodeError:
            raise FirmwareError("This isn't an Intel HEX file.")
        return cls.from_hex(text)

    def to_hex(self) -> str:
        return intel_hex.write(self.data, self.defined)

    def save(self, path):
        atomic_write_text(path, self.to_hex())

    def copy(self) -> "Firmware":
        return Firmware(self.data, self.defined)

    # -- Low level --

    def _find(self, pattern: bytes) -> int:
        return self.data.find(pattern)

    def _string(self, address: int) -> bytes:
        end = self.data.find(0, address)
        return bytes(self.data[address : end if end >= 0 else len(self.data)])

    def _put(self, address: int, payload: bytes):
        self.data[address : address + len(payload)] = payload
        self.defined[address : address + len(payload)] = b"\x01" * len(payload)

    # -- What the image is --

    @property
    def version(self) -> str:
        """The firmware's version, e.g. "0.905"."""
        found = self._find(VERSION_PREFIX)
        return self._string(found + len(VERSION_PREFIX)).decode("ascii", "replace")

    @property
    def built(self) -> str:
        """When the firmware was built, e.g. "Apr 16 2026 16:50:52"; None in
        releases before 0.904, which don't say."""
        found = self._find(BUILT_PREFIX)
        if found < 0:
            return None
        return self._string(found + len(BUILT_PREFIX)).decode("ascii", "replace")

    @property
    def font(self) -> str:
        """ "normal" or "14-segment"; None if neither is recognised."""
        for name, pattern in FONTS.items():
            if self._find(pattern) >= 0:
                return name
        return None

    # -- Checking --

    def problems(self) -> list:
        """What looks wrong with the image, as sentences; empty for a sound
        one. It finds a garbled slot table or Info block, as a damaged
        read-back gives (#87, 7.6), but not every damage: compare two
        read-backs, or a read-back with the image flashed, for that."""
        found = []
        for index in range(SLOT_COUNT):
            page, bank, bank_group, module_group = self.data[
                SLOT_TABLE + SLOT_ENTRY * index :
            ][:SLOT_ENTRY]
            if page == EMPTY:
                if index in SYSTEM_SLOTS:
                    found.append(f"Slot {index}, an HP-41CX ROM, is empty.")
                continue
            if page > 0xF or bank > 3 or EMPTY in (bank_group, module_group):
                found.append(f"Slot {index} isn't a valid table entry.")
            elif index in SYSTEM_SLOTS and (page, bank + 1) != SYSTEM_LAYOUT[index]:
                found.append(f"Slot {index}, an HP-41CX ROM, isn't where it belongs.")
        if self.version in INFO_LINES_BY_VERSION and self.info_address is None:
            found.append(
                f"The Info lines aren't where firmware {self.version} has them."
            )
        return found

    # -- ROM slots --

    def slot(self, index: int) -> Slot:
        if not 0 <= index < SLOT_COUNT:
            raise FirmwareError(f"There is no slot {index}: slots are 0-17.")
        entry = self.data[SLOT_TABLE + SLOT_ENTRY * index :][:SLOT_ENTRY]
        page, bank, bank_group, module_group = entry
        name = self._string(SLOT_NAMES + (NAME_LENGTH + 1) * index)
        xrom = function_count = None
        if page != EMPTY and index in USER_SLOTS:
            words = self.rom_words(index)
            xrom, function_count = words[0], words[1]
        return Slot(
            index,
            page,
            bank + 1 if page != EMPTY else EMPTY,
            bank_group,
            module_group,
            name.decode("ascii", "replace"),
            xrom,
            function_count,
        )

    @property
    def slots(self) -> list:
        return [self.slot(i) for i in range(SLOT_COUNT)]

    def rom_words(self, index: int) -> list:
        """The 4,096 words of user slot `index`'s ROM image."""
        if index not in USER_SLOTS:
            raise FirmwareError(f"Slot {index} isn't a user slot (6-17).")
        start = ROM_ADDRESSES[index]
        return unpack_rom(self.data[start : start + ROM_IMAGE_SIZE])

    def set_slot(self, index, words, *, page, module_group, name, bank=1, bank_group=0):
        """Puts a ROM image (4,096 words, see read_rom_file) in user slot
        `index`, mapped to `page` and `bank` (1-4), in `bank_group` and
        `module_group`. A module of several pages shares one module group,
        so it is plugged in and ejected as one."""
        if index not in USER_SLOTS:
            raise FirmwareError(
                f"Slot {index} holds the HP-41CX's own ROMs; user modules go "
                "in slots 6-17."
            )
        if not 0 <= page <= 0xF:
            raise FirmwareError(f"There is no page {page}: pages are 0-F.")
        if page in SYSTEM_PAGES:
            raise FirmwareError(
                f"Page {page:X} holds the HP-41CX's own ROMs; a module can't go there."
            )
        if not 1 <= bank <= 4:
            raise FirmwareError(f"There is no bank {bank}: banks are 1-4.")
        if not 0 <= bank_group < EMPTY or not 0 <= module_group < EMPTY:
            raise FirmwareError("A bank or module group is 0-254.")
        entry = (page, bank - 1, bank_group, module_group)
        for other in USER_SLOTS:
            if other == index:
                continue
            current = tuple(self.data[SLOT_TABLE + SLOT_ENTRY * other :][:SLOT_ENTRY])
            if current == entry:
                raise FirmwareError(
                    f"Slot {other} is already mapped to page {page:X}, bank "
                    f"{bank}, in the same groups."
                )
        name_bytes = self._name_bytes(name)
        packed = pack_rom(words)
        self._put(ROM_ADDRESSES[index], packed)
        self._put(SLOT_TABLE + SLOT_ENTRY * index, bytes(entry))
        self._put(SLOT_NAMES + (NAME_LENGTH + 1) * index, name_bytes)

    def clear_slot(self, index: int):
        """Empties user slot `index`, as px41cx-utility does: the table entry
        becomes FF and the name EMPTY; the ROM image is left in place."""
        if index not in USER_SLOTS:
            raise FirmwareError(f"Slot {index} isn't a user slot (6-17).")
        self._put(SLOT_TABLE + SLOT_ENTRY * index, bytes([EMPTY]) * SLOT_ENTRY)
        self._put(SLOT_NAMES + (NAME_LENGTH + 1) * index, self._name_bytes(EMPTY_NAME))

    def clear_user_slots(self):
        """Empties every user slot (6-17), as clear_slot() does: the
        firmware then holds only the HP-41CX's own ROMs (#100)."""
        for index in USER_SLOTS:
            self.clear_slot(index)

    @staticmethod
    def _name_bytes(name: str) -> bytes:
        if len(name) > NAME_LENGTH or not _printable(name):
            raise FirmwareError(
                f"A slot name is up to {NAME_LENGTH} plain characters (letters, "
                "digits, spaces and punctuation)."
            )
        return name.ljust(NAME_LENGTH).encode("ascii") + b"\x00"

    def page_clashes(self) -> dict:
        """{(page, bank): [slot indexes]} for user modules in different
        module groups mapped to the same page and bank: only one of them
        can be plugged in at a time. Stock firmware has three."""
        return self._clashes(lambda s: (s.page, s.bank))

    def xrom_clashes(self) -> dict:
        """{xrom: [slot indexes]} for user modules in different module groups
        with the same XROM number: like a page clash, the calculator lets
        only one of them be plugged in at a time (#111). Stock firmware has
        two."""
        return self._clashes(lambda s: s.xrom if s.xrom else None)

    def _clashes(self, key) -> dict:
        groups = {}
        for s in self.slots:
            if s.empty or s.system or key(s) is None:
                continue
            groups.setdefault(key(s), {}).setdefault(s.module_group, []).append(s.index)
        return {
            k: sorted(i for indexes in by_group.values() for i in indexes)
            for k, by_group in sorted(groups.items())
            if len(by_group) > 1
        }

    # -- Info lines --

    @property
    def info_address(self) -> int:
        """Where the Info lines start, or None for a version whose address
        isn't known (or doesn't hold four lines there)."""
        address = INFO_LINES_BY_VERSION.get(self.version)
        if address is None:
            return None
        ends = [
            self.data[address + n * INFO_LINE_STRIDE + INFO_LINE_LENGTH]
            for n in range(INFO_LINE_COUNT)
        ]
        return address if not any(ends) else None

    @property
    def can_set_info_lines(self) -> bool:
        return self.info_address is not None

    @property
    def info_lines(self) -> list:
        """The four Info lines as bytes (they may hold the calculator's box
        characters), or None if their address isn't known."""
        address = self.info_address
        if address is None:
            return None
        return [
            self._string(address + n * INFO_LINE_STRIDE) for n in range(INFO_LINE_COUNT)
        ]

    def set_info_line(self, number: int, text: str):
        """Sets Info line `number` (1-4) to `text`, padded with spaces to 31
        characters as px41cx-utility does; empty text makes a blank line.
        The box characters in BOX_CHARACTERS are written as the
        calculator's."""
        if not 1 <= number <= INFO_LINE_COUNT:
            raise FirmwareError(f"There is no Info line {number}: they are 1-4.")
        address = self.info_address
        if address is None:
            raise FirmwareError(
                f"The Info lines of firmware {self.version} can't be changed: "
                "where they are in this version isn't known."
            )
        if len(text) > INFO_LINE_LENGTH or not _printable(text):
            raise FirmwareError(
                f"An Info line is up to {INFO_LINE_LENGTH} plain characters "
                "(letters, digits, spaces and punctuation)."
            )
        payload = (
            bytes(_BOX_BYTES.get(c, ord(c)) for c in text.ljust(INFO_LINE_LENGTH))
            + b"\x00"
        )
        self._put(address + (number - 1) * INFO_LINE_STRIDE, payload)

    # -- Date language --

    def _date_table(self):
        """(language, address) of the months-and-days table, or None."""
        for language, table in DATE_TABLES.items():
            found = self._find(table)
            if found >= 0:
                return language, found
        return None

    @property
    def can_set_language(self) -> bool:
        """Whether set_language() works: 0.903 and later."""
        return self._date_table() is not None

    @property
    def language(self) -> str:
        """The language of the month and day names, or None."""
        found = self._date_table()
        if found:
            return found[0]
        for language, table in DAY_TABLES.items():
            if self._find(table) >= 0:
                return language
        return None

    def set_language(self, language: str):
        if language not in DATE_TABLES:
            raise FirmwareError(
                f"The languages are {', '.join(LANGUAGES)}; not {language}."
            )
        found = self._date_table()
        if not found:
            raise FirmwareError(
                f"The date language of firmware {self.version} can't be changed: "
                "it has no table of months and days (0.903 and later do)."
            )
        self._put(found[1], DATE_TABLES[language])

    # -- Power-off image --

    @property
    def splash_format(self) -> str:
        """How this version stores its power-off image (splash.BLOCKS or
        splash.RUNS), or None if that isn't known."""
        return _splash.FORMATS.get(self.version)

    @property
    def splash(self) -> bytes:
        """The power-off image's pixels (see splash.py), or None for a
        version whose format isn't known, or a run-length image that
        doesn't decode."""
        if self.splash_format == _splash.BLOCKS:
            return _splash.decode_blocks(_splash.read_blocks(self.data))
        if self.splash_format == _splash.RUNS:
            start = _splash.RUNS_ADDRESS
            return _splash.decode_runs(self.data[start : start + _splash.RUNS_SIZE])
        return None

    @property
    def can_set_splash(self) -> bool:
        """Whether set_splash() works: 0.904 and later (display blocks)."""
        return self.splash_format == _splash.BLOCKS

    def set_splash(self, pixels):
        """Makes `pixels` (splash.WIDTH x splash.HEIGHT bytes, 1 for dark)
        the power-off image."""
        if not self.can_set_splash:
            raise FirmwareError(
                f"The power-off image of firmware {self.version} can't be "
                "changed: only 0.904 and later are known to store it as "
                "display blocks."
            )
        try:
            buffer = _splash.encode_blocks(pixels)
        except _splash.SplashError as e:
            raise FirmwareError(str(e)) from e
        for address, payload in _splash.block_pieces(buffer):
            self._put(address, payload)

    # -- Comparing --

    def regions(self) -> list:
        """(start, end, name) for the parts of the image this module knows."""
        known = [(SLOT_TABLE, SLOT_NAMES, "slot table")]
        known += [
            (
                SLOT_NAMES + (NAME_LENGTH + 1) * i,
                SLOT_NAMES + (NAME_LENGTH + 1) * (i + 1),
                f"slot {i} name",
            )
            for i in range(SLOT_COUNT)
        ]
        known += [
            (ROM_ADDRESSES[i], ROM_ADDRESSES[i] + ROM_IMAGE_SIZE, f"slot {i} ROM")
            for i in USER_SLOTS
        ]
        address = self.info_address
        if address is not None:
            known += [
                (
                    address + n * INFO_LINE_STRIDE,
                    address + (n + 1) * INFO_LINE_STRIDE,
                    f"Info line {n + 1}",
                )
                for n in range(INFO_LINE_COUNT)
            ]
        found = self._date_table()
        if found:
            known.append(
                (found[1], found[1] + len(DATE_TABLES[found[0]]), "date language")
            )
        known.append((SPLASH, FLASH_SIZE, "power-off image"))
        if self.splash_format == _splash.BLOCKS:
            known += [
                (address, address + length, "power-off image")
                for address, length in _splash.PIECES[1:]
            ]
        return known

    def differences(self, other: "Firmware") -> list:
        """Where `other` differs from this image, by bytes or by which
        addresses are defined, labelled with the region they fall in: one
        Difference per region this module knows, spanning its first to its
        last changed byte, and one per run of adjacent changed bytes
        elsewhere ("other"). Before a flash, every difference should be one
        the user made."""
        label = ["other"] * FLASH_SIZE
        for start, end, name in self.regions():
            label[start:end] = [name] * (end - start)
        runs = []
        for address in range(FLASH_SIZE):
            mine, theirs = self.defined[address], other.defined[address]
            if mine == theirs and (
                not mine or self.data[address] == other.data[address]
            ):
                continue
            # One entry per known region, however scattered its changes;
            # outside them ("other"), one per run of adjacent bytes.
            if (
                runs
                and runs[-1][2] == label[address]
                and (runs[-1][1] == address or label[address] != "other")
            ):
                runs[-1][1] = address + 1
            else:
                runs.append([address, address + 1, label[address]])
        return [Difference(*run) for run in runs]


# Regions the Firmware window edits (#97): an image whose differences from
# the installed firmware all fall in these is an edit of it (#98).
EDITABLE_REGIONS = ("slot table", "date language", "power-off image")
EDITABLE_PREFIXES = ("slot ", "Info line ")


def flash_changes(installed: Firmware, image: Firmware):
    """What flashing `image` over `installed` (a read-back) changes, as
    (regions, edit): the regions that differ, in order, and whether they
    are all ones the Firmware window edits, so the image is an edit of the
    installed firmware rather than other firmware. Only bytes count: a
    flash writes all 128 KB, BLANK where the image defines nothing."""
    whole = Firmware(image.data)
    regions = list(
        dict.fromkeys(d.region for d in Firmware(installed.data).differences(whole))
    )
    edit = all(
        r in EDITABLE_REGIONS or r.startswith(EDITABLE_PREFIXES) for r in regions
    )
    return regions, edit


def _printable(text: str) -> bool:
    return all(0x20 <= ord(c) <= 0x7E or c in _BOX_BYTES for c in text)


def info_line_text(raw: bytes):
    """An Info line as text, its box characters as BOX_CHARACTERS shows
    them; None if it holds another byte a text field can't show."""
    if all(0x20 <= b <= 0x7E or b in BOX_CHARACTERS for b in raw):
        return "".join(BOX_CHARACTERS.get(b, chr(b)) for b in raw).rstrip()
    return None
