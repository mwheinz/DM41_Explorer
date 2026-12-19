"""
Flashing a firmware image to the PX-41CX (GitHub issue #98, step 6 of
#87), the procedure proven by hand in #87 (7.5, 7.6), in one dialog.

Every UPDI session clears the calculator's memory and resets its clock.
The user is warned before starting (Get State saves the memory, #94); the
app doesn't save it itself, as that made every flash two more trips to
the calculator. A flash is:

1. Switch to FLASH; read the installed firmware back until two reads
   agree, check it, and save it as the recovery image.
2. Check the image against it (px41.flash_changes): an edit of the
   installed firmware (slots, Info lines, language) takes one
   confirmation, other firmware a second one naming both versions.
3. Write it (pymcuprog erases, writes) and read it back until a read
   matches, or two agree that it doesn't: then offer the recovery image.
4. Switch back to RUN. If the user left "Then set the clock" ticked (it
   is remembered in Preferences), the dialog goes on to set the clock
   with a loaded program (gui/px41/clock.py, #99).

Each flash gets a folder in the backup folder (Preferences > Backups,
#107) holding the recovery image and a report of every step, written as
it goes, so a flash cut short still leaves them. If the folder can't be
written, the flash stops before it touches the calculator. Cancel works
until the write starts.

From the start of the write until it reads back, the folder is marked to
be kept (px41/backups.py); if it doesn't read back, the mark stays. When
the flash ends, the backup folder is pruned to the newest N backups.

Firmware > Read Installed Firmware... (#113) is step 1 alone, then step
4: the read is kept in the backup folder like a flash's, and opened in a
Firmware window when the dialog closes, to edit and flash back.
"""

import datetime
import logging
import time
from pathlib import Path
from tkinter import messagebox

from engine.px41_link import find_port
from gui.common.dialog_common import ask_yes_no
from gui.px41.transfer_dialog import TransferDialog
from config import PreferencesError
from px41 import Firmware, Updi, UpdiCancelled, UpdiError, flash_changes
from px41 import backups

logger = logging.getLogger(__name__)

MAX_READS = 4  # reads of the flash before giving up on two agreeing
PORT_WAIT = 30.0  # seconds to wait for the port after a switch move
PORT_POLL = 0.5

TITLE = "Flash PX-41CX"
INTRO = (
    "Flashing replaces the calculator's firmware, and it ERASES THE "
    "CALCULATOR'S MEMORY and resets its clock: every flashing session does. "
    "To keep the memory, cancel and use Get State first, then Send State "
    "after the flash.\n\n"
    "It takes a few minutes and two moves of the RUN/FLASH switch. Keep the "
    "calculator plugged in until the app says it's done."
)
READ_STEPS = (
    "Set the switch to FLASH (the calculator leaves USB for a moment), then "
    "click Continue. The app reads the installed firmware first and keeps it "
    "as a recovery image."
)
WRITE_STEPS = "Writing the firmware. Leave the switch on FLASH."
AFTER_STEPS = (
    "Set the switch back to RUN. The memory was cleared, and the clock reset "
    "to 2021-03-05 01:00: set the time and date on the calculator."
)
CLOCK_STEPS = (
    "Set the switch back to RUN. The memory was cleared, and the clock reset "
    "to 2021-03-05 01:00.\n\n"
    "To set the clock: choose COM, then LOAD, on the PX-41CX, then click "
    "Send. Or click Close and set it on the calculator."
)
CLOCK_OPTION = "Then set the calculator's clock"

READ_TITLE = "Read Installed Firmware"
READ_INTRO = (
    "Read the PX-41CX's firmware, to edit it and flash it back?\n\n"
    "Reading the firmware ERASES THE CALCULATOR'S MEMORY and resets its "
    "clock: every flashing session does, even one that only reads. To keep "
    "the memory, cancel and use Get State first, then Send State after.\n\n"
    "It takes a minute or two and two moves of the RUN/FLASH switch."
)
READ_ALONE_STEPS = (
    "Set the switch to FLASH (the calculator leaves USB for a moment), then "
    "click Continue. The app reads the installed firmware, keeps it in the "
    "backup folder, and opens it in a Firmware window when you close this."
)


