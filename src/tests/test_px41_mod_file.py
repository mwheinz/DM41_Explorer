"""Tests for MOD1 module files and placing them in firmware
(px41/mod_file.py, #100), on synthetic modules and images: real ones are
copyrighted. The synthetic image (tests/px41_images.py) uses pages 8, 9, A,
B and D, module groups 1, 2, 5, 7 and 8, and bank group 2; user slots 10,
11, 13, 14 and 17 are empty."""

import dataclasses

import pytest

from px41 import FirmwareError
from px41.mod_file import (
    ANY,
    EVEN,
    LOWER,
    ODD,
    ORDERED,
    UPPER,
    apply_placements,
    pack_mod_image,
    place_module,
    read_mod_file,
    slot_name,
    unpack_mod_image,
)
from tests.px41_images import image, mod_file, rom


def _module(*pages, title="Test Module", **kwargs):
    return read_mod_file(mod_file(title, list(pages), **kwargs))


def _where(placements):
    return [(p.slot, p.page, p.bank, p.bank_group, p.module_group) for p in placements]


# -- Reading ----------------------------------------------------------------------


def test_packed_words_unpack_to_themselves():
    words = rom(7, 33, seed=9)
    assert list(unpack_mod_image(pack_mod_image(words))) == words


def test_a_module_reads_its_title_and_page_fields():
    words = rom(14, 62, seed=3)
    module = _module(
        ("NavL-1B", LOWER, 1, 1, 0, words),
        ("NavU-1B", UPPER, 1, 1, 0, None),
        title="Navigation Pac",
    )
    assert module.title == "Navigation Pac"
    lower, upper = module.pages
    assert (lower.name, lower.placement, lower.page_group, lower.bank) == (
        "NavL-1B",
        LOWER,
        1,
        1,
    )
    assert list(lower.words) == words
    assert upper.placement_text == "upper page"


@pytest.mark.parametrize(
    "data, message",
    [
        (b"MOD2\x00" + bytes(800), "isn't a MOD1"),
        (mod_file("Printer", [("P", 6, 0, 1, 0, None)], hardware=1), "printer"),
        (mod_file("Time", [("T", 5, 0, 1, 0, None)], hardware=3), "built in"),
        (mod_file("RAM", [("R", ORDERED, 1, 1, 0, None, True)]), "is RAM"),
        (mod_file("Short", [("S", ANY, 0, 1, 0, None)], page_count=2), "should be"),
        (mod_file("Odd", [("O", 0x7F, 0, 1, 0, None)]), "unknown placement"),
        (mod_file("Bank", [("B", ANY, 0, 5, 0, None)]), "bank 5"),
        (mod_file("Empty", []), "no ROM pages"),
    ],
    ids=["format", "hardware", "time", "ram", "size", "placement", "bank", "empty"],
)
def test_modules_the_px41cx_cannot_hold_are_refused(data, message):
    with pytest.raises(FirmwareError, match=message):
        read_mod_file(data)


def test_slot_names_are_six_plain_characters():
    assert slot_name("AdvL1-1B") == "AdvL11"
    assert slot_name("Math-1D") == "Math1D", "hyphens dropped, as in stock (#100)"
    assert slot_name("Pré") == "Pr?"
    assert slot_name("") == "MODULE"


# -- Placing ----------------------------------------------------------------------


def test_lower_and_upper_pages_go_on_a_free_even_odd_pair():
    module = _module(("L", LOWER, 1, 1, 0, None), ("U", UPPER, 1, 1, 0, None))
    # C is free but D isn't: E and F are the first free pair.
    assert _where(place_module(module, image())) == [
        (10, 0xE, 1, 0, 3),
        (11, 0xF, 1, 0, 3),
    ]


ADVANTAGE = (
    ("AdvL", LOWER, 1, 1, 1, None),
    ("AdvU1", UPPER, 1, 1, 1, None),
    ("AdvU2", UPPER, 1, 2, 1, None),
)


def _without_advantage():
    firmware = image()
    for index in (6, 7, 8):
        firmware.clear_slot(index)
    return firmware


def test_bank_switched_pages_share_a_page_and_a_new_bank_group():
    """The bank group is a new one: not 1, which the HP-41CX's own page 5
    uses. (Pages 8 and 9 here only because they are the first free pair.)"""
    module = _module(*ADVANTAGE)
    assert _where(place_module(module, _without_advantage())) == [
        (6, 0x8, 1, 2, 1),
        (7, 0x9, 1, 2, 1),
        (8, 0x9, 2, 2, 1),
    ]


def test_a_module_s_bank_groups_are_new_to_the_system_slots_too():
    firmware = _without_advantage()
    module = _module(("L", LOWER, 1, 1, 5, None), ("U", UPPER, 1, 1, 5, None))
    assert {p.bank_group for p in place_module(module, firmware)} == {2}


def test_ungrouped_pages_each_take_a_free_page():
    module = _module(("A", ANY, 0, 1, 0, None), ("B", ANY, 0, 1, 0, None))
    assert [p.page for p in place_module(module, image())] == [0xC, 0xE]


def test_even_and_odd_pages_pair_like_lower_and_upper():
    module = _module(("E", EVEN, 1, 1, 0, None), ("O", ODD, 1, 1, 0, None))
    assert [p.page for p in place_module(module, image())] == [0xE, 0xF]


def test_ordered_pages_need_free_pages_in_a_row():
    two = _module(("1", ORDERED, 1, 1, 0, None), ("2", ORDERED, 1, 1, 0, None))
    assert [p.page for p in place_module(two, image())] == [0xE, 0xF]
    three = _module(*[(str(n), ORDERED, 1, 1, 0, None) for n in range(3)])
    with pytest.raises(FirmwareError, match="3 free pages in a row"):
        place_module(three, image())


