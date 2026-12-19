"""
The main window every app in this repository is built on (GitHub issue #91):
the tabs, the status bar, the open memory buffer, the mode, Preferences and
shutdown.

`MainWindow` is the same in every app. An app subclasses it, names itself
(APP_NAME, LOG_BASENAME, ABOUT_TEXT) and fills in the hooks for whatever
its calculator adds -- DM41_Explorer's DM41L serial console, for one (see
gui/dm41/app.py). The hooks default to "nothing to add".

The rest of the window's work is done by helpers it owns, each in its own
module (GitHub issue #77):

- `menus` (gui/common/menus.py): the menu bar, keyboard shortcuts and Open Recent;
- `mode_switcher` (gui/common/device_mode.py): changing the mode;
- `state_files` (gui/common/state_files.py): opening and saving state files;
- `xrom_libraries` (gui/common/tools_actions.py, with Pack Memory): the XROM
  libraries in use;
- `window_size` (gui/common/window_state.py): the remembered size and position.
"""

import logging
import logging.handlers
import sys
from pathlib import Path
import platform
from tkinter import messagebox
from typing import NamedTuple, Optional

import customtkinter as ctk

from memory import Memory

from config import ProjectConfig
from gui.common import fonts
from gui.common.fonts import font_for
from gui.common.contrast import SECONDARY_TEXT, WARNING_TEXT, improve_theme_contrast
from gui.common.device_mode import ModeSwitcher
from gui.common.log_format import LogFormatter
from gui.common.menus import MenuBar
from gui.common.state_files import StateFiles
from gui.common.tools_actions import XromLibraries
from gui.common.window_state import WindowSizeKeeper
from gui.common.preferences_dialog import PreferencesDialog
from gui.common.help_dialog import KeyboardShortcutsDialog
from gui.common.mnemonics_reference_dialog import MnemonicsReferenceDialog
from gui.common.overview_tab import OverviewTab
from gui.common.flags_tab import FlagsTab
from gui.common.data_registers_tab import DataRegistersTab
from gui.common.xm_files_tab import XMFilesTab
from gui.common.hex_view_tab import HexViewTab
from gui.common.program_tab import ProgramTab
from gui.common.key_assignments_tab import KeyAssignmentsTab
from gui.common.alarms_tab import AlarmsTab

try:
    from dm41version import APP_VERSION
except ImportError:
    APP_VERSION = "unknown"

PLATFORM_SYSTEM = platform.system()


class TabSpec(NamedTuple):
    """One of the main window's tabs. `attr` is the MainWindow
    attribute that holds it. `editable` tabs get the app's on_change
    callback. `export_method`/`import_method` name the tab's own header-
    button handlers that Cmd/Ctrl+E / Cmd/Ctrl+I forward to while it is
    the active tab (see dispatch_tab_action()); None means that shortcut
    is a silent no-op there."""

    name: str
    attr: str
    cls: type
    editable: bool = True
    export_method: Optional[str] = None
    import_method: Optional[str] = None


# The main window's tabs, in display order.
TABS = (
    TabSpec("Overview", "overview_tab", OverviewTab),
    TabSpec("Flags", "flags_tab", FlagsTab),
    TabSpec(
        "Programs",
        "program_tab",
        ProgramTab,
        export_method="_export_selected",
        import_method="_import_program",
    ),
    TabSpec(
        "Key Assignments",
        "key_assignments_tab",
        KeyAssignmentsTab,
        export_method="_save_pdf",
    ),
    TabSpec("Alarms", "alarms_tab", AlarmsTab),
    TabSpec(
        "Data Registers",
        "data_registers_tab",
        DataRegistersTab,
        export_method="_export_registers",
        import_method="_import_registers",
    ),
    TabSpec(
        "XM Files",
        "xm_files_tab",
        XMFilesTab,
        export_method="_export_selected",
        import_method="_import_file",
    ),
    TabSpec("Hex View", "hex_view_tab", HexViewTab, editable=False),
)

logger = logging.getLogger(__name__)

# Cap the log file at 2MB with 3 rotated backups (dm41_explorer.log,
# .log.1, .log.2, .log.3 -- ~8MB worst case) so a long-running session
# (or a chatty DEBUG level left on by mistake) can't grow the file
# unbounded the way the previous plain FileHandler did.
LOG_FILE_MAX_BYTES = 2 * 1024 * 1024
LOG_FILE_BACKUP_COUNT = 3

