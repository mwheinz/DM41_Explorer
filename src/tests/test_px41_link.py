"""Tests for engine/px41_link.py (#94): getting and sending a PX-41CX's
memory over USB serial, against a fake calculator.

The fake port plays back what a real PX-41CX sent in #87's experiments:
an empty line, then the dump in one burst. Time is a fake clock moved on by
each read, so the tests never sleep and run the same on every OS.
"""

from pathlib import Path

import pytest
import serial

from engine import px41_link
from engine.px41_link import (
    Cancelled,
    PX41Link,
    PX41LinkError,
    differing_registers,
    dump_problems,
    dump_text,
    load_differences,
    load_text,
)
from memory import DM41X, PX41CX, Memory, Register

DATA_DIR = Path(__file__).parent / "data"
# LF endings whatever the checkout gave: git on Windows may write the
# capture with CRLF, and the tests that edit it look for "\n" (#94).
DUMP = (DATA_DIR / "px41cx_known_state.px41").read_bytes().replace(b"\r\n", b"\n")


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakePort:
    """A port that returns `reads` in turn (bytes, or an exception to
    raise), then nothing. Each read moves the clock on by the port's read
    timeout, as a real one would when nothing arrives."""

    def __init__(self, clock, reads=(), answer=b"", answers=None):
        self.clock = clock
        self.reads = list(reads)
        # One answer per write, in turn (see write); `answer` is one only.
        self.answers = list(answers) if answers is not None else [answer]
        self.written = bytearray()
        self.writes = 0
        self.closed = False

    def read(self, size):
        self.clock.now += px41_link.READ_TIMEOUT
        if self.reads:
            item = self.reads.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        return b""

    def write(self, data):
        self.written += data
        self.writes += 1
        # The calculator answers once the rows end; give the answer to the
        # next read.
        if self.answers:
            answer = self.answers.pop(0)
            if answer:
                self.reads.append(answer)

    def flush(self):
        pass

    def reset_input_buffer(self):
        pass

    def close(self):
        self.closed = True


def _link(ports, clock, *, found=("/dev/fake",), cancel=lambda: False):
    """A link whose finder answers from `found` in turn (None = no port
    yet) and whose opener hands out `ports` in turn."""
    found = list(found)
    ports = list(ports)
    opened = []

    def finder(explicit):
        return found.pop(0) if len(found) > 1 else found[0]

    def opener(path):
        opened.append(path)
        return ports.pop(0)

    link = PX41Link(
        None, cancel, finder=finder, opener=opener, clock=clock, sleep=clock.sleep
    )
    link.opened = opened
    return link


# -- Receiving a dump ---------------------------------------------------------


def test_a_dump_is_received_without_the_empty_line_before_it():
    clock = FakeClock()
    port = FakePort(clock, [b"\n" + DUMP[:200], DUMP[200:]])
    text = _link([port], clock).receive_dump()
    assert text.startswith("PX41\n")
    assert text.endswith("\nEOF\n")
    assert (
        Memory.from_string(text, profile=PX41CX).to_string()
        == Memory.from_string(DUMP.decode(), profile=PX41CX).to_string()
    )
    assert port.closed


def test_crlf_endings_are_taken_as_lf():
    clock = FakeClock()
    port = FakePort(clock, [DUMP.replace(b"\n", b"\r\n")])
    text = _link([port], clock).receive_dump()
    assert "\r" not in text
    assert text.endswith("\nEOF\n")


def test_a_dump_without_eof_ends_after_the_m_line_and_a_pause():
    clock = FakeClock()
    without_eof = DUMP.replace(b"EOF\n", b"")
    port = FakePort(clock, [without_eof])
    text = _link([port], clock).receive_dump()
    assert text.rstrip().splitlines()[-1].startswith("M: ")
    assert clock.now >= px41_link.IDLE_WITHOUT_EOF


