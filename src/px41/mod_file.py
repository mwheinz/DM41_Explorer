"""
MOD1 module files (GitHub issue #100): reading them, and working out
where a module's pages go in a PX-41CX firmware image.

MOD1 is the module format of the DM41X and of emulators such as V41 and
my41cx (MODFile.h). A file is a 729-byte header, then one 5,188-byte
record per 4K page:

- Header: "MOD1", the title at 5 (50 bytes), and at HARDWARE_AT the
  hardware the module needs (0 for none) and at PAGE_COUNT_AT how many
  pages follow.
- Page record: its name (20 bytes), an ID (9), then one byte each for
  its placement, page group, bank (1-4), bank group, RAM, write
  protection and FAT, and the ROM image at IMAGE_AT: 4,096 10-bit words
  packed four to five bytes, the first word in the lowest bits.

The placement is a fixed page (0-F), or a rule (PLACEMENTS): any page; a
lower page and an upper page (an even page and the odd page after it);
an even or odd page; or pages in file order. Pages in the same page
group (not 0) are placed together, and pages in the same bank group
switch banks together.

place_module() puts a module on the first free pages from 8 up, as
before (#98); a page with a fixed placement goes on that page, 4 and 6-7
included. The user may then change every field (#100). The PX-41CX has
no hardware for a module to drive, so modules needing hardware are
refused, as are pages of RAM.

No Tk and no logging, like firmware.py: errors are FirmwareError.
"""

from dataclasses import dataclass
from pathlib import Path

from .firmware import (
    MODULE_PAGES,
    NAME_LENGTH,
    ROM_WORDS,
    SYSTEM_PAGES,
    USER_SLOTS,
    Firmware,
    FirmwareError,
)

MAGIC = b"MOD1\x00"
HEADER_SIZE = 729
TITLE_AT, TITLE_LENGTH = 5, 50
HARDWARE_AT = 691
PAGE_COUNT_AT = 696
PAGE_SIZE = 5188
NAME_LENGTH_MOD = 20
FIELDS_AT = 29  # placement, page group, bank, bank group, RAM, WP, FAT
IMAGE_AT = 36
PACKED_SIZE = ROM_WORDS * 5 // 4  # 5,120 bytes

ANY, LOWER, UPPER, EVEN, ODD, ORDERED = 0x1F, 0x2F, 0x3F, 0x4F, 0x5F, 0x6F
PLACEMENTS = {
    ANY: "any page",
    LOWER: "lower page",
    UPPER: "upper page",
    EVEN: "even page",
    ODD: "odd page",
    ORDERED: "in order",
}

TIMER = 3  # the Time module's hardware type
HARDWARE = {
    1: "an HP 82143A printer",
    2: "a card reader",
    4: "a wand",
    5: "HP-IL",
    6: "an infrared printer",
    7: "HEPAX",
    8: "a W&W RAMBOX",
    9: "an MLDL2000",
    10: "a Clonix",
}


@dataclass(frozen=True)
class ModPage:
    """One page of a MOD file. `placement` is a page (0-F) or one of
    PLACEMENTS."""

    name: str
    placement: int
    page_group: int
    bank: int
    bank_group: int
    words: tuple

    @property
    def placement_text(self) -> str:
        if self.placement <= 0xF:
            return f"page {self.placement:X}"
        return PLACEMENTS[self.placement]


@dataclass(frozen=True)
class ModFile:
    title: str
    pages: tuple


@dataclass(frozen=True)
class Placement:
    """Where one MOD page goes: the arguments for Firmware.set_slot()."""

    slot: int
    page: int
    bank: int
    bank_group: int
    module_group: int
    name: str
    words: tuple

    def slot_values(self) -> dict:
        return {
            "page": self.page,
            "bank": self.bank,
            "bank_group": self.bank_group,
            "module_group": self.module_group,
            "name": self.name,
        }


def _text(raw: bytes) -> str:
    return raw.split(b"\x00")[0].decode("latin-1").strip()


def unpack_mod_image(packed) -> tuple:
    """The 4,096 words of a MOD page's packed image."""
    words = []
    for i in range(0, PACKED_SIZE, 5):
        b = packed[i : i + 5]
        words += [
            ((b[1] & 0x03) << 8) | b[0],
            ((b[2] & 0x0F) << 6) | (b[1] >> 2),
            ((b[3] & 0x3F) << 4) | (b[2] >> 4),
            (b[4] << 2) | (b[3] >> 6),
        ]
    return tuple(words)


def pack_mod_image(words) -> bytes:
    """The reverse of unpack_mod_image(), for tests that build MOD files."""
    words = list(words)
    out = bytearray()
    for i in range(0, ROM_WORDS, 4):
        w0, w1, w2, w3 = words[i : i + 4]
        out += bytes(
            [
                w0 & 0xFF,
                ((w0 >> 8) & 0x03) | ((w1 & 0x3F) << 2),
                ((w1 >> 6) & 0x0F) | ((w2 & 0x0F) << 4),
                ((w2 >> 4) & 0x3F) | ((w3 & 0x03) << 6),
                w3 >> 2,
            ]
        )
    return bytes(out)