# --- Logging model -----------------------------------------------------
# Every module gets its own logger via `logging.getLogger(__name__)` at
# import time (never the root logger directly) -- log records then carry
# the originating module's dotted path (e.g. "gui.common.hex_view_tab") for
# free, which is what makes a shared log file navigable once more than a
# couple of modules are writing to it. See CONTRIBUTING.md's "Logging"
# section for the full writeup; the short version, by level:
#   DEBUG    Internal detail only useful while actively debugging (raw
#            serial bytes, state-machine transitions, expected/no-op
#            exceptions swallowed during defensive rendering).
#   INFO     Normal lifecycle events a user could plausibly want to see
#            in their own log: connect/disconnect, a state loaded/saved,
#            an XM file added/edited/removed, a register edited,
#            preferences saved.
#   WARNING  Something unexpected happened but the app recovered on its
#            own and kept going (e.g. an invalid log directory fell back
#            to the home directory; a malformed preference value was
#            ignored).
#   ERROR    An operation the user asked for failed and was surfaced to
#            them via a dialog. Every `messagebox.showerror(...)` call
#            in this codebase should be paired with a `logger.error(...)`
#            or `logger.exception(...)` (inside an `except` block, to
#            capture the traceback) right next to it -- the dialog tells
#            the user something broke, the log records enough to
#            diagnose *why* after the fact.
#   CRITICAL Reserved for failures serious enough to abort a whole run
#            loop (see serial_manager.py's read-thread crash handling).
# The data/model layer (memory/*.py) deliberately has no loggers of its
# own -- it raises (ValueError/DM41MemoryError) rather than swallowing,
# so logging happens exactly once, at whichever GUI boundary catches the
# exception and decides how to present it to the user.


def _setup_logging(config_store, log_basename="dm41_explorer"):
    # `log_basename` names the log file (<log_basename>.log) so each app in
    # this repository writes its own, instead of all sharing one.
    level = getattr(logging, config_store.logging_level.upper(), logging.INFO)

    log_dir = config_store.log_directory
    try:
        log_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        # Falls back rather than raising -- a bad configured log
        # directory shouldn't prevent the app from starting at all, just
        # log to the default location instead. Logged as a warning (not
        # an error) once the fallback handler below is attached; nothing
        # is lost, just redirected.
        logger.warning(
            "Could not use log directory %s (%s); falling back to %s",
            log_dir,
            e,
            Path.home(),
        )
        log_dir = Path.home()
    log_file = log_dir / f"{log_basename}.log"

    file_handler = logging.handlers.RotatingFileHandler(
        log_file,
        mode="a",
        encoding="utf-8",
        maxBytes=LOG_FILE_MAX_BYTES,
        backupCount=LOG_FILE_BACKUP_COUNT,
    )
    # Escapes control characters, so a library's NUL can't make the log a
    # binary file (#114).
    file_handler.setFormatter(LogFormatter())
    file_handler.setLevel(level)

    root_logger = logging.getLogger()
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)
    root_logger.setLevel(level)
    root_logger.addHandler(file_handler)
    logger.info(
        "Logging configured: level=%s, file=%s", config_store.logging_level, log_file
    )


def _apply_color_theme(name):
    """Loads the CustomTkinter color theme `name` (a built-in theme's name,
    or the path of a theme JSON file). A theme that can't be loaded -- a
    hand-edited preference naming a file that is gone, say -- is logged and
    replaced by the default theme instead of stopping the app from
    starting. Must run before any widget is built."""
    try:
        ctk.set_default_color_theme(name)
    except (OSError, ValueError) as e:
        default = ProjectConfig.DEFAULT_PREFS["color_theme"]
        logger.warning("Could not load color theme %r, using %r: %s", name, default, e)
        ctk.set_default_color_theme(default)