def test_it_waits_for_the_port_to_appear():
    clock = FakeClock()
    port = FakePort(clock, [DUMP])
    link = _link([port], clock, found=(None, None, None, "/dev/fake"))
    link.receive_dump()
    assert link.port_used == "/dev/fake"


def test_a_port_that_drops_before_the_dump_is_opened_again():
    """Moving the RUN/FLASH switch takes the calculator off USB (#87)."""
    clock = FakeClock()
    gone = FakePort(clock, [serial.SerialException("device not configured")])
    back = FakePort(clock, [DUMP])
    link = _link([gone, back], clock)
    text = link.receive_dump()
    assert text.startswith("PX41")
    assert link.opened == ["/dev/fake", "/dev/fake"]
    assert gone.closed and back.closed


def test_a_port_that_drops_during_the_dump_is_an_error():
    clock = FakeClock()
    port = FakePort(clock, [DUMP[:100], serial.SerialException("gone")])
    with pytest.raises(PX41LinkError, match="went off USB during the dump"):
        _link([port], clock).receive_dump()


def test_a_dump_that_stops_short_is_an_error():
    clock = FakeClock()
    port = FakePort(clock, [DUMP[:300]])
    with pytest.raises(PX41LinkError, match="stopped before its end"):
        _link([port], clock).receive_dump()


def test_something_that_is_not_a_dump_is_an_error():
    clock = FakeClock()
    port = FakePort(clock, [b"hello\nEOF\n"])
    with pytest.raises(PX41LinkError, match="wasn't a PX-41CX dump"):
        _link([port], clock).receive_dump()


def test_a_damaged_dump_is_refused():
    """A byte lost on the link leaves a row the wrong shape (#87)."""
    lines = DUMP.decode().splitlines(keepends=True)
    row = next(i for i, line in enumerate(lines) if line[:1].isdigit())
    lines[row] = lines[row][:20] + lines[row][21:]
    clock = FakeClock()
    port = FakePort(clock, ["".join(lines).encode()])
    with pytest.raises(PX41LinkError, match="arrived damaged"):
        _link([port], clock).receive_dump()


def test_cancelling_while_waiting_for_the_dump():
    clock = FakeClock()
    port = FakePort(clock)
    link = _link([port], clock, cancel=lambda: clock.now > 1.0)
    with pytest.raises(Cancelled):
        link.receive_dump()
    assert port.closed


def test_cancelling_while_waiting_for_the_port():
    clock = FakeClock()
    link = _link([], clock, found=(None,), cancel=lambda: clock.now > 1.0)
    with pytest.raises(Cancelled):
        link.receive_dump()


# -- Sending a LOAD ------------------------------------------------------------


def test_a_load_is_sent_whole_and_ends_at_ok():
    clock = FakeClock()
    port = FakePort(clock, answer=b"OK\n")
    text = load_text(Memory.from_string(DUMP.decode(), profile=PX41CX))
    _link([port], clock).send_load(text)
    assert port.written.decode() == text
    assert port.closed


def test_an_answer_that_is_not_ok_is_an_error():
    clock = FakeClock()
    port = FakePort(clock, answer=b"?\n")
    with pytest.raises(PX41LinkError, match=r"didn't answer OK \(it sent b'\?'\)"):
        _link([port], clock).send_load("PX41\nEOF\n")
    assert clock.now >= px41_link.OK_TIMEOUT


def test_it_waits_without_limit_until_the_calculator_says_something():
    """The user may click Send before choosing LOAD; only Cancel ends it."""
    clock = FakeClock()
    port = FakePort(clock)
    link = _link([port], clock, cancel=lambda: clock.now > 5 * px41_link.OK_TIMEOUT)
    with pytest.raises(Cancelled):
        link.send_load("PX41\nEOF\n")


