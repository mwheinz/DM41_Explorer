"""Tests for Set Clock in PX41_Explorer (gui/px41/clock.py, #99), with a
fake link and a fake clock. Flashing's clock step is tested in
test_px41_flash.py. Requires a display (Xvfb in CI)."""

import json
import time
from datetime import datetime, timedelta
from unittest import mock

import pytest

pytest.importorskip("customtkinter")

from config import ProjectConfig, PX41Config
from engine.px41_link import PX41LinkError, dump_problems
from gui.px41 import clock
from gui.px41.app import PX41ExplorerApp
from gui.px41.calculator_menu import CLOCK_LABEL
from memory.program_text import encode_program_txt

START = datetime(2026, 12, 16, 21, 29, 10)
MOMENT = datetime(2026, 12, 16, 21, 30)


class Now:
    """The computer's clock, set by the test."""

    def __init__(self):
        self.time = START

    def __call__(self):
        return self.time


class FakeLink:
    """Stands in for PX41Link: records what it's sent, and can fail or
    run `on_send` (a test moving the clock on) while sending."""

    sent = []
    error = None
    on_send = None

    def __init__(self, port, is_cancelled):
        pass

    def send_load(self, text):
        FakeLink.sent.append(text)
        if FakeLink.on_send:
            FakeLink.on_send()
        if FakeLink.error:
            raise FakeLink.error


@pytest.fixture(scope="module")
def _shared_app(tmp_path_factory):
    folder = tmp_path_factory.mktemp("prefs")
    px41_prefs = folder / ".px41_test_prefs.json"
    px41_prefs.write_text(json.dumps({"log_directory": str(folder / "logs")}))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(PX41Config, "PREFS_FILE", px41_prefs)
        patch.setattr(ProjectConfig, "PREFS_FILE", folder / ".dm41_test_prefs.json")
        instance = PX41ExplorerApp()
        yield instance
        instance.destroy()


@pytest.fixture
def ask(monkeypatch):
    answer = mock.Mock(return_value=True)
    monkeypatch.setattr(clock, "ask_yes_no", answer)
    return answer


@pytest.fixture
def now():
    return Now()


@pytest.fixture
def app(_shared_app, ask, now):
    FakeLink.sent, FakeLink.error, FakeLink.on_send = [], None, None
    setter = _shared_app.clock
    setter.link_factory = FakeLink
    setter.now = now
    yield _shared_app
    if setter.dialog is not None and setter.dialog.winfo_exists():
        setter.dialog.destroy()
    setter.dialog = None
    # Lets Tk finish the closes, or later windows open slower and slower
    # (see test_px41_firmware_window.py's app fixture).
    _shared_app.update()


def _wait_for(app, condition, seconds=5.0):
    deadline = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        app.update()
        time.sleep(0.01)


def _steps(dialog):
    return dialog._steps.cget("text")


def _sent(app):
    """Opens Set Clock and clicks Send; returns the dialog once sent."""
    dialog = app.clock.set_clock()
    dialog._primary.invoke()
    _wait_for(app, lambda: not dialog._busy)
    return dialog


def test_the_calculator_menu_sets_the_clock(app):
    menu = app.calculator_menu.menu
    labels = [
        menu.entrycget(i, "label")
        for i in range(menu.index("end") + 1)
        if menu.type(i) == "command"
    ]
    assert CLOCK_LABEL in labels


def test_it_warns_that_load_replaces_the_memory(app, ask):
    app.clock.set_clock()
    message = ask.call_args.args[2]
    assert "replaces" in message and "Get State first" in message


def test_declining_does_nothing(app, ask):
    ask.return_value = False
    assert app.clock.set_clock() is None
    assert FakeLink.sent == []


def test_send_loads_clk_for_the_next_minute(app):
    _sent(app)
    (text,) = FakeLink.sent
    problems, memory = dump_problems(text)
    assert problems == []
    (program,) = memory.programs.list_programs()
    listing = encode_program_txt(memory.programs.get_program_bytes(program))
    assert "12.162026" in listing and "21.3000" in listing
    assert app.clock.moment == MOMENT


def test_the_dialog_counts_down_to_the_moment(app, now):
    dialog = _sent(app)
    assert "R/S AT 21:30" in _steps(dialog)
    assert "Press R/S in 50 s" in _steps(dialog)

    now.time = MOMENT - timedelta(seconds=0.4)
    app.clock.tick()
    assert "Press R/S in 1 s" in _steps(dialog)

    now.time = MOMENT + timedelta(seconds=0.1)
    app.clock.tick()
    assert "Press R/S NOW." in _steps(dialog)


def test_after_the_moment_it_reminds_about_send_state(app, now):
    dialog = _sent(app)
    now.time = MOMENT + timedelta(seconds=5)
    app.clock.tick()
    assert "Send State" in _steps(dialog)
    assert dialog._primary is None
    assert dialog._cancel_button.cget("text") == "Close"
    assert app.clock.moment is None


def test_a_load_that_ends_too_late_offers_to_send_again(app, now):
    def slow_load():
        now.time = MOMENT - timedelta(seconds=5)

    FakeLink.on_send = slow_load
    dialog = _sent(app)
    assert "too late" in dialog._status.cget("text")
    assert dialog._primary.cget("text") == "Send Again"
    assert app.clock.moment is None

    FakeLink.on_send = None
    dialog._primary.invoke()
    _wait_for(app, lambda: not dialog._busy)
    assert len(FakeLink.sent) == 2
    assert app.clock.moment == MOMENT + timedelta(minutes=1)


def test_a_failed_send_says_why(app):
    FakeLink.error = PX41LinkError("The calculator went off USB.")
    dialog = _sent(app)
    assert dialog.error == "The calculator went off USB."
    assert app.clock.moment is None
