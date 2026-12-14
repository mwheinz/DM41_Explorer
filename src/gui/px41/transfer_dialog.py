"""
The dialog PX41_Explorer shows while it gets a state from, or sends one
to, a PX-41CX (GitHub issue #94).

Each transfer needs the user at the calculator, so the dialog says what to
do there, shows what the app is waiting for, and runs the transfer off the
Tk thread, so the window keeps drawing and Cancel works. The work itself
belongs to gui/px41/transfer.py; this module only shows it.
"""

import logging
import platform
import queue
import threading

import customtkinter as ctk

from engine.px41_link import Cancelled, PX41LinkError
from gui.common.contrast import SECONDARY_TEXT, WARNING_TEXT
from gui.common.dialog_common import BUTTON_WIDTH, fit_dialog, scaled
from gui.common.fonts import font_for

logger = logging.getLogger(__name__)

# How often the Tk thread looks for the worker's result.
POLL_MS = 100
TEXT_WIDTH = 460


class TransferDialog(ctk.CTkToplevel):
    """A modal dialog for one transfer.

    `steps` says what to do on the calculator. `primary_text`, if given,
    is a button that starts the work (Send); without one the caller starts
    it at once with run() (Get, which must be listening before DUMP is
    pressed). `option_text`, if given, is a checkbox, ticked to start with;
    `option` reads it."""

    def __init__(
        self,
        master,
        title: str,
        steps: str,
        *,
        primary_text=None,
        on_primary=None,
        option_text=None,
    ):
        super().__init__(master)
        self.title(title)
        self.resizable(False, False)
        self.transient(master)
        if platform.system() == "Darwin" and hasattr(master, "_menubar"):
            self.config(menu=master._menubar)

        self._cancel = threading.Event()
        self._results = queue.Queue()
        self._busy = False
        self.error = None
        """The message of the last failure shown, for tests and the log."""

        self._steps = ctk.CTkLabel(
            self,
            text=steps,
            justify="left",
            anchor="w",
            width=scaled(TEXT_WIDTH),
            wraplength=scaled(TEXT_WIDTH),
        )
        self._steps.pack(padx=20, pady=(20, 8), anchor="w")
        self._status = ctk.CTkLabel(
            self,
            text="",
            justify="left",
            anchor="w",
            width=scaled(TEXT_WIDTH),
            wraplength=scaled(TEXT_WIDTH),
            text_color=SECONDARY_TEXT,
            font=font_for("small"),
        )
        self._status.pack(padx=20, pady=(0, 8), anchor="w")

        self._option_var = ctk.BooleanVar(value=True)
        if option_text:
            ctk.CTkCheckBox(self, text=option_text, variable=self._option_var).pack(
                padx=20, pady=(4, 8), anchor="w"
            )

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(padx=20, pady=(12, 20), fill="x")
        self._cancel_button = ctk.CTkButton(
            row, text="Cancel", width=scaled(BUTTON_WIDTH), command=self.cancel
        )
        self._cancel_button.pack(side="left")
        self._primary = None
        if primary_text:
            self._primary = ctk.CTkButton(
                row, text=primary_text, width=scaled(BUTTON_WIDTH), command=on_primary
            )
            self._primary.pack(side="right")
            self.bind("<Return>", lambda _event: self._press_primary())

        self.bind("<Escape>", lambda _event: self.cancel())
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        fit_dialog(self, TEXT_WIDTH + 40)
        self.grab_set()
        (self._primary or self._cancel_button).focus_set()

    @property
    def option(self) -> bool:
        return bool(self._option_var.get())

    def _press_primary(self):
        if self._primary is not None and self._primary.cget("state") == "normal":
            self._primary.invoke()

    def set_steps(self, text: str):
        self._steps.configure(text=text)

    def set_status(self, text: str, *, warning=False):
        self._status.configure(
            text=text, text_color=WARNING_TEXT if warning else SECONDARY_TEXT
        )

    def run(self, status: str, work, on_success):
        """Shows `status` and runs `work(is_cancelled)` on a worker thread.
        Its result goes to `on_success` on the Tk thread. A PX41LinkError
        is shown in the dialog (and logged) and the dialog stays open, so
        the user can read it; Cancelled closes the dialog."""
        self._busy = True
        self.error = None
        if self._primary is not None:
            self._primary.configure(state="disabled")
        self.set_status(status)

        def worker():
            try:
                self._results.put(("ok", work(self._cancel.is_set)))
            except Exception as e:  # handed to the Tk thread, which decides
                self._results.put(("error", e))

        threading.Thread(target=worker, daemon=True).start()
        self.after(POLL_MS, lambda: self._poll(on_success))

    def _poll(self, on_success):
        try:
            kind, value = self._results.get_nowait()
        except queue.Empty:
            if self.winfo_exists():
                self.after(POLL_MS, lambda: self._poll(on_success))
            return
        self._busy = False
        if kind == "ok":
            on_success(value)
        elif isinstance(value, Cancelled):
            logger.info("%s: cancelled", self.title())
            self.destroy()
        elif isinstance(value, PX41LinkError):
            self.fail(str(value))
        else:
            logger.error("%s failed", self.title(), exc_info=value)
            self.fail(f"Something went wrong: {value}")

    def fail(self, message: str):
        """Shows `message` as the outcome, logs it, and leaves Close."""
        logger.error("%s: %s", self.title(), message)
        self.error = message
        self.set_status(message, warning=True)
        self.finish()

    def finish(self, status: str = None):
        """The transfer is over: only a Close button is left."""
        if status is not None:
            self.set_status(status)
        if self._primary is not None:
            self._primary.pack_forget()
            self._primary = None
        self._cancel_button.configure(text="Close")
        self._cancel_button.focus_set()

    def cancel(self):
        """Cancel, Escape or the close box. A transfer under way is asked to
        stop; the dialog closes once it has (see _poll)."""
        if self._busy:
            self._cancel.set()
            self.set_status("Cancelling...")
            return
        self.destroy()
