"""
The dialog PX41_Explorer shows while it gets a state from, or sends one
to, a PX-41CX (GitHub issue #94).

Each transfer needs the user at the calculator, so the dialog says what to
do there, shows what the app is waiting for, and runs the transfer off the
Tk thread, so the window keeps drawing and Cancel works. The work itself
belongs to gui/px41/transfer.py; this module only shows it.

A firmware flash (gui/px41/flash.py, #98) runs several stages in one
dialog: set_primary() offers the next one, post_status() reports progress
from the worker, and set_cancellable(False) holds Cancel while the chip is
being written.
"""

import logging
import platform
import queue
import threading

import customtkinter as ctk

from engine.px41_link import Cancelled, PX41LinkError
from px41.updi import UpdiCancelled, UpdiError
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
    pressed). `option_text`, if given, is a checkbox, ticked to start with unless
    `option_value` is False; `option` reads it. It is locked once the work
    starts, since callers read it only at the end (#109)."""

    def __init__(
        self,
        master,
        title: str,
        steps: str,
        *,
        primary_text=None,
        on_primary=None,
        option_text=None,
        option_value=True,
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
        self._cancellable = True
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

        self._option_var = ctk.BooleanVar(value=bool(option_value))
        self._option_box = None
        if option_text:
            self._option_box = ctk.CTkCheckBox(
                self, text=option_text, variable=self._option_var
            )
            self._option_box.pack(padx=20, pady=(4, 8), anchor="w")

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

    def set_primary(self, text: str, command):
        """Shows the primary button as `text`, running `command`, enabled;
        for the next stage of a dialog that runs several."""
        if self._primary is None:
            self._primary = ctk.CTkButton(
                self._cancel_button.master, width=scaled(BUTTON_WIDTH)
            )
            self._primary.pack(side="right")
            self.bind("<Return>", lambda _event: self._press_primary())
        self._primary.configure(text=text, command=command, state="normal")
        self._cancel_button.configure(text="Cancel")
        self._primary.focus_set()
        self._grow()

    def set_cancellable(self, cancellable: bool):
        """Whether Cancel, Escape and the close box work; not while the
        chip is being written (#98)."""
        self._cancellable = cancellable
        self._cancel_button.configure(state="normal" if cancellable else "disabled")

    def post_status(self, text: str):
        """set_status() from the worker thread: shown on the next poll."""
        self._results.put(("status", text))

    def _grow(self):
        """Makes the dialog big enough for what it shows now: its text and
        buttons change from step to step (#98), but fit_dialog() sized it
        for the first one. It never shrinks or moves."""
        self.update_idletasks()
        undo = self._reverse_window_scaling
        width = undo(max(self.winfo_width(), self.winfo_reqwidth()))
        height = undo(max(self.winfo_height(), self.winfo_reqheight()))
        if (width, height) != (undo(self.winfo_width()), undo(self.winfo_height())):
            self.minsize(width, height)
            self.geometry(f"{width}x{height}")

    def set_steps(self, text: str):
        self._steps.configure(text=text)
        self._grow()

    def set_status(self, text: str, *, warning=False):
        self._status.configure(
            text=text, text_color=WARNING_TEXT if warning else SECONDARY_TEXT
        )
        self._grow()

    def run(self, status: str, work, on_success):
        """Shows `status` and runs `work(is_cancelled)` on a worker thread.
        Its result goes to `on_success` on the Tk thread. A PX41LinkError
        is shown in the dialog (and logged) and the dialog stays open, so
        the user can read it; Cancelled closes the dialog."""
        self._busy = True
        self._cancel.clear()
        self.error = None
        if self._primary is not None:
            self._primary.configure(state="disabled")
        if self._option_box is not None:
            self._option_box.configure(state="disabled")  # #109
        self.set_status(status)

        def worker():
            try:
                self._results.put(("ok", work(self._cancel.is_set)))
            except Exception as e:  # handed to the Tk thread, which decides
                self._results.put(("error", e))

        threading.Thread(target=worker, daemon=True).start()
        self.after(POLL_MS, lambda: self._poll(on_success))

    def _poll(self, on_success):
        while True:
            try:
                kind, value = self._results.get_nowait()
            except queue.Empty:
                if self.winfo_exists():
                    self.after(POLL_MS, lambda: self._poll(on_success))
                return
            if kind != "status":
                break
            self.set_status(value)
        self._busy = False
        if kind == "ok":
            on_success(value)
        elif isinstance(value, (Cancelled, UpdiCancelled)):
            logger.info("%s: cancelled", self.title())
            self.destroy()
        elif isinstance(value, (PX41LinkError, UpdiError)):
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
        self.set_cancellable(True)
        self._cancel_button.configure(text="Close")
        self._cancel_button.focus_set()

    def cancel(self):
        """Cancel, Escape or the close box. A transfer under way is asked to
        stop; the dialog closes once it has (see _poll)."""
        if not self._cancellable:
            return
        if self._busy:
            self._cancel.set()
            self.set_status("Cancelling...")
            return
        self.destroy()