class MainWindow(ctk.CTk):
    """The main application window, shared by every app in the repository.

    A subclass sets APP_NAME (the window title and About box), LOG_BASENAME
    (the log file's name) and ABOUT_TEXT, and overrides the hooks below for
    what its calculator adds. CONFIG_CLASS is its preferences: the file
    they live in, and the modes the app offers (#93)."""

    APP_NAME: str
    LOG_BASENAME: str
    ABOUT_TEXT: str
    CONFIG_CLASS = ProjectConfig

    def __init__(self):
        super().__init__()

        self._closing = False

        self.config_store = self.CONFIG_CLASS()
        try:
            self.config_store.load()
        except Exception as e:
            messagebox.showerror("Unable to load preferences", str(e))

        _setup_logging(self.config_store, self.LOG_BASENAME)

        ctk.set_appearance_mode(self.config_store.appearance_mode)
        _apply_color_theme(self.config_store.color_theme)
        fonts.apply(self.config_store, self)
        if self.config_store.high_contrast:
            improve_theme_contrast(ctk.ThemeManager.theme)

        self.title(self.APP_NAME)

        # The effective mode: which calculator the app is
        # working as. It starts from the saved preference, and an
        # auto-switch on load can move it for this session only without
        # writing the preference back (see ModeSwitcher.offer_switch_for_load).
        # Everything that needs a memory map asks self.profile, never the
        # config and never the connection.
        self.mode = self.config_store.mode
        self.mode_switcher = ModeSwitcher(self)
        # The XROM libraries arranged for that mode, before anything shows
        # an instruction name (GitHub issue #53).
        self.xrom_libraries = XromLibraries(self)
        xrom_errors = self.xrom_libraries.apply()

        self._create_device_parts()
        self.memory = Memory(profile=self.profile)
        self.memory_source = None
        self.state_files = StateFiles(self)

        self._build_layout()
        self.window_size = WindowSizeKeeper(self)
        self.window_size.apply()
        self.menus = MenuBar(self, is_mac=PLATFORM_SYSTEM == "Darwin")
        self.menus.bind_shortcuts()
        self.on_mode_changed(self.mode)
        if xrom_errors:
            self.set_status(
                f"{len(xrom_errors)} XROM library file(s) could not be loaded; "
                "see Tools > XROM Libraries."
            )

        if PLATFORM_SYSTEM == "Darwin":
            # macOS delivers "double-click a .dm41 file" as an "Open
            # Document" AppleEvent rather than a sys.argv entry -- both for
            # a cold launch (Finder launches the app, then sends this) and
            # for double-clicking a file while the app is already running.
            # Tk exposes it as a registered command rather than a normal
            # event binding; see main()/_handle_startup_file_arg below for
            # the non-macOS (sys.argv-based) half of double-click support.
            self.createcommand(
                "::tk::mac::OpenDocument", self.state_files.open_documents
            )
            # Cmd+Q and the application menu's own "Quit <app name>"
            # call this command, whose Tk default does not go through the
            # WM_DELETE_WINDOW handler: without this they would skip the
            # unsaved-changes prompt and the saving of the window size.
            self.createcommand("::tk::mac::Quit", self.on_close)

        self._start_device()
        self.render_tabs()

    # -- Hooks for the app built on this window ----------------------------
    #
    # Each defaults to "this app adds nothing". gui/dm41/app.py's DM41ExplorerApp
    # overrides them for the DM41L serial console.

    def _create_device_parts(self):
        """Creates the app's own helpers, before the memory buffer, the
        layout and the menus are built."""

    def _start_device(self):
        """Starts the app's own helpers, once the window is built and just
        before the first tab is rendered."""

    def _build_status_extras(self, status_bar):
        """Packs the app's own labels on the right of the status bar,
        before (so to the right of) the open file's name."""

    def add_device_menus(self, menubar, accelerator: str):
        """Adds the app's own menus to `menubar`, between File and View.
        `accelerator` is "Command" or "Control"."""

    def bind_device_shortcuts(self, accelerator: str):
        """Binds the keyboard shortcuts of the app's own menus."""

    def device_shortcut_sections(self) -> list:
        """The app's own sections of Help > Keyboard Shortcuts, shown after
        File: [(title, [(action, shortcut), ...]), ...]."""
        return []

    def preference_pages(self) -> list:
        """The app's own Preferences tabs, after the shared ones (see
        PreferencesDialog's `pages`)."""
        return []

    def has_open_connection(self) -> bool:
        """Whether the app holds a connection to a calculator that a mode
        switch would close."""
        return False

    def close_connection(self):
        """Closes that connection, before a mode switch."""

    def on_mode_changed(self, mode):
        """Called once the menus are built, and after every mode switch,
        so the app can enable what `mode` supports."""

    def _before_close(self):
        """Called as the window closes, once the user has agreed to."""

    def state_file_folder(self):
        """The folder Open State... and Save State As... start in, or None
        to leave it to the system's file dialog."""
        return None

    def saved_state_note(self, path) -> str:
        """A note added to "Memory state written to ..." after a save to
        `path`, or ""."""
        return ""

    def smoke_test(self):
        """Checks what a build could have left out, for --smoke-test
        (#103); raises if something is missing. The window itself is
        already built by then."""

    # -- Mode ---------------------------------------------------------------

    @property
    def profile(self):
        """The DeviceProfile the app is working in right now.

        The single source of truth for every memory map question: what a
        state is opened with, what the Overview counts, which keyboard the
        Key Assignments tab draws. Derived from the mode, so there is no
        second copy to keep in step."""
        return self.mode.profile

    @property
    def mode_is_temporary(self) -> bool:
        """Whether the effective mode differs from the saved preference,
        i.e. an auto-switch moved it for this session only."""
        return self.mode is not self.config_store.mode

    def _mode_status_text(self) -> str:
        text = f"{self.mode.value} mode"
        if self.mode_is_temporary:
            # The status bar is the one place a temporary override is
            # shown; the Preferences dialog shows the saved setting.
            text += " (this session)"
        return text

    def idle_status(self) -> str:
        """The status text for "nothing going on". Empty here; an app with
        a connection overrides it (see DM41ExplorerApp.idle_status())."""
        return ""

    def refresh_mode_indicator(self):
        self._mode_label.configure(text=self._mode_status_text())

    # -- Window size ------------------------------------------------------

    def destroy(self):
        """Cancels the pending size timers first, so none fires into a
        window that no longer exists."""
        keeper = getattr(self, "window_size", None)
        if keeper is not None:
            keeper.cancel_timers()
        super().destroy()

    # -- Layout ---------------------------------------------------------

    def _build_layout(self):
        # Status bar first, pinned to the bottom, so the tab view above it
        # gets whatever space is left -- packing order (not just `side`)
        # is what keeps it pinned regardless of window resizing.
        status_bar = ctk.CTkFrame(self)
        status_bar.pack(side="bottom", fill="x", padx=8, pady=(0, 8))

        # The effective mode comes first: it is the
        # standing fact about the session, while the label beside it is a
        # running commentary that set_status() rewrites constantly. This
        # order also keeps the bar tidy in DM41X mode, where the status
        # text is empty -- the mode reads flush left instead of sitting
        # behind an empty label's padding.
        #
        # Its own label, not text appended to the status, so neither can
        # overwrite the other; it also carries whether the mode is only
        # for this session, which is the one place an auto-switch
        # override is visible.
        self._mode_label = ctk.CTkLabel(
            status_bar,
            text=self._mode_status_text(),
            font=font_for("ui"),
            text_color=SECONDARY_TEXT,
        )
        self._mode_label.pack(side="left", padx=8, pady=6)
        self._status_label = ctk.CTkLabel(
            status_bar, text=self.idle_status(), font=font_for("ui")
        )
        self._status_label.pack(side="left", padx=8, pady=6)
        self._modified_label = ctk.CTkLabel(
            status_bar, text="", font=font_for("ui"), text_color=WARNING_TEXT
        )
        self._modified_label.pack(side="left", padx=8, pady=6)
        self._build_status_extras(status_bar)
        self._source_label = ctk.CTkLabel(
            status_bar,
            text="(new, unsaved buffer)",
            font=font_for("ui"),
            text_color=SECONDARY_TEXT,
        )
        self._source_label.pack(side="right", padx=16, pady=6)

        self.tabview = ctk.CTkTabview(self, command=self._on_tab_changed)
        self.tabview.pack(side="top", fill="both", expand=True, padx=8, pady=8)
        # The tabs by name -- also which ones are showing stale content,
        # see _render_active_tab().
        self._tabs = {}
        for spec in TABS:
            self.tabview.add(spec.name)
            kwargs = {"on_change": self.on_memory_changed} if spec.editable else {}
            tab = spec.cls(self.tabview.tab(spec.name), **kwargs)
            tab.pack(fill="both", expand=True)
            setattr(self, spec.attr, tab)
            self._tabs[spec.name] = tab
        self._tabs_dirty = {name: True for name in self._tabs}
        self.program_tab.raw_checksum_enabled = lambda: self.config_store.raw_checksum
        self.key_assignments_tab.source_path = lambda: self.memory_source

    def show_about(self):
        messagebox.showinfo(
            f"About {self.APP_NAME}",
            f"{self.ABOUT_TEXT}\n\n"
            f"Version:\n{APP_VERSION}\n\n"
            "Written by Michael Heinz.\n\n"
            "Free software under the GNU General Public License,\n"
            "version 3, with no warranty. See the LICENSE file.\n",
        )

    def dispatch_tab_action(self, which: str):
        """Forwards Cmd/Ctrl+E or Cmd/Ctrl+I to the active tab's own
        export or import handler (`which` is the TabSpec field naming it),
        if it has one -- see TABS. Every target method already guards
        against "no memory loaded" / "no selection" itself (the same
        guards that protect double-click, which also bypasses button
        state), so this is safe to call unconditionally."""
        name = self.tabview.get()
        spec = next(spec for spec in TABS if spec.name == name)
        method_name = getattr(spec, which)
        if method_name is not None:
            getattr(self._tabs[name], method_name)()

    def persist_config(self, context: str):
        """Saves self.config_store to disk, surfacing a failure as
        DM41ExplorerApp's connection does for the serial port --
        these config writes are rare enough (once per state
        opened/saved) that a real failure (e.g. a read-only home
        directory) is worth telling the user about rather than
        silently dropping."""
        try:
            self.config_store.save()
        except Exception as e:
            logger.error(
                "Could not save %s to %s: %s", context, self.config_store.PREFS_FILE, e
            )
            messagebox.showerror(
                "Could Not Save Preferences", f"Could not save {context}: {e}"
            )

    def set_status(self, text: str):
        self._status_label.configure(text=text)

    def on_memory_changed(self):
        self.memory.mark_modified()
        self._modified_label.configure(text="* Modified")
        # The tab that made this edit already re-rendered itself (each
        # tab's own edit handler calls its render() directly, for
        # immediate feedback) -- just mark every *other* tab stale so it
        # picks up the change next time it's actually shown, instead of
        # re-rendering tabs nobody's looking at right now.
        active = self.tabview.get()
        for name in self._tabs_dirty:
            if name != active:
                self._tabs_dirty[name] = True

    def _on_tab_changed(self):
        self._render_active_tab()

    def _render_active_tab(self):
        """Renders only the tab currently on screen, if it's stale.

        Tabs render lazily rather than all at once: building a tab's
        widgets from scratch for a big register table is genuinely slow,
        so there's no reason to pay that cost
        for tabs the user hasn't looked at yet, or to pay it twice for a
        tab that's already showing current content.
        """
        name = self.tabview.get()
        if not self._tabs_dirty.get(name, True):
            return
        self._tabs[name].render(self.memory)
        self._tabs_dirty[name] = False

    def render_tabs(self):
        """Invalidates every tab (e.g. after loading a whole new state) and
        immediately re-renders whichever one is currently visible; the
        rest pick up the new memory next time they're selected."""
        for name in self._tabs_dirty:
            self._tabs_dirty[name] = True
        self._render_active_tab()

    def confirm_discard(self, action: str) -> bool:
        """True if there are no unsaved changes, or the user agrees to
        discard them in order to `action` (e.g. "quit")."""
        return not self.memory.modified or messagebox.askyesno(
            "Unsaved Changes", f"Discard unsaved changes and {action}?"
        )

    def replace_memory(self, memory, source=None):
        """Makes `memory` the open buffer -- read from the file `source`,
        or None for a new buffer or one read from the calculator -- and
        refreshes everything that shows it."""
        self.memory = memory
        self.memory_source = None if source is None else Path(source)
        self._modified_label.configure(text="")
        self._update_source_label()
        self.render_tabs()

    def _update_source_label(self):
        text = (
            str(self.memory_source) if self.memory_source else "(new, unsaved buffer)"
        )
        self._source_label.configure(text=text)

    def show_saved_as(self, path):
        """Makes `path` the open buffer's file once the buffer has been
        written there, and shows it as saved."""
        self.memory_source = Path(path)
        self._modified_label.configure(text="")
        self._update_source_label()

    def show_preferences(self):
        """Opens Preferences, or raises the one already open -- the menu
        item and the Cmd/Ctrl+, binding may both deliver the same key
        press on macOS. Returns the dialog."""
        dialog = getattr(self, "_preferences_dialog", None)
        if dialog is not None and dialog.winfo_exists():
            dialog.lift()
            dialog.focus_set()
            return dialog
        self._preferences_dialog = PreferencesDialog(
            self,
            self.config_store,
            on_saved=self._on_preferences_saved,
            mode=self.config_store.mode,
            pages=self.preference_pages(),
        )
        return self._preferences_dialog

    def show_keyboard_shortcuts(self):
        KeyboardShortcutsDialog(self, extra_sections=self.device_shortcut_sections())

    def show_mnemonics_reference(self):
        """Opens the non-modal mnemonics reference, or raises the one
        already open."""
        dialog = getattr(self, "_mnemonics_reference", None)
        if dialog is not None and dialog.winfo_exists():
            dialog.deiconify()
            dialog.lift()
            dialog.focus_set()
            return dialog
        self._mnemonics_reference = MnemonicsReferenceDialog(self)
        return self._mnemonics_reference

    def refresh_mnemonics_reference(self):
        """Brings the open mnemonics reference, if any, up to date with the
        instruction names, e.g. after the XROM libraries changed."""
        reference = getattr(self, "_mnemonics_reference", None)
        if reference is not None and reference.winfo_exists():
            reference.refresh_rows()

    def _on_preferences_saved(self, requested_mode=None):
        """Re-applies everything the dialog may have changed.

        `requested_mode` is the mode the user chose there, which goes
        through ModeSwitcher.apply_preference() and its confirmation. The
        dialog's other settings are already saved by the time this runs,
        so cancelling the switch keeps those and only the mode change is
        dropped."""
        self.mode_switcher.apply_preference(requested_mode)

        ctk.set_appearance_mode(self.config_store.appearance_mode)
        _setup_logging(self.config_store, self.LOG_BASENAME)
        # Hex View, Data Registers, XM Files, Programs and Alarms use native
        # ttk.Treeview widgets, which CTk's theme engine has no hook into:
        # set_appearance_mode() above doesn't recolor their rows, so each
        # is told to recompute and re-apply its colors. Overview, Flags
        # and Key Assignments are CTk widgets whose render() picks the
        # current colors every time, so re-rendering (below) is enough.
        self.hex_view_tab.refresh_theme()
        self.data_registers_tab.refresh_theme()
        self.xm_files_tab.refresh_theme()
        self.program_tab.refresh_theme()
        self.alarms_tab.refresh_theme()
        self.render_tabs()

    # -- Shutdown -----------------------------------------------------------

    def on_close(self):
        if self._closing:
            return  # e.g. Cmd+Q delivered by two routes at once
        if not self.confirm_discard("quit"):
            return
        self._closing = True
        self.window_size.save_now()
        self._before_close()
        self.destroy()


