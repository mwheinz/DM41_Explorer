"""Tests for the state that sets the PX-41CX's clock (px41/clock.py, #99)."""

from datetime import datetime, timedelta

import pytest

from engine.px41_link import dump_problems, load_text
from memory import ERROR, PX41CX, check_profile_fit
from memory.program_text import encode_program_txt
from px41.clock import (
    PROGRAM_NAME,
    clock_moment,
    clock_program_text,
    clock_prompt,
    clock_state,
)


@pytest.mark.parametrize(
    "now, moment",
    [
        (datetime(2026, 12, 16, 21, 29, 10), datetime(2026, 12, 16, 21, 30)),
        (datetime(2026, 12, 16, 21, 29, 30), datetime(2026, 12, 16, 21, 30)),
        (datetime(2026, 12, 16, 21, 29, 30, 1), datetime(2026, 12, 16, 21, 31)),
        (datetime(2026, 12, 31, 23, 59, 45), datetime(2027, 1, 1, 0, 1)),
    ],
)
def test_the_moment_is_a_whole_minute_far_enough_ahead(now, moment):
    assert clock_moment(now) == moment


def test_the_lead_can_be_longer():
    now = datetime(2026, 12, 16, 21, 29, 10)
    assert clock_moment(now, timedelta(minutes=2)) == datetime(2026, 12, 16, 21, 32)


def test_the_program_sets_the_date_then_waits_to_set_the_time():
    text = clock_program_text(datetime(2026, 12, 16, 21, 30))
    assert text.splitlines() == [
        'LBL "CLK"',
        "MDY",
        "12.162026",
        "SETDATE",
        "21.3000",
        '"R/S AT 21:30"',
        "PROMPT",
        "SETIME",
        "END",
    ]


def test_small_hours_and_months_keep_their_digits():
    text = clock_program_text(datetime(2027, 1, 5, 0, 5))
    assert "1.052027" in text.splitlines()
    assert "0.0500" in text.splitlines()


@pytest.mark.parametrize("hour", [0, 9, 23])
def test_the_prompt_fits_the_display(hour):
    assert len(clock_prompt(datetime(2026, 12, 16, hour, 59))) <= 12


def _loaded(moment):
    """The state as the calculator would read it from LOAD."""
    problems, memory = dump_problems(load_text(clock_state(moment)))
    assert problems == []
    return memory


def test_the_state_holds_only_clk_with_the_time_modules_functions():
    memory = _loaded(datetime(2026, 12, 16, 21, 30))
    (program,) = memory.programs.list_programs()
    assert program.names_label == PROGRAM_NAME
    listing = encode_program_txt(memory.programs.get_program_bytes(program))
    for name in ("XROM 26,17 ;MDY", "XROM 26,22 ;SETDATE", "XROM 26,23 ;SETIME"):
        assert name in listing
    assert memory.programs.find_program_by_name(PROGRAM_NAME) is not None


def test_the_state_fits_a_px41cx():
    findings = check_profile_fit(clock_state(datetime(2026, 12, 16, 21, 30)), PX41CX)
    assert [f for f in findings if f.level == ERROR] == []


def test_the_program_pointer_is_at_clk_so_r_s_runs_it():
    """A fresh memory's pointer (status register b) is at byte 0 of the
    register above program memory: just before CLK's first byte."""
    memory = _loaded(datetime(2026, 12, 16, 21, 30))
    (program,) = memory.programs.list_programs()
    pointer = bytes(memory.status_registers.b()._data)[-2:]
    assert pointer[0] >> 4 == 0  # byte 0
    assert int.from_bytes(pointer, "big") & 0xFFF == program.start_addr + 1
