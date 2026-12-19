# CLAUDE.md

DM41_Explorer is a CustomTkinter desktop GUI (macOS, Linux, Windows) for
reading, editing and writing the memory of SwissMicros DM41L/DM41X calculators
(HP-41CX emulators), either live over the DM41L's serial console or offline
from `.dm41`/`.d41` state files. GitHub: `mwheinz/DM41_Explorer`. GPL-3.0.

## Environment and commands

The project venv is `dm41-venv/`; plain `python`, `pytest` and `ruff` are not
on PATH. On Windows the venv's programs are in `dm41-venv/Scripts/` (e.g.
`dm41-venv/Scripts/python.exe`), not `dm41-venv/bin/`; `python3` there is
missing or the Microsoft Store alias, so scripts must call `python`. Run
everything from the repository root:

```sh
dm41-venv/bin/ruff format <changed .py files>   # CI gates on `ruff format --check .`
dm41-venv/bin/ruff check .
dm41-venv/bin/python -m pytest                   # ASK FIRST (see below); ~75 s
dm41-venv/bin/python -m pytest src/tests/test_regions.py -k name
dm41-venv/bin/python -m pytest -m dm41l --dm41l-port=PORT  # real DM41L; + --dm41l-allow-writes
dm41-venv/bin/python -m pytest -m px41_firmware --px41-firmware-dir=DIR  # + --px41-utility=SCRIPT
cd src && ../dm41-venv/bin/python -m gui.app      # run DM41_Explorer
cd src && ../dm41-venv/bin/python -m gui.px41.app # run PX41_Explorer
cd src && ../dm41-venv/bin/python -m tests.golden # regenerate golden.json
```

- pytest config is in `pyproject.toml` (`pythonpath = ["src"]`), so tests and
  modules import top-level packages: `from memory import Memory, DM41X`.
- ruff 0.17.0, line length 88, lint rules `E4 E7 E9 F`. Tests may use E402
  (GUI tests `pytest.importorskip` CustomTkinter before importing it).