def _handle_startup_file_arg(app):
    """Opens a state file passed on the command line at launch, if any --
    the Windows/Linux half of "double-click a .dm41 file to open it": file
    associations on those platforms launch the app with the file's path as
    an argument. macOS instead delivers this via an "Open Document"
    AppleEvent (see `StateFiles.open_documents`), which
    doesn't go through sys.argv at all, but this also covers running the
    app directly from a shell with a file argument on any platform.

    Ignores anything that looks like a flag (starts with "-") rather than
    a path, since this app has no other command-line options of its own to
    parse -- a stray flag shouldn't be treated as a file to open.
    """
    if len(sys.argv) > 1 and not sys.argv[1].startswith("-"):
        app.state_files.open(sys.argv[1])


SMOKE_TEST_OPTION = "--smoke-test"


def _smoke_test(app, app_name: str) -> int:
    """Draws the window, runs app.smoke_test() and closes it again, with
    no questions: CI starts each built app this way (#103). Returns the
    exit status, 0 if all went well."""
    try:
        app.update()
        app.smoke_test()
    except Exception:
        logger.exception("%s smoke test failed", app_name)
        if sys.stderr is not None:  # None in a windowed Windows build
            import traceback

            traceback.print_exc()
        return 1
    finally:
        app.destroy()
    logger.info("%s smoke test passed", app_name)
    return 0


def run(window_class, app_name: str):
    """Builds `window_class` and runs it: the entry point of an app. With
    --smoke-test, exits once the window is drawn instead (#103)."""
    app = window_class()
    logger.info(
        "%s %s starting (Python %s, %s)",
        app_name,
        APP_VERSION,
        platform.python_version(),
        platform.platform(),
    )
    if SMOKE_TEST_OPTION in sys.argv[1:]:
        sys.exit(_smoke_test(app, app_name))
    app.protocol("WM_DELETE_WINDOW", app.on_close)
    _handle_startup_file_arg(app)
    app.mainloop()