def test_a_fixed_page_must_be_free_and_not_the_hp41cx_s():
    assert place_module(_module(("C", 0xC, 0, 1, 0, None)), image())[0].page == 0xC
    # #100: below 8 is allowed, so it can be tried on the calculator.
    assert place_module(_module(("P", 6, 0, 1, 0, None)), image())[0].page == 6
    with pytest.raises(FirmwareError, match="HP-41CX's own ROMs"):
        place_module(_module(("S", 5, 0, 1, 0, None)), image())
    with pytest.raises(FirmwareError, match="another module uses"):
        place_module(_module(("A", 0xA, 0, 1, 0, None)), image())


def test_pages_other_modules_use_can_be_a_starting_point():
    """#100: when nothing free fits, the Load Module dialog starts from
    the pages the fewest modules use, for the user to change. C and E are
    free and D holds one module: no three in a row are free."""
    three = _module(*[(str(n), ORDERED, 1, 1, 0, None) for n in range(3)])
    placements = place_module(three, image(), free_only=False)
    assert [p.page for p in placements] == [0xC, 0xD, 0xE]
    fixed = _module(("A", 0xA, 0, 1, 0, None))
    assert place_module(fixed, image(), free_only=False)[0].page == 0xA


def test_no_free_pair_is_refused():
    firmware = image()
    firmware.set_slot(10, rom(3, 3), page=0xF, module_group=9, name="Other")
    module = _module(("L", LOWER, 1, 1, 0, None), ("U", UPPER, 1, 1, 0, None))
    with pytest.raises(FirmwareError, match="an even page and the odd page"):
        place_module(module, firmware)


def test_too_few_empty_slots_are_refused():
    module = _module(*[(str(n), ANY, 0, 1, 0, None) for n in range(6)])
    with pytest.raises(FirmwareError, match="only 5 user slots are empty"):
        place_module(module, image())


def test_given_slots_count_as_free():
    """A slot given to place_module() frees the page it held."""
    (placement,) = place_module(_module(("A", ANY, 0, 1, 0, None)), image(), [12])
    assert (placement.slot, placement.page) == (12, 0xC)


def test_placements_are_written_all_or_none():
    firmware = image()
    module = _module(("L", LOWER, 1, 1, 0, None), ("U", UPPER, 1, 1, 0, None))
    placements = place_module(module, firmware)
    apply_placements(firmware, placements)
    assert [
        (s.page, s.module_group, s.name.rstrip()) for s in firmware.slots[10:12]
    ] == [
        (0xE, 3, "L"),
        (0xF, 3, "U"),
    ]
    assert firmware.rom_words(10) == list(module.pages[0].words)

    # The second page on the first's page and bank: set_slot() refuses
    # it, and the first page, written already, is taken back out.
    before = image()
    clash = dataclasses.replace(placements[1], page=0xE)
    with pytest.raises(FirmwareError, match="already mapped"):
        apply_placements(before, [placements[0], clash])
    assert before.data == image().data


def test_each_page_needs_an_empty_slot_of_its_own():
    """#100: the Load Module dialog lets the user pick the slots."""
    firmware = image()
    module = _module(("L", LOWER, 1, 1, 0, None), ("U", UPPER, 1, 1, 0, None))
    first, second = place_module(module, firmware)
    with pytest.raises(FirmwareError, match="slot of its own"):
        apply_placements(firmware, [first, dataclasses.replace(second, slot=10)])
    with pytest.raises(FirmwareError, match="Slot 12 holds another module"):
        apply_placements(firmware, [first, dataclasses.replace(second, slot=12)])
    assert firmware.data == image().data


def test_modules_that_do_not_fit_are_spread_out():
    """#100: three one-page modules loaded over a full set of pages went
    on page 8 together; each now takes the page the fewest modules use."""
    firmware = image()
    firmware.clear_user_slots()
    for n, page in enumerate(range(0x8, 0x10)):
        firmware.set_slot(
            6 + n, rom(30 + n, 3), page=page, module_group=n + 1, name="M"
        )
    firmware.set_slot(14, rom(40, 3), page=0x8, module_group=20, name="Again")
    pages = []
    for n in range(3):
        module = _module((f"X{n}", ANY, 0, 1, 0, None))
        placements = place_module(module, firmware, free_only=False)
        apply_placements(firmware, placements)
        pages.append(placements[0].page)
    assert pages == [0x9, 0xA, 0xB]


def test_banks_of_one_fixed_page_go_on_it_together():
    """#100: OS4's two banks are both fixed to page 4; the second was
    refused as if another module used the page."""
    module = _module(("OS4", 4, 0, 1, 1, None), ("OS4-2", 4, 0, 2, 1, None))
    firmware = image()
    firmware.clear_user_slots()
    assert [(p.page, p.bank) for p in place_module(module, firmware)] == [
        (4, 1),
        (4, 2),
    ]


def test_an_ungrouped_bank_goes_on_the_page_of_its_bank_group():
    """#100: Ladybug's bank 2 has no page group; it went on a page of its
    own, with no bank 1 under it."""
    module = _module(("LB1", ANY, 0, 1, 1, None), ("LB2", ANY, 0, 2, 1, None))
    assert [(p.page, p.bank) for p in place_module(module, image())] == [
        (0xC, 1),
        (0xC, 2),
    ]


def test_a_module_s_own_pages_may_not_share_a_page_and_bank():
    module = _module(("A", 4, 0, 1, 0, None), ("B", 4, 0, 1, 0, None))
    with pytest.raises(FirmwareError, match="would both be page 4, bank 1"):
        place_module(module, image())
