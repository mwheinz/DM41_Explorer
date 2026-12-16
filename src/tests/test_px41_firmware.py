"""Tests for px41/ (GitHub issue #96): PX-41CX firmware images.

Real firmware is Paxer Labs' and HP's copyrighted work, so these tests
build their own images with the same layout. test_px41_firmware_images.py
checks the real ones, on a machine that has them.
"""

import pytest

from px41 import Firmware, FirmwareError, intel_hex
from px41 import firmware as fw
from px41 import pack_rom, read_rom_file, rom_file_bytes, unpack_rom

# -- A synthetic image ----------------------------------------------------------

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


@pytest.fixture
def firmware():
    return image()


# -- Intel HEX ------------------------------------------------------------------


def record(kind, address, payload):
    return intel_hex._format(kind, address, payload)


def test_hex_reads_linear_records():
    text = "\n".join(
        [
            record(4, 0, b"\x00\x01"),
            record(0, 0x0010, b"\x01\x02\x03"),
            record(1, 0, b""),
        ]
    )
    data, defined = intel_hex.read(text)
    assert data[0x10010:0x10013] == b"\x01\x02\x03"
    assert sum(defined) == 3
    assert data[0] == intel_hex.BLANK


def test_hex_reads_segment_records_and_crlf_the_same():
    """Paxer Labs' releases use segment records and CRLF (#96)."""
    text = "\r\n".join(
        [
            record(2, 0, b"\x10\x00"),  # segment 0x1000 -> 0x10000
            record(0, 0x0010, b"\x01\x02\x03"),
            record(1, 0, b""),
        ]
    )
    data, defined = intel_hex.read(text)
    assert data[0x10010:0x10013] == b"\x01\x02\x03"
    assert sum(defined) == 3


@pytest.mark.parametrize(
    "lines, message",
    [
        ([":0100000001FE"], "end-of-file"),  # good record, no EOF
        ([":0100000001FF", ":00000001FF"], "checksum"),
        ([":020000000102", ":00000001FF"], "length"),
        (["0100000001FE", ":00000001FF"], "isn't an Intel HEX record"),
        ([":01000000ZZFE", ":00000001FF"], "hex digits"),
        ([":00000006FA", ":00000001FF"], "record type 06"),
        ([":00000001FF", ":0100000001FE"], "after the end-of-file"),
    ],
)
def test_hex_refuses_damaged_files(lines, message):
    with pytest.raises(intel_hex.HexError, match=message):
        intel_hex.read("\n".join(lines))


def test_hex_refuses_data_past_the_flash():
    text = "\n".join(
        [record(4, 0, b"\x00\x02"), record(0, 0, b"\x01"), record(1, 0, b"")]
    )
    with pytest.raises(intel_hex.HexError, match="runs past"):
        intel_hex.read(text)


def test_hex_writes_what_it_reads_with_the_gaps_kept():
    data = bytearray([0xFF]) * intel_hex.FLASH_SIZE
    defined = bytearray(intel_hex.FLASH_SIZE)
    for start, payload in ((0x0005, b"\xaa" * 20), (0x1FFF0, b"\x55" * 16)):
        data[start : start + len(payload)] = payload
        defined[start : start + len(payload)] = b"\x01" * len(payload)
    text = intel_hex.write(data, defined)
    assert intel_hex.read(text) == (data, defined)


def test_hex_records_are_aligned_and_linear():
    data = bytearray(intel_hex.FLASH_SIZE)
    text = intel_hex.write(data, bytearray(b"\x01" * intel_hex.FLASH_SIZE))
    lines = text.splitlines()
    assert lines[0] == ":020000040000FA"
    assert ":020000040001F9" in lines
    assert lines[-1] == ":00000001FF"
    data_records = [line for line in lines if line[7:9] == "00"]
    assert len(data_records) == intel_hex.FLASH_SIZE // 16
    assert all(int(line[3:7], 16) % 16 == 0 for line in data_records)
    assert "\r" not in text


# -- ROM images -----------------------------------------------------------------


def test_rom_packing_puts_low_bytes_first_then_the_top_bits():
    words = [0] * 4096
    words[0:4] = [0x1FF, 0x2FE, 0x3FD, 0x0FC]
    packed = pack_rom(words)
    assert len(packed) == fw.ROM_IMAGE_SIZE
    assert packed[0:4] == b"\xff\xfe\xfd\xfc"
    # Top bits 1, 2, 3, 0, the first word lowest.
    assert packed[4096] == 0b00_11_10_01


def test_rom_packing_round_trips():
    words = rom(5, 13, seed=99)
    assert unpack_rom(pack_rom(words)) == words


def test_rom_files_are_big_endian_words():
    words = rom(1, 46)
    data = rom_file_bytes(words)
    assert len(data) == 8192
    assert data[0:4] == b"\x00\x01\x00\x2e"
    assert read_rom_file(data) == words