def read_mod_file(data: bytes) -> ModFile:
    """The module in a MOD1 file's bytes. Refuses other formats, modules
    that need hardware, and pages of RAM."""
    if data[: len(MAGIC)] != MAGIC:
        raise FirmwareError("This isn't a MOD1 module file.")
    if len(data) < HEADER_SIZE:
        raise FirmwareError("This MOD file is cut short.")
    title = _text(data[TITLE_AT : TITLE_AT + TITLE_LENGTH]) or "(untitled)"
    hardware = data[HARDWARE_AT]
    if hardware == TIMER:
        raise FirmwareError(
            f"{title} is the HP-41CX's Time module, which the PX-41CX has built in."
        )
    if hardware:
        needs = HARDWARE.get(hardware, f"hardware type {hardware}")
        raise FirmwareError(f"{title} needs {needs}, which the PX-41CX doesn't have.")
    count = data[PAGE_COUNT_AT]
    if not count:
        raise FirmwareError(f"{title} has no ROM pages.")
    if len(data) != HEADER_SIZE + count * PAGE_SIZE:
        raise FirmwareError(
            f"This MOD file should be {HEADER_SIZE + count * PAGE_SIZE} bytes "
            f"for its {count} pages; it is {len(data)}."
        )
    pages = []
    for n in range(count):
        record = data[HEADER_SIZE + n * PAGE_SIZE :][:PAGE_SIZE]
        name = _text(record[:NAME_LENGTH_MOD]) or f"Page {n + 1}"
        placement, page_group, bank, bank_group, ram = record[FIELDS_AT : FIELDS_AT + 5]
        if ram:
            raise FirmwareError(
                f"{title}: page {name} is RAM, which a PX-41CX slot can't hold."
            )
        if placement > 0xF and placement not in PLACEMENTS:
            raise FirmwareError(
                f"{title}: page {name} has an unknown placement ({placement:#x})."
            )
        if not 1 <= bank <= 4:
            raise FirmwareError(
                f"{title}: page {name} is in bank {bank}; banks are 1-4."
            )
        words = unpack_mod_image(record[IMAGE_AT : IMAGE_AT + PACKED_SIZE])
        pages.append(ModPage(name, placement, page_group, bank, bank_group, words))
    return ModFile(title, tuple(pages))


def load_mod_file(path) -> ModFile:
    """read_mod_file() for the file at `path`."""
    return read_mod_file(Path(path).read_bytes())


def slot_name(name: str) -> str:
    """A MOD page name as a slot name: up to 6 plain ASCII characters.
    Hyphens are dropped first, so "Math-1D" becomes "Math1D" as in stock
    firmware, not "Math-1" (#100)."""
    plain = "".join(c if " " <= c <= "~" else "?" for c in name if c != "-")
    return plain[:NAME_LENGTH].rstrip() or "MODULE"


# -- Placing a module -------------------------------------------------------------


def _units(pages):
    """The module's pages in units that are placed together: one per page
    group, and each ungrouped page alone, except that an ungrouped page in
    bank 2-4 joins the unit of the page before it in its bank group: it
    is another bank of that page (Ladybug's, #100). Each is a list of
    (index, page)."""
    groups, units, by_bank_group = {}, [], {}
    for index, page in enumerate(pages):
        if page.page_group:
            if page.page_group not in groups:
                groups[page.page_group] = []
                units.append(groups[page.page_group])
            unit = groups[page.page_group]
        elif page.bank > 1 and page.bank_group in by_bank_group:
            unit = by_bank_group[page.bank_group]
        else:
            unit = []
            units.append(unit)
        unit.append((index, page))
        if page.bank_group:
            by_bank_group.setdefault(page.bank_group, unit)
    return units


def _offsets(unit):
    """{index: offset from the unit's base page}, or {index: page} for
    fixed pages, and whether the base must be even."""
    offsets, even, ordered = {}, False, 0
    for index, page in unit:
        if page.placement in (LOWER, EVEN):
            offsets[index], even = 0, True
        elif page.placement in (UPPER, ODD):
            offsets[index], even = 1, True
        elif page.placement == ORDERED:
            offsets[index] = ordered
            ordered += 1
        else:
            offsets[index] = 0  # ANY; fixed pages are handled by the caller
    return offsets, even