class Flash:
    """Flashes images for the main window `app`. The factories and
    `backup_root` are for tests: `updi_factory(port, is_cancelled=...)`
    makes a UPDI session (px41.Updi), `find(explicit)` finds the port, and
    `backup_root` replaces the backup folder in Preferences."""

    def __init__(
        self,
        app,
        *,
        updi_factory=Updi,
        find=find_port,
        backup_root=None,
        sleep=None,
    ):
        self.app = app
        self.updi_factory = updi_factory
        self.find = find
        self.backup_root = Path(backup_root) if backup_root else None
        self._sleep = sleep or time.sleep
        self.dialog = None
        self.folder = None
        self.image = None
        self.read_path = None  # a read to open when the dialog closes (#113)
        self.on_read = None

    # -- Starting -----------------------------------------------------------------

    def start(self, image: Firmware, name: str, *, recovery=False, parent=None):
        """Flashes `image` (called `name` in what the user reads). A
        `recovery` image is one the user chose to put back, so it isn't
        compared with the installed firmware as an edit. `parent` is the
        window the flash started from (a Firmware window, or the main
        window): the dialog stays over it, and it comes back to the front
        when the dialog closes, rather than the main window (#98)."""
        parent = parent or self.app
        problems = image.problems()
        if problems:
            message = f"{name} looks damaged, so it isn't flashed:\n\n" + "\n".join(
                problems
            )
            logger.error(message)
            messagebox.showerror("Not Flashed", message, parent=parent)
            return None
        return self._begin(
            parent,
            TITLE,
            f"Flash {name} to the PX-41CX?\n\n{INTRO}",
            READ_STEPS,
            f"Flash of {name} (firmware {image.version}) started.",
            image=image,
            name=name,
            recovery=recovery,
        )

    def read(self, *, on_read=None, parent=None):
        """Firmware > Read Installed Firmware... (#113): reads the installed
        firmware into a backup folder, as a flash's first step does, and
        when the dialog closes calls `on_read(path)` with the image saved,
        to open it in a Firmware window. A damaged read isn't passed on."""
        return self._begin(
            parent or self.app,
            READ_TITLE,
            READ_INTRO,
            READ_ALONE_STEPS,
            "Read of the installed firmware started.",
            on_read=on_read,
        )

    def _begin(
        self,
        parent,
        title,
        question,
        steps,
        started,
        *,
        image=None,
        name=None,
        recovery=False,
        on_read=None,
    ):
        """Asks `question`, makes the backup folder, and opens the dialog
        at step 1. `image` is None for a read alone."""
        if not ask_yes_no(parent, title, question):
            return None
        try:
            self.folder = self._new_folder()
        except OSError as e:
            what = "read" if image is None else "flashed"
            message = (
                f"The backup folder {self.root()} can't be written, so nothing "
                f"was {what}: the installed firmware is always kept there "
                f"first.\n\n{e}\n\nChoose another folder in Preferences > "
                "Backups."
            )
            logger.error(message)
            messagebox.showerror(f"Not {what.title()}", message, parent=parent)
            return None
        self.image, self.name, self.recovery = image, name, recovery
        self.on_read, self.read_path = on_read, None
        self.written = False
        self.failed = False
        self._log(started)
        self.parent = parent
        dialog = self.dialog = TransferDialog(
            parent,
            title,
            steps,
            primary_text="Continue",
            on_primary=self._read_installed,
            option_text=CLOCK_OPTION,
            option_value=self.app.config_store.set_clock_after_flash,
        )
        dialog.bind("<Destroy>", lambda event: self._on_closed(event, dialog), add="+")
        return dialog

    def _on_closed(self, event, dialog):
        """Brings the window the flash started from back to the front:
        closing a dialog otherwise raises the main window over it."""
        if event.widget is not dialog:
            return  # a child widget's <Destroy>
        parent = self.parent
        if parent.winfo_exists():
            parent.after_idle(lambda: parent.winfo_exists() and parent.lift())
            parent.after_idle(lambda: parent.winfo_exists() and parent.focus_force())
        path, self.read_path = self.read_path, None
        if path is not None and self.on_read is not None:
            # After the lift above, so the new window ends up in front.
            on_read = self.on_read
            self.app.after_idle(lambda: on_read(path))

    def root(self) -> Path:
        """The backup folder: Preferences > Backups (#107)."""
        return self.backup_root or self.app.config_store.backup_folder

    def _new_folder(self) -> Path:
        """This flash's folder in the backup folder, which is checked to be
        writable first. Raises OSError."""
        root = self.root()
        backups.check_writable(root)
        stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
        folder = root / stamp
        folder.mkdir(exist_ok=True)
        (folder / backups.REPORT).touch()
        return folder

    def _log(self, line: str):
        """A line in the flash's report, and in the app's log."""
        logger.info("Flash: %s", line)
        stamp = datetime.datetime.now().strftime("%H:%M:%S")
        with open(self.folder / "report.txt", "a", encoding="utf-8") as report:
            report.write(f"{stamp}  {line}\n")

    def _port(self):
        return self.app.config_store.serial_port or None

    # -- 1. The installed firmware ------------------------------------------------

    def _wait_for_port(self, is_cancelled):
        waited = 0.0
        while True:
            if is_cancelled():
                raise UpdiCancelled("Cancelled.")
            port = self.find(self._port())
            if port:
                return port
            if waited >= PORT_WAIT:
                raise UpdiError(
                    "The calculator didn't come back on USB. Is it plugged in, "
                    "with the switch on FLASH?"
                )
            self._sleep(PORT_POLL)
            waited += PORT_POLL

    def _progress(self, verb):
        dialog = self.dialog
        return lambda done, total: dialog.post_status(f"{verb}: {done * 100 // total}%")

    def _read_agreeing(self, updi, is_cancelled, expect=None):
        """Reads flash until a read equals `expect`, or two reads agree.
        Returns the data and whether it equals `expect`."""
        reads = []
        for number in range(1, MAX_READS + 1):
            try:
                data = updi.read_flash(self._progress(f"Reading, pass {number}"))
            except UpdiCancelled:
                raise
            except UpdiError as e:
                self._log(f"Read {number} failed: {e}")
                continue
            if expect is not None and data == expect:
                return data, True
            if data in reads:
                return data, expect is None
            reads.append(data)
        raise UpdiError(
            f"{MAX_READS} reads of the firmware didn't agree: the link is "
            "losing bytes. Check the cable and try again."
        )

    def _read_installed(self):
        def work(is_cancelled):
            try:
                port = self._wait_for_port(is_cancelled)
                with self.updi_factory(port, is_cancelled=is_cancelled) as updi:
                    data, _ = self._read_agreeing(updi, is_cancelled)
                    return updi.device, data
            except UpdiCancelled:
                return None  # the session may have cleared the memory already

        self.dialog.run(
            "Waiting for the calculator on FLASH...", work, self._on_installed
        )

    def _on_installed(self, result):
        if result is None:
            self._log("Cancelled before writing; the firmware is unchanged.")
            self._finish(
                "Cancelled: the firmware is unchanged, but the memory may have "
                "been cleared."
            )
            return
        device, data = result
        self.installed = Firmware(data)
        path = self.folder / "installed.hex"
        self.installed.save(path)
        self._log(
            f"Installed firmware {self.installed.version} read from the "
            f"{device.upper()} and saved to {path} (the recovery image)."
        )
        if self.image is None:
            self._on_read_alone(path)
            return
        regions, edit = flash_changes(self.installed, self.image)
        if not regions:
            self._log("The calculator already holds this image: nothing written.")
            self._finish("The calculator already holds this image.")
            return
        if not self._confirm(regions, edit):
            self._log("Flash declined; the installed firmware is unchanged.")
            self._finish("Not flashed. The installed firmware is unchanged.")
            return
        self._write(self.image.data, self.name)

    def _on_read_alone(self, path):
        """The end of Read Installed Firmware... (#113)."""
        problems = self.installed.problems()
        if problems:
            message = "The firmware read looks damaged, so it isn't opened:\n\n"
            message += "\n".join(problems)
            logger.warning(message)
            self._log(message.replace("\n\n", " ").replace("\n", "; "))
            self._finish(message, summary="The firmware read looks damaged.")
            return
        self.read_path = path
        self._finish(
            f"Read the installed firmware {self.installed.version}. It opens "
            "in a Firmware window when you close this.",
            summary=f"Installed firmware {self.installed.version} read.",
        )

    def _confirm(self, regions, edit) -> bool:
        listing = "\n".join(f"  {r[0].upper()}{r[1:]}" for r in regions[:12])
        if len(regions) > 12:
            listing += f"\n  and {len(regions) - 12} more"
        installed, image = self.installed.version, self.image.version
        if edit and not self.recovery:
            return ask_yes_no(
                self.dialog,
                TITLE,
                f"{self.name} changes, from the installed firmware:\n\n{listing}"
                "\n\nWrite it?",
            )
        if self.recovery:
            return ask_yes_no(
                self.dialog,
                TITLE,
                f"Put {self.name} (firmware {image}) back in place of the "
                f"installed firmware ({installed})?",
            )
        if not ask_yes_no(
            self.dialog,
            TITLE,
            f"{self.name} is other firmware, not an edit of the installed one. "
            f"Installed: {installed}. To write: {image}. They differ in:\n\n"
            f"{listing}\n\nWrite it?",
        ):
            return False
        return ask_yes_no(
            self.dialog,
            TITLE,
            "Firmware for another board or display shows garbage until a good "
            "image goes back, and only the recovery image just saved fits this "
            f"calculator for certain:\n\n{self.folder / 'installed.hex'}\n\n"
            f"Write {image} over {installed} anyway?",
        )

    # -- 2. Writing ---------------------------------------------------------------

    def _write(self, data, name):
        self._log(f"Writing {name}.")
        # Until it reads back, the recovery image may be needed: if the
        # write fails or the app stops, this backup must survive pruning.
        self._keep(f"Writing {name} hadn't been read back.")
        self.dialog.set_steps(WRITE_STEPS)
        self.dialog.set_cancellable(False)

        def work(is_cancelled):
            port = self._wait_for_port(lambda: False)
            with self.updi_factory(port) as updi:
                updi.write_flash(data, self._progress("Writing"))
                _back, same = self._read_agreeing(updi, lambda: False, expect=data)
                return same

        self.dialog.run(
            "Writing. Don't unplug the calculator or move the switch.",
            work,
            lambda same: self._on_written(same, name),
        )

    def _on_written(self, same, name):
        self.dialog.set_cancellable(True)
        if not same:
            message = (
                f"The calculator doesn't hold {name}: two reads after the write "
                "agree on something else. Flash the recovery image."
            )
            self.failed = True
            self._keep(message)
            self._log(message)
            self.dialog.set_status(
                f"{message}\n\nThis backup is kept, however many flashes follow.",
                warning=True,
            )
            self.dialog.set_primary("Flash Recovery Image", self._flash_recovery)
            return
        self._log(f"{name} written and read back: it matches.")
        if not self.failed:
            self._unkeep()
        self.written = True
        self._finish(f"Flashed {name}; it reads back as written.")

    def _flash_recovery(self):
        self._write(self.installed.data, "the recovery image")

    def _keep(self, reason: str):
        try:
            backups.mark_kept(self.folder, reason)
        except OSError as e:
            self._log(f"Could not mark this backup to be kept: {e}")

    def _unkeep(self):
        try:
            backups.unmark_kept(self.folder)
        except OSError as e:
            self._log(f"Could not unmark this backup: {e}")

    def _prune(self):
        """Deletes the oldest backups beyond the newest N (#107). A failure
        goes in the report and the log, and never stops the flash."""
        keep = self.app.config_store.backups_to_keep
        removed, failed = backups.prune(self.root(), keep, current=self.folder)
        if removed:
            names = ", ".join(folder.name for folder in removed)
            self._log(f"Deleted {len(removed)} old backup(s), keeping {keep}: {names}")
        for folder, error in failed:
            logger.warning("Could not delete old backup %s: %s", folder, error)
            self._log(f"Could not delete old backup {folder.name}: {error}")

    # -- 3. Done --------------------------------------------------------------------

    def _finish(self, outcome: str, summary: str = None):
        """Ends the flash. Every UPDI session resets the clock, so the
        clock step follows whatever the outcome, if it's ticked. `outcome`
        goes in the dialog; `summary`, if given, in the main window's
        status bar instead, where the dialog's instructions make no sense."""
        self._prune()
        self._log(f"Done: {outcome}")
        kept = "Recovery image" if self.image is not None else "Firmware read"
        status = f"{outcome}\n\n{kept} and report: {self.folder}"
        if self.written:
            summary = "Firmware flashed."
        self.app.set_status(summary or outcome)
        set_clock = self.dialog.option
        self._remember_clock_option(set_clock)
        clock = getattr(self.app, "clock", None)
        if set_clock and clock is not None:
            self.dialog.set_status(status)
            clock.continue_in(self.dialog, CLOCK_STEPS, final_status=status)
            return
        self.dialog.set_steps(AFTER_STEPS)
        self.dialog.finish(status)

    def _remember_clock_option(self, value: bool):
        config = self.app.config_store
        if config.set_clock_after_flash == value:
            return
        config.set_clock_after_flash = value
        try:
            config.save()
        except PreferencesError as e:
            logger.warning("Could not remember the clock option: %s", e)