@pytest.mark.parametrize(
    "data, message",
    [
        (b"\x00" * 100, "8192 bytes"),
        (b"\x04\x00" + b"\x00" * 8190, "more than 10 bits"),
    ],
)
def test_rom_files_that_are_not_hp41_roms_are_refused(data, message):
    with pytest.raises(FirmwareError, match=message):
        read_rom_file(data)


@pytest.mark.parametrize("words", [[0] * 10, [0x400] + [0] * 4095])
def test_bad_rom_words_are_refused(words):
    with pytest.raises(FirmwareError):
        pack_rom(words)


# -- Reading --------------------------------------------------------------------


def test_what_the_image_is(firmware):
    assert firmware.version == "0.905"
    assert firmware.built == "Apr 16 2026 16:50:52"
    assert firmware.font == "normal"
    assert firmware.language == "English"
    assert firmware.problems() == []


def test_old_firmware_does_not_say_when_it_was_built():
    assert image(version="0.902", built=False).built is None


def test_something_that_is_not_firmware_is_refused():
    data = bytearray([0xFF]) * fw.FLASH_SIZE
    with pytest.raises(FirmwareError, match="doesn't look like PX-41CX firmware"):
        Firmware(data)
    with pytest.raises(FirmwareError, match="128 KB"):
        Firmware(b"\x0c\x94")


def test_a_non_text_file_is_refused(tmp_path):
    path = tmp_path / "x.hex"
    path.write_bytes(b"\xff\xfe\x00")
    with pytest.raises(FirmwareError, match="isn't an Intel HEX file"):
        Firmware.from_file(path)


def test_slots(firmware):
    slots = firmware.slots
    assert len(slots) == 18
    assert [(s.page, s.bank, s.name) for s in slots[:6]] == [
        (0, 1, "XNUT0 "),
        (1, 1, "XNUT1 "),
        (2, 1, "XNUT2 "),
        (3, 1, "CXFUN0"),
        (5, 1, "TIMER "),
        (5, 2, "CXFUN1"),
    ]
    assert all(s.system and s.xrom is None for s in slots[:6])
    math = slots[9]
    assert (math.page, math.bank, math.bank_group, math.module_group) == (0xA, 1, 0, 2)
    assert (math.name, math.xrom, math.function_count) == ("Math1D", 1, 46)
    assert slots[10].empty and slots[10].xrom is None and slots[10].name == "EMPTY "


def test_a_user_slot_rom_reads_back(firmware):
    assert firmware.rom_words(12) == rom(5, 13, 12)
    with pytest.raises(FirmwareError, match="user slot"):
        firmware.rom_words(3)


def test_clashes(firmware):
    """Modules on one page, or with one XROM number, in different module
    groups: stock firmware has such pairs (#87, 7.3 and 7.5)."""
    assert firmware.page_clashes() == {(0xA, 1): [9, 15]}
    assert firmware.xrom_clashes() == {5: [12, 16]}


def test_banks_of_one_module_are_no_clash(firmware):
    assert (0x9, 1) not in firmware.page_clashes()
    assert 0 not in firmware.xrom_clashes()


def test_info_lines(firmware):
    lines = firmware.info_lines
    assert len(lines) == 4
    assert lines[1] == b"| Built by: Me!".ljust(30) + b"|"


@pytest.mark.parametrize("version, address", sorted(fw.INFO_LINES_BY_VERSION.items()))
def test_info_lines_are_found_by_version(version, address):
    assert image(version=version).info_address == address


def test_the_info_lines_of_an_unknown_version_cannot_be_changed():
    """px41cx-utility guesses and corrupts 0.960 images (#87, 7.5)."""
    firmware = image(version="0.999")
    assert firmware.info_lines is None
    with pytest.raises(FirmwareError, match="can't be changed"):
        firmware.set_info_line(1, "Hello")


def test_info_lines_not_where_their_version_has_them_are_a_problem():
    firmware = image(info=False)
    assert firmware.info_lines is None
    assert firmware.problems() == [
        "The Info lines aren't where firmware 0.905 has them."
    ]


def test_old_firmware_language_comes_from_its_days():
    firmware = image(version="0.902", language=None)
    assert firmware.language == "English"


# -- Checking -------------------------------------------------------------------


def test_a_garbled_slot_table_is_a_problem(firmware):
    """As in the read-backs that lost bytes (#87, 7.6)."""
    firmware.data[fw.SLOT_TABLE + 4 * 17] = 0x4E
    firmware.data[fw.SLOT_TABLE + 4 * 2] = 0x7
    firmware.data[fw.SLOT_TABLE + 4 * 0 : fw.SLOT_TABLE + 4] = b"\xff" * 4
    assert firmware.problems() == [
        "Slot 0, an HP-41CX ROM, is empty.",
        "Slot 2, an HP-41CX ROM, isn't where it belongs.",
        "Slot 17 isn't a valid table entry.",
    ]


