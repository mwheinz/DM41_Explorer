"""
Set Clock in PX41_Explorer (GitHub issue #99): sets the PX-41CX's clock
with a program, since the calculator has no serial command for it.

The app LOADs a fresh memory holding CLK (px41/clock.py), which sets the
date and waits at a PROMPT showing the minute it was built for. The
dialog counts down to that minute; the user presses R/S at zero, and CLK
sets the time. It is offered on its own (Calculator > Set Clock..., which
warns that LOAD replaces the memory) and as the last step of a flash
(gui/px41/flash.py), which has just cleared the memory anyway.
"""

import logging
import math
from datetime import datetime, timedelta

from engine.px41_link import PX41Link, load_text
from gui.common.dialog_common import ask_yes_no
from gui.px41.transfer_dialog import TransferDialog
from px41.clock import PROGRAM_NAME, clock_moment, clock_prompt, clock_state

logger = logging.getLogger(__name__)

TITLE = "Set PX-41CX Clock"
WARNING = (
    "Setting the clock loads a small program with COM LOAD, which replaces "
    "all of the PX-41CX's memory. If you may want the calculator's memory "
    "back, cancel and use Get State first.\n\nContinue?"
)
SEND_STEPS = (
    "On the PX-41CX: set the switch to RUN, choose COM, then LOAD. Then "
    f"click Send.\n\nThe app sends a program, {PROGRAM_NAME}, that sets the "
    "date, and the time when you press R/S at the moment the app shows."
)
DONE_STEPS = (
    "Done. If you pressed R/S at 0, the clock is set to the second: XEQ "
    "CLOCK shows it.\n\n"
    f"{PROGRAM_NAME} stays in the calculator's memory. To put back a memory "
    "you saved with Get State, use Send State."
)
MIN_LEFT = timedelta(seconds=10)
"""The least time left, once the program has loaded, to start it."""
TICK_MS = 50
NOW_SHOWN = timedelta(seconds=3)
"""How long "Press R/S now" stays before the dialog says it's done."""


def run_steps(moment: datetime, left: str) -> str:
    """What to do once CLK has loaded, with the countdown `left`."""
    return (
        f"Press R/S on the calculator now: it shows {clock_prompt(moment)}. "
        f"(If it doesn't, press XEQ, ALPHA, {PROGRAM_NAME}, ALPHA.)\n\n"
        f"Then press R/S again when the count reaches 0.\n\n{left}"
    )


class SetClock:
    """Sets the clock for the main window `app`. `link_factory(port,
    is_cancelled)` makes the link and `now()` reads the computer's clock;
    tests replace both."""

    def __init__(self, app, link_factory=PX41Link, now=datetime.now):
        self.app = app
        self.link_factory = link_factory
        self.now = now
        self.dialog = None
        self.moment = None
        """The minute the loaded CLK sets, once it has loaded."""
        self.final_status = None

    def _link(self, is_cancelled):
        return self.link_factory(
            self.app.config_store.serial_port or None, is_cancelled
        )

    def set_clock(self):
        """Calculator > Set Clock...: warns, then opens the dialog."""
        if not ask_yes_no(self.app, TITLE, WARNING):
            return None
        self.moment = self.final_status = None
        self.dialog = TransferDialog(
            self.app, TITLE, SEND_STEPS, primary_text="Send", on_primary=self._send
        )
        return self.dialog

    def continue_in(self, dialog, steps: str, final_status: str = None):
        """Goes on in `dialog` (a flash's, #98) to set the clock, after
        `steps`, which say how to get to COM LOAD. `final_status` is shown
        again at the end: the flash's outcome."""
        self.dialog = dialog
        self.moment = None
        self.final_status = final_status
        dialog.set_steps(steps)
        dialog.set_primary("Send", self._send)

    def _send(self):
        """Builds CLK for a minute far enough ahead, and LOADs it."""
        dialog = self.dialog
        moment = clock_moment(self.now())
        text = load_text(clock_state(moment))
        logger.info("Sending %s to set the clock to %s.", PROGRAM_NAME, moment)
        dialog.run(
            f"Sending {PROGRAM_NAME}. If the calculator isn't in COM LOAD yet, "
            "choose it now.",
            lambda is_cancelled: self._link(is_cancelled).send_load(text),
            lambda _result: self._on_sent(moment),
        )

    def _on_sent(self, moment):
        dialog = self.dialog
        if moment - self.now() < MIN_LEFT:
            logger.warning(
                "%s loaded too late to start before %s.", PROGRAM_NAME, moment
            )
            dialog.set_status(
                f"{PROGRAM_NAME} loaded, but too late to start it before "
                f"{moment:%H:%M}. Choose COM, then LOAD, again and click Send "
                "Again.",
                warning=True,
            )
            dialog.set_primary("Send Again", self._send)
            return
        logger.info("%s loaded; counting down to %s.", PROGRAM_NAME, moment)
        self.moment = moment
        dialog.set_status(f"{PROGRAM_NAME} loaded. The calculator answered OK.")
        self.tick()

    def tick(self):
        """Shows the time left to `moment`, and goes on until it has
        passed; public for tests, which call it with their own clock."""
        dialog = self.dialog
        if dialog is None or not dialog.winfo_exists() or self.moment is None:
            return
        left = self.moment - self.now()
        if left > timedelta(0):
            seconds = math.ceil(left.total_seconds())
            dialog.set_steps(run_steps(self.moment, f"Press R/S in {seconds} s"))
        elif left > -NOW_SHOWN:
            dialog.set_steps(run_steps(self.moment, "Press R/S NOW."))
        else:
            self._done()
            return
        dialog.after(TICK_MS, self.tick)

    def _done(self):
        logger.info("Clock countdown to %s finished.", self.moment)
        self.moment = None
        self.dialog.set_steps(DONE_STEPS)
        self.dialog.finish(self.final_status)
        self.app.set_status("Clock program run on the PX-41CX.")
