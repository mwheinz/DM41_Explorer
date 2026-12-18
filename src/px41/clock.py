"""
A memory state that sets the PX-41CX's clock (GitHub issue #99).

The PX-41CX has no serial command for its clock, and every UPDI session
(a flash, #98) resets it to 2021-03-05 01:00. What it can do is LOAD a
state, so the app sends one holding a small program, CLK, that sets the
date and stops showing the moment to press R/S, then sets the time:

    LBL "CLK"
    MDY
    12.162026
    SETDATE
    21.3000
    "R/S AT 21:30"
    PROMPT
    SETIME
    END

The moment is a whole minute far enough ahead to start the program; the
app counts down to it, and SETIME runs when the user presses R/S at zero.
The state is otherwise a fresh memory: its program pointer is at the top
of program memory, where CLK goes, so R/S starts it without XEQ.

No Tk and no logging, like the rest of px41/.
"""

from datetime import datetime, timedelta

from memory import Memory, PX41CX
from memory.program_files import split_programs
from memory.program_text import decode_program_txt

PROGRAM_NAME = "CLK"
LEAD = timedelta(seconds=30)
"""The least time from building the state to its moment: enough to
send it and start the program."""


def clock_moment(now: datetime, lead: timedelta = LEAD) -> datetime:
    """The first whole minute at least `lead` after `now`."""
    earliest = now + lead
    moment = earliest.replace(second=0, microsecond=0)
    if moment < earliest:
        moment += timedelta(minutes=1)
    return moment


def clock_prompt(moment: datetime) -> str:
    """What CLK shows while it waits for R/S: 12 characters, the HP-41's
    display."""
    return f"R/S AT {moment:%H:%M}"


def clock_program_text(moment: datetime) -> str:
    """CLK's listing, setting the clock to `moment` (seconds are dropped:
    the moment is a whole minute). MDY makes the date's form certain;
    the state is a fresh memory, whose date format is MDY anyway."""
    return (
        f'LBL "{PROGRAM_NAME}"\n'
        "MDY\n"
        f"{moment.month}.{moment.day:02d}{moment.year:04d}\n"
        "SETDATE\n"
        f"{moment.hour}.{moment.minute:02d}00\n"
        f'"{clock_prompt(moment)}"\n'
        "PROMPT\n"
        "SETIME\n"
        "END\n"
    )


def clock_state(moment: datetime) -> Memory:
    """A fresh PX-41CX memory holding only CLK for `moment`."""
    memory = Memory(profile=PX41CX)
    programs = split_programs(decode_program_txt(clock_program_text(moment)))
    memory.programs.import_programs_replacing(programs)
    return memory