# -- Patching -------------------------------------------------------------------


def test_put_a_module_in_a_slot(firmware):
    before = firmware.copy()
    words = rom(7, 20, seed=3)
    firmware.set_slot(10, words, page=0xC, module_group=4, name="Financ")
    slot = firmware.slot(10)
    assert (slot.page, slot.bank, slot.bank_group, slot.module_group) == (0xC, 1, 0, 4)
    assert (slot.name, slot.xrom, slot.function_count) == ("Financ", 7, 20)
    assert firmware.rom_words(10) == words
    assert {d.region for d in before.differences(firmware)} == {
        "slot table",
        "slot 10 name",
        "slot 10 ROM",
    }


def test_a_short_name_is_padded_like_px41cx_utility(firmware):
    firmware.set_slot(10, rom(7, 20), page=0xC, module_group=4, name="Fin")
    assert firmware.slot(10).name == "Fin   "


@pytest.mark.parametrize(
    "index, kwargs, message",
    [
        (3, {}, "HP-41CX's own ROMs"),
        (10, {"page": 5}, "Page 5 holds the HP-41CX's own ROMs"),
        (10, {"page": 0x10}, "no page 16"),
        (10, {"bank": 5}, "no bank 5"),
        (10, {"module_group": 255}, "0-254"),
        (10, {"name": "Finance"}, "up to 6"),
        (10, {"name": "Finé"}, "plain characters"),
        (10, {"page": 0xA, "module_group": 2}, "Slot 9 is already mapped"),
    ],
)
def test_bad_slot_changes_are_refused(firmware, index, kwargs, message):
    before = bytes(firmware.data)
    args = {"page": 0xC, "module_group": 4, "name": "Financ", **kwargs}
    with pytest.raises(FirmwareError, match=message):
        firmware.set_slot(index, rom(7, 20), **args)
    assert bytes(firmware.data) == before


def test_clear_a_slot_as_px41cx_utility_does(firmware):
    rom_before = firmware.rom_words(12)
    firmware.clear_slot(12)
    slot = firmware.slot(12)
    assert slot.empty and slot.name == "EMPTY "
    assert firmware.rom_words(12) == rom_before, "the ROM image stays"
    with pytest.raises(FirmwareError):
        firmware.clear_slot(0)


def test_set_info_lines(firmware):
    before = firmware.copy()
    firmware.set_info_line(2, "Owner: someone")
    assert firmware.info_lines[1] == b"Owner: someone".ljust(31)
    assert [d.region for d in before.differences(firmware)] == ["Info line 2"]


@pytest.mark.parametrize(
    "number, text, message",
    [
        (0, "x", "no Info line 0"),
        (5, "x", "no Info line 5"),
        (1, "x" * 32, "up to 31"),
        (1, "café", "plain characters"),
    ],
)
def test_bad_info_lines_are_refused(firmware, number, text, message):
    with pytest.raises(FirmwareError, match=message):
        firmware.set_info_line(number, text)


def test_set_the_date_language(firmware):
    before = firmware.copy()
    firmware.set_language("German")
    assert firmware.language == "German"
    assert [d.region for d in before.differences(firmware)] == ["date language"]
    with pytest.raises(FirmwareError, match="The languages are"):
        firmware.set_language("Klingon")


def test_old_firmware_language_cannot_be_changed():
    firmware = image(version="0.902", language=None)
    with pytest.raises(FirmwareError, match="0.903 and later"):
        firmware.set_language("French")


# -- Comparing and saving -------------------------------------------------------


def test_differences_are_runs_labelled_by_region(firmware):
    other = firmware.copy()
    other.data[0x100:0x104] = b"\x00\x01\x02\x03"
    other.data[fw.SPLASH] ^= 0xFF
    assert firmware.differences(other) == [
        fw.Difference(0x100, 0x104, "other"),
        fw.Difference(fw.SPLASH, fw.SPLASH + 1, "splash image"),
    ]


def test_an_address_defined_in_one_image_only_is_a_difference(firmware):
    other = firmware.copy()
    other.defined[0x200] = 0
    assert firmware.differences(other) == [fw.Difference(0x200, 0x201, "other")]


def test_an_image_saved_unchanged_reads_back_the_same(firmware, tmp_path):
    firmware.defined[0x7000:0x7800] = bytes(0x800)  # a gap, as in releases
    path = tmp_path / "copy.hex"
    firmware.save(path)
    again = Firmware.from_file(path)
    assert again.data == firmware.data
    assert again.defined == firmware.defined
    assert firmware.differences(again) == []