- `src/build.sh [dm41] [px41]` builds the PyInstaller binaries (both apps
  by default, from `dm41explorer.spec` and `px41explorer.spec`); the release
  workflow starts each with `--smoke-test` (#103). On Windows, run it in
  Git Bash with `dm41-venv/Scripts` first on PATH; the apps land in
  `src/dist/<exe>/<exe>.exe`. Each app logs to `~/<app>.log`
  (`dm41_explorer.log`, `px41_explorer.log`) unless Preferences says
  otherwise.
  `tools/make_screenshots.py` regenerates README screenshots;
  `tools/make_xrom_library.py` builds XROM library JSON.

## Working rules

- **Ask before running pytest**, any part of it. Offer the command instead.
- **Format and lint every changed `.py` file before committing.**
- **Stage files by explicit path**, never `git add -A`/`git add .`. The user
  keeps untracked work files in the repo (e.g. new test captures); mention
  untracked files you didn't create rather than committing them.
- Commit or push only when asked. Don't open PRs, file issues or post issue
  comments without the user's OK for that specific action.
- Plans and design write-ups go in GitHub issue bodies/comments, not new
  files in `docs/`. `docs/` holds permanent reference specs (memory format,
  flags, programs, key assignments, ...); keep those in sync when decoding
  changes. Reference issue numbers (`#61`) in code comments.
- The user has a Windows 11 ARM64 machine (with a PX-41CX attached) as
  well as macOS/Linux, so manual and hardware checks on any of them are
  fine to ask for. Windows x64 is still verified only by CI.
- `issues.json` is a scratch issue dump, and `_to_delete/` is junk; both are
  gitignored. Ignore them.

## Commit style

Imperative, sentence-case subject with no trailing period, saying what the
change does for the user ("Read and write XM files whose name and header
straddle a region boundary"). The body explains *why*, and ties the change to
its issue ("Part of #61.", "Fifth step of #61."). Wrap at ~72 columns.

## Architecture (`src/`)

- `memory/` -- the data model, no Tk. `Memory` (memory.py) parses/serializes a
  state and hands out **region** objects (regions.py): `StatusRegisters`,
  `KeyAssignments`, `Alarms`, `ProgramMemory`, `DataMemory`,
  `ExtendedMemory` (xm_file.py). Regions read their boundaries **live** from
  the pointers in status register c, so a region held across an edit stays
  correct; `RegionSpan` is the immutable snapshot for display code.
  `DeviceProfile` (`DM41L`, `DM41X`) carries per-model facts (XM regions,
  built-in XROMs); a state file cannot say which model wrote it, so callers
  always pass `profile=`. `profile_fit.py` checks whether a state fits a model.
- Register byte order: state files and `Register._data` are MSB-first
  (`_data[0]` is HP-41 "byte 6"). Remember this when reading HP-41 docs.
- Instruction names: `functions.py` is raw data; go through `mnemonics.py`
  (canonical hp41uc names for text export, display names with Unicode glyphs
  for the GUI, input aliases for import). XROM names come from the JSON
  libraries in `memory/xroms/` via `xrom_library.py`. On a real DM41X, name
  lookup (ASN) prefers plugged-in module XROMs over same-named mainframe
  functions.
- `px41/` -- PX-41CX firmware images (#96), no Tk and no logging, like
  `memory/`: `intel_hex.py` reads and writes Intel HEX (Paxer Labs'
  releases and prog.py read-backs), `firmware.py` the ROM slot table,
  slot ROM images, `.ROM` files, Info lines, date language and image
  diffs; it raises `FirmwareError`. Info-line addresses differ by version
  (`INFO_LINES_BY_VERSION`); an unknown version is read-only there. The
  images are copyrighted, so CI tests build synthetic ones and
  `test_px41_firmware_images.py` checks real ones on request (`-m
  px41_firmware`), against px41cx-utility too. `updi.py` reads and
  writes the flash over serial UPDI through pymcuprog (#98), imported
  only when used; it never writes fuses and raises `UpdiError`.
  `mod_file.py` reads MOD1 modules (#100) and places their pages by
  their own page fields, on the first free pages from 8 (#98); the user
  may move them to 4 or 6-7 too (`USER_PAGES`). `clock.py`
  builds the state that sets the clock (#99). `splash.py` is the
  power-off image (#102): display blocks in three pieces of flash from
  0.904 on (settable), run-length before (read-only); pixels are
  250 x 122 bytes, 1 for dark.
- `engine/` -- serial console protocol (`SerialManager`, `CommandEngine`,
  command classes). `tools/fake_dm41_device.py` fakes a device on a pty.
  `px41_link.py` is the PX-41CX's COM DUMP/LOAD over USB serial (#94): no
  Tk, no logging, raises `PX41LinkError`; tests drive it with a fake port
  and clock. The `tools/px41_*.py` experiment tools share its code.
  `usb_ports.py` finds ports by USB ID for both apps (#106): the DM41L's
  CP2102 `10C4:EA60` (Silicon Labs' generic ID, so the battery command
  confirms it), the PX-41CX's CH340 `1A86:7522`. `dm41x_disk.py` finds a
  mounted DM41X disk (named `DM41X`, or holding `HELP/41x.html`), where
  DM41_Explorer's Open/Save As start.
- `gui/` -- CustomTkinter app, one module per tab/dialog, split so a
  second app (PX41_Explorer, #87) can share the window (#91).
  `gui/app.py` is only the entry point; it runs `gui/dm41/app.py`.
  - `gui/common/` -- the window every app shares: `main_window.py`
    (`MainWindow`: tabs, status bar, memory buffer, mode, Preferences,
    shutdown, plus hooks an app overrides), the tabs and dialogs, and the
    window's helpers (#77): `menus.py`, `device_mode.py` (mode
    switching), `state_files.py` (open/save), `tools_actions.py` (Pack,
    XROM libraries), `window_state.py`. It must not import `gui.dm41` or
    `engine` (`test_gui_package_boundaries.py`).
  - `gui/dm41/` -- DM41_Explorer: `DM41ExplorerApp(MainWindow)` in
    `app.py`, filling the hooks with the DM41L serial console:
    `connection.py`, `port_dialog.py`, `connect_menu.py`,
    `connection_preferences.py` (the Preferences Connection tab).
  - `gui/px41/` -- PX41_Explorer (#93): `PX41ExplorerApp(MainWindow)`,
    PX-41CX mode only, filling the hooks with Get/Send State (#94):
    `transfer.py`, `transfer_dialog.py` (runs a transfer off the Tk
    thread), `calculator_menu.py`, `connection_preferences.py`; and the
    Firmware window (#97) on `px41/`: `firmware_menu.py` (one window per
    image), `firmware_window.py` (slots, clashes, Info lines, language,
    power-off image, Save As only, never over the opened file; no
    .ROM import or export), `firmware_slot_dialog.py` (Edit Placement),
    `module_dialog.py` (Load Module, every field editable, #100);
    and flashing (#98): `flash.py` saves a read-back of the installed
    firmware to a backup folder, writes, and reads back, all in one
    `TransferDialog`. The folder and how many backups to keep are in
    Preferences > Backups (`backup_preferences.py`, #107); pruning is
    `px41/backups.py`, which never deletes a folder marked `KEEP`.
    Firmware > Read Installed Firmware... (#113) is `Flash.read()`: the
    flash's read step alone, then the window opens on the saved read. Every UPDI session clears the calculator's memory
    and resets its clock; the user is warned, not made to save it.
    `clock.py` sets the clock (#99) by LOADing a state holding CLK
    (`px41/clock.py`), which waits at a PROMPT for R/S at the minute
    the dialog counts down to: Calculator > Set Clock..., or a flash's
    last step.
    Must not import `gui.dm41`, or anything in `engine` but
    `engine.px41_link`. `gui/common` must not import `px41`.
    `tests/px41_images.py` builds the synthetic images its tests use.
  - Each app's preferences class (`config.py`) sets its file and the
    modes it offers: `ProjectConfig` is DM41_Explorer's (DM41L, DM41X;
    no PX-41CX mode, but it opens and saves `.px41`), `PX41Config`
    PX41_Explorer's (`~/.px41_explorer.json`). Tests patch
    `PREFS_FILE` on the class.
  - All fonts come from the roles in `gui/common/fonts.py`
    (`font_for(role)`); `test_no_hardcoded_fonts.py` fails on any literal
    family/size/`CTkFont(...)` elsewhere in `gui/`.
- `config.py` -- preferences file; writes go through
  `memory/atomic_write.py`.

## Errors and logging (see CONTRIBUTING.md)

- Each module: `logger = logging.getLogger(__name__)`; never configure
  handlers outside `gui/common/main_window.py` (`_setup_logging()`).
- `memory/` has **no loggers**: it raises `ValueError`/`DM41MemoryError` and
  the GUI code that catches it logs once.
- Every `messagebox.showerror(...)` gets a `logger.error`/`logger.exception`
  right next to it.

## Tests (`src/tests/`)

- Behavioral changes to `memory/` or `engine/` need tests.
- `tests/data/` holds real captures from DM41L/DM41X hardware. Names starting
  `dm41x` (and `.d41` files) load with the DM41X profile, the rest as DM41L
  (`fixture_loading.py`, `golden.py`). `tests/data/README.md` describes them.
- `golden.json` is ground truth checked against the calculator, not a record
  of current output. Regenerate only for an intentional decoding change, and
  review the diff line by line.
- GUI tests check behavior and widget structure, never pixel sizes or fonts;
  CI runs them on Linux (xvfb), macOS and Windows (x64 and ARM).
