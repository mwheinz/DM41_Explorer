"""
Get State and Send State in PX41_Explorer (GitHub issue #94): the
calculator's COM DUMP and COM LOAD, through engine/px41_link.py.

Get State listens for a DUMP and opens it as a new, unsaved buffer. Send
State checks the state fits a PX-41CX, warns that LOAD replaces the
calculator's memory, sends it when the user is in COM LOAD, and then (by
default) asks for a DUMP and compares it with what was sent, since LOAD
answers OK without checking anything (#87, 7.4).
"""

import logging
from tkinter import messagebox

from engine.px41_link import PX41Link, dump_problems, load_differences, load_text
from memory import ERROR, PX41CX, WARNING, Memory, check_profile_fit, format_findings
from gui.common.dialog_common import ask_yes_no
from gui.px41.transfer_dialog import TransferDialog

logger = logging.getLogger(__name__)

GET_STEPS = (
    "On the PX-41CX: set the switch to RUN, choose COM, then DUMP.\n\n"
    "The calculator must be plugged in by USB. The state opens as a new, "
    "unsaved buffer."
)
SEND_STEPS = (
    "On the PX-41CX: set the switch to RUN, choose COM, then LOAD.\n\n"
    "Then click Send. Don't cancel LOAD on the calculator once it has "
    "started: that clears its memory (MEMORY LOST)."
)
VERIFY_STEPS = (
    "The calculator answered OK. To check what it loaded, choose COM, then "
    "DUMP, on the PX-41CX."
)
VERIFY_OPTION = "Check the load afterwards with a DUMP"


class Transfer:
    """Get State and Send State for the main window `app`.

    `link_factory(port, is_cancelled)` makes the link; tests replace it
    with a fake calculator."""

    def __init__(self, app, link_factory=PX41Link):
        self.app = app
        self.link_factory = link_factory
        self.dialog = None
        """The open transfer dialog, if any."""

    def _link(self, is_cancelled):
        return self.link_factory(
            self.app.config_store.serial_port or None, is_cancelled
        )

    def _where(self) -> str:
        """Which port a transfer uses, for the dialog's status line, so a
        port chosen in Preferences that isn't the calculator's shows."""
        port = self.app.config_store.serial_port
        return f"on {port}" if port else "on the PX-41CX's USB port"

    # -- Get State ------------------------------------------------------------

    def get_state(self):
        app = self.app
        if not app.confirm_discard("read the calculator's memory"):
            return None
        dialog = self.dialog = TransferDialog(app, "Get State from PX-41CX", GET_STEPS)
        dialog.run(
            f"Waiting for the dump {self._where()}...",
            lambda is_cancelled: self._link(is_cancelled).receive_dump(),
            lambda text: self._on_dump(dialog, text),
        )
        return dialog

    def _on_dump(self, dialog, text):
        app = self.app
        _problems, memory = dump_problems(text)
        logger.info("State received from the PX-41CX.")
        app.replace_memory(memory)
        app.set_status("Memory state read from the PX-41CX.")
        dialog.destroy()

    # -- Send State -----------------------------------------------------------

    def send_state(self):
        app = self.app
        memory = app.memory
        findings = check_profile_fit(memory, PX41CX)
        errors = [f for f in findings if f.level == ERROR]
        warnings = [f for f in findings if f.level == WARNING]
        for finding in findings:
            logger.warning("Send check (%s): %s", finding.level, finding)
        if errors:
            logger.error("Not sent to the PX-41CX: %s", format_findings(errors))
            messagebox.showerror(
                "Cannot Send to PX-41CX",
                "This memory state cannot be sent to a PX-41CX:\n\n"
                f"{format_findings(errors)}\n\nNothing was sent.",
            )
            return None

        message = (
            "LOAD replaces all of the PX-41CX's memory with the open state. "
            "If you may want the calculator's memory back, cancel and use "
            "Get State first."
        )
        if warnings:
            message += (
                "\n\nThese will not work on a PX-41CX:\n\n"
                f"{format_findings(warnings)}\n\nSend it anyway?"
            )
        else:
            message += "\n\nContinue?"
        if not ask_yes_no(app, "Send State to PX-41CX", message):
            return None

        text = load_text(memory)
        sent = Memory.from_string(text, profile=PX41CX)
        dialog = self.dialog = TransferDialog(
            app,
            "Send State to PX-41CX",
            SEND_STEPS,
            primary_text="Send",
            on_primary=lambda: self._send(dialog, text, sent),
            option_text=VERIFY_OPTION,
        )
        return dialog

    def _send(self, dialog, text, sent):
        dialog.run(
            f"Sending {self._where()}. If the calculator isn't in LOAD yet, "
            "choose it now: the state goes again once LOAD starts.",
            lambda is_cancelled: self._link(is_cancelled).send_load(text),
            lambda _result: self._on_sent(dialog, sent),
        )

    def _on_sent(self, dialog, sent):
        logger.info("State sent to the PX-41CX; it answered OK.")
        if not dialog.option:
            self.app.set_status("Memory state sent to the PX-41CX.")
            dialog.finish("Sent. The calculator answered OK.")
            return
        dialog.set_steps(VERIFY_STEPS)
        dialog.run(
            f"Waiting for the dump {self._where()}...",
            lambda is_cancelled: self._link(is_cancelled).receive_dump(),
            lambda text: self._on_verify_dump(dialog, sent, text),
        )

    def _on_verify_dump(self, dialog, sent, text):
        _problems, received = dump_problems(text)
        differences, changed_flags = load_differences(sent, received)
        if differences:
            shown = ", ".join(f"{address:03x}" for address, _a, _b in differences[:8])
            more = len(differences) - 8
            dialog.fail(
                f"The load didn't arrive intact: {len(differences)} registers "
                f"differ ({shown}{f' and {more} more' if more > 0 else ''}). "
                "Send it again."
            )
            self.app.set_status("The PX-41CX's memory doesn't match what was sent.")
            return
        logger.info("Load checked: the PX-41CX holds what was sent.")
        self.app.set_status("Memory state sent to the PX-41CX and checked.")
        status = "Sent and checked: the calculator holds what was sent."
        if changed_flags:
            flags = ", ".join(str(n) for n in changed_flags)
            logger.info("LOAD changed power-up flags %s, as expected.", flags)
            status += (
                f" Flags the calculator sets itself at power-up changed, as "
                f"LOAD changes them: {flags}."
            )
        dialog.set_steps("Done.")
        dialog.finish(status)