def test_a_state_sent_before_load_started_is_sent_again():
    """Send clicked before LOAD (#94): the calculator says Waiting for data
    when LOAD starts, and gets the state on the same port."""
    clock = FakeClock()
    port = FakePort(clock, answers=[b"", b"Waiting for data...\r\n", b"OK\n"])
    port.reads = [b""] * 20  # the user takes a moment to choose LOAD
    port.answers.pop(0)
    port.reads.append(port.answers.pop(0))  # then LOAD starts
    _link([port], clock).send_load("PX41\nEOF\n")
    assert port.writes == 2
    assert port.written == b"PX41\nEOF\n" * 2
    assert port.closed


def test_a_calculator_that_keeps_restarting_load_is_an_error():
    clock = FakeClock()
    prompt = b"Waiting for data...\r\n"
    port = FakePort(clock, answers=[prompt] * (px41_link.MAX_RESENDS + 2))
    with pytest.raises(PX41LinkError, match="kept starting LOAD again"):
        _link([port], clock).send_load("PX41\nEOF\n")
    assert port.writes == px41_link.MAX_RESENDS + 1


def test_a_port_lost_while_waiting_for_ok_is_an_error():
    clock = FakeClock()
    port = FakePort(clock, [serial.SerialException("gone")])
    with pytest.raises(PX41LinkError, match="before answering"):
        _link([port], clock).send_load("PX41\nEOF\n")


def test_cancelling_while_waiting_for_ok():
    clock = FakeClock()
    port = FakePort(clock)
    link = _link([port], clock, cancel=lambda: clock.now > 1.0)
    with pytest.raises(Cancelled):
        link.send_load("PX41\nEOF\n")


# -- The text sent, and checking a load ----------------------------------------


def test_load_text_is_a_px41_dump_whatever_the_state_was_opened_as():
    memory = Memory.from_file(DATA_DIR / "dm41x_xrom_keys.d41", profile=DM41X)
    text = load_text(memory)
    assert text.startswith("PX41\n")
    assert text.endswith("\nEOF\n")
    assert memory.header == "DM41", "the open state is left as it was"
    problems, parsed = dump_problems(text)
    assert problems == []
    assert differing_registers(parsed, memory) == []


def test_differing_registers_names_each_one():
    a = Memory.from_string(DUMP.decode(), profile=PX41CX)
    b = Memory.from_string(DUMP.decode(), profile=PX41CX)
    before = b.get_register(0x1A0).get_hex()
    b.set_register(0x1A0, Register.from_hex("0123456789abcd"))
    assert differing_registers(a, b) == [(0x1A0, before, "0123456789abcd")]


def test_dump_text_is_none_without_a_header():
    assert dump_text(b"\n\nOK\n") is None


# -- Checking a LOAD: the power-up flags (#94) ----------------------------------


def test_a_load_may_change_the_power_up_flags():
    """On the device, LOAD cleared flag 25 of a state that had it set."""
    sent = Memory.from_string(DUMP.decode(), profile=PX41CX)
    sent.status_registers.set_flag(25, True)
    sent.status_registers.set_flag(26, False)
    received = Memory.from_string(DUMP.decode(), profile=PX41CX)
    received.status_registers.set_flag(25, False)
    received.status_registers.set_flag(26, True)
    differences, changed = load_differences(sent, received)
    assert differences == []
    assert changed == [25, 26]


def test_other_flags_and_registers_still_count():
    sent = Memory.from_string(DUMP.decode(), profile=PX41CX)
    received = Memory.from_string(DUMP.decode(), profile=PX41CX)
    received.status_registers.set_flag(5, not sent.status_registers.get_flag(5))
    received.set_register(0x1A0, Register.from_hex("0123456789abcd"))
    differences, changed = load_differences(sent, received)
    assert [address for address, _a, _b in differences] == [0x0E, 0x1A0]
    assert changed == []


def test_checking_a_load_leaves_the_sent_state_alone():
    sent = Memory.from_string(DUMP.decode(), profile=PX41CX)
    sent.status_registers.set_flag(25, True)
    received = Memory.from_string(DUMP.decode(), profile=PX41CX)
    load_differences(sent, received)
    assert sent.status_registers.get_flag(25)