def place_module(
    module: ModFile, firmware: Firmware, slots=None, free_only=True
) -> list:
    """Where each of `module`'s pages goes in `firmware`: a Placement per
    page, in the module's order, in `slots` (default: the empty user
    slots, lowest first). A page with a fixed placement goes on that
    page; the rest go on the first module pages (8-F) that fit and that
    no other filled user slot uses. With `free_only` False, pages other
    modules use may be chosen too, for a starting point the user changes
    when nothing free fits (#100): those shared by the fewest modules,
    lowest first, so modules that don't fit are spread out rather than
    piled on page 8. The module gets the lowest free module group, and
    each of its bank groups the lowest free bank group.
    Raises FirmwareError when there aren't enough slots or no pages fit."""
    title, pages = module.title, module.pages
    if slots is None:
        slots = [s.index for s in firmware.slots if s.index in USER_SLOTS and s.empty]
    slots = list(slots)
    if len(slots) < len(pages):
        raise FirmwareError(
            f"{title} has {len(pages)} pages, but only {len(slots)} user slots "
            "are empty. Empty a module first."
        )
    others = [
        s
        for s in firmware.slots
        if s.index in USER_SLOTS and not s.empty and s.index not in slots
    ]
    # How many modules use each page: other module groups, and each unit
    # of this module placed so far. A fixed page is checked against other
    # modules only: two banks of OS4 both go on page 4 (#100).
    load = {page: 0 for page in range(0x10)}
    for page, _group in {(s.page, s.module_group) for s in others}:
        load[page] += 1
    used_by_others = {page for page, n in load.items() if n}

    chosen, taken = {}, {}
    for unit in _units(pages):
        fixed = {i: p.placement for i, p in unit if p.placement <= 0xF}
        for index, page in fixed.items():
            if page in SYSTEM_PAGES:
                raise FirmwareError(
                    f"{title}: page {pages[index].name} must go on page {page:X}, "
                    "which holds the HP-41CX's own ROMs."
                )
            if free_only and page in used_by_others:
                raise FirmwareError(
                    f"{title}: page {pages[index].name} must go on page {page:X}, "
                    "which another module uses. Empty that module first."
                )
        offsets, even = _offsets([(i, p) for i, p in unit if i not in fixed])
        spots = {}
        if offsets:
            span = max(offsets.values()) + 1
            shared = {
                b: sum(load[b + k] for k in range(span))
                for b in MODULE_PAGES
                if (not even or b % 2 == 0)
                and all(b + k in MODULE_PAGES for k in range(span))
            }
            if free_only:
                shared = {b: n for b, n in shared.items() if not n}
            # min() keeps the lowest of pages shared alike.
            base = min(shared, key=shared.get, default=None)
            if base is None:
                need = (
                    "an even page and the odd page after it"
                    if even
                    else (f"{span} free pages in a row" if span > 1 else "a free page")
                )
                raise FirmwareError(
                    f"{title} needs {need} from 8 to F, and none is free. Empty "
                    "a module first."
                )
            spots = {i: base + k for i, k in offsets.items()}
        spots.update(fixed)
        for index, page in spots.items():
            key = (page, pages[index].bank)
            if key in taken:
                raise FirmwareError(
                    f"{title}: pages {pages[taken[key]].name} and "
                    f"{pages[index].name} would both be page {page:X}, bank "
                    f"{key[1]}."
                )
            taken[key] = index
        chosen.update(spots)
        for page in set(spots.values()):
            load[page] += 1

    module_group = next(
        n for n in range(1, 255) if n not in {s.module_group for s in others}
    )
    # The HP-41CX's own pages switch banks too (page 5, bank group 1): a
    # module's bank groups are new to every slot, system slots included.
    taken_bank_groups = {
        s.bank_group for s in firmware.slots if not s.empty and s.index not in slots
    }
    free_bank_groups = (n for n in range(1, 255) if n not in taken_bank_groups)
    bank_groups = {}
    for page in pages:
        if page.bank_group and page.bank_group not in bank_groups:
            bank_groups[page.bank_group] = next(free_bank_groups)

    return [
        Placement(
            slot,
            chosen[index],
            page.bank,
            bank_groups.get(page.bank_group, 0),
            module_group,
            slot_name(page.name),
            page.words,
        )
        for index, (slot, page) in enumerate(zip(slots, pages))
    ]


def apply_placements(firmware: Firmware, placements) -> None:
    """Writes every placement into `firmware`, or none of them: a failure
    leaves the image as it was. Each placement needs a slot of its own
    that no other module fills."""
    slots = [p.slot for p in placements]
    if len(set(slots)) != len(slots):
        raise FirmwareError("Each page needs a slot of its own.")
    for slot in slots:
        if not firmware.slot(slot).empty:
            raise FirmwareError(f"Slot {slot} holds another module: empty it first.")
    before = firmware.copy()
    try:
        for p in placements:
            firmware.set_slot(p.slot, list(p.words), **p.slot_values())
    except FirmwareError:
        firmware.data[:] = before.data
        firmware.defined[:] = before.defined
        raise
