# Contributing to DM41_Explorer

Thanks for taking a look at this project. It's an independently-developed
hobby tool, so there's no formal process — just a few notes to make
issues and pull requests easy to act on.

## Getting set up

```sh
git clone https://github.com/mwheinz/DM41_Explorer.git
cd DM41_Explorer
python3 -m venv dm41-venv
source dm41-venv/bin/activate   # on Windows: venv\Scripts\activate
pip install -r requirements-dev.txt
cd src
python3 -m gui.app
```

`requirements-dev.txt` pulls in the runtime dependencies plus everything
needed to test, format, and build a standalone binary. On Linux, also
install `python3-tk` if `tkinter` fails to import (e.g. `sudo apt
install python3-tk` on Debian/Ubuntu).

See the [README](README.md) for more on running from source, building a
standalone app, and what each tab of the GUI does.

## Running the tests

```sh
pytest
```

The suite runs headless on Linux CI via `xvfb-run`; if you're testing
locally on Linux without a display, you'll need `xvfb` installed and
should run tests the same way (`xvfb-run -a pytest`). Every push and
pull request against `main` also runs the full suite on Linux, macOS,
and Windows via GitHub Actions (`.github/workflows/test.yml`) — a green
check there is expected before a PR gets merged.

### Tests against a real DM41L

`src/tests/test_dm41l_hardware.py` talks to a real DM41L through the
app's own serial code. Its tests are skipped unless you name the port,
so a plain `pytest` and CI never touch a calculator. With the DM41L on
and its console awake:

```sh
pytest -m dm41l --dm41l-port=/dev/cu.usbserial-0001
```

Write the option with `=`: given as `--dm41l-port /dev/...`, pytest takes
the port for a test path, looks for its configuration under `/dev`, and
then rejects the option as unknown.

That runs only the read-only tests: battery, clock, and reading the
memory state. Add `--dm41l-allow-writes` to also run the ones that change
the calculator. They set its clock to the computer's time and its console
timeout to your preference, as connecting in the app does, and send its
own memory state back to it, keeping a backup of the state in pytest's
temporary folder.

## Code style

The project uses [`ruff`](https://docs.astral.sh/ruff/) for formatting
and linting (already in `requirements-dev.txt`; its settings are in
`pyproject.toml`). From the repository root:

```sh
ruff format .
ruff check .
```

CI runs both (as `ruff format --check .` and `ruff check .`) and fails a
pull request that needs either.

The one-time reformat that introduced `ruff format` is listed in
`.git-blame-ignore-revs`, so `git blame` skips it. GitHub does this
automatically; locally, run once:

```sh
git config blame.ignoreRevsFile .git-blame-ignore-revs
```

## Logging

Every module should get its own logger, right after its imports:

```python
import logging

logger = logging.getLogger(__name__)
```

Always `__name__`, never the root logger directly — that's what makes a
log line traceable back to the module that wrote it
(`gui.common.hex_view_tab`, `memory.registers`, etc.) once more than a
couple of modules are writing to the same file.
`gui/common/main_window.py`'s `_setup_logging()` attaches the one handler
everything shares (a rotating file at the location and level set in
Preferences); modules never configure their own handlers.

Pick a level by what the record means, not by habit:

- **DEBUG** — internal detail only useful while actively debugging (raw
  serial bytes, state-machine transitions, an exception that was caught
  and handled as an expected, no-op case — e.g. "no state loaded yet").
- **INFO** — a normal lifecycle event a user could plausibly want to see
  in their own log: connect/disconnect, a state loaded or saved, an XM
  file added/edited/removed, a register or flag edited, preferences
  saved.
- **WARNING** — something unexpected happened but the app recovered on
  its own and kept going (a bad log directory fell back to the home
  directory, a user typed an invalid value that got rejected).
- **ERROR** — an operation the user asked for failed and was surfaced to
  them via a dialog. **Every `messagebox.showerror(...)` call should
  have a `logger.error(...)` or `logger.exception(...)` right next to
  it** (use `logger.exception(...)` inside an `except` block so the
  traceback gets captured) — the dialog tells the user something broke,
  the log records enough detail to diagnose *why* after the fact. This
  is the rule most worth remembering: a new error dialog with no log
  call next to it is the single most common way this codebase drifts
  back into inconsistent logging.
- **CRITICAL** — reserved for failures serious enough to abort a whole
  run loop (see `serial_manager.py`'s read-thread crash handling).

The data/model layer (`src/memory/`) deliberately has no loggers of its
own — it raises (`ValueError`/`DM41MemoryError`) rather than swallowing,
so logging happens exactly once, at whichever GUI code catches the
exception and decides how to present it to the user. Keep that
separation: don't add a `logger.error()` call in `memory/*.py` right
before a `raise` — let the catching code log it instead.

## Making changes

- Keep pull requests focused — one bug fix or one feature per PR is
  much easier to review than a grab-bag of changes.
- Add or update tests for anything behavioral you change, especially in
  `src/memory/` (the data model) or `src/engine/` (the serial protocol
  state machine) — both are exercised heavily by the existing suite in
  `src/tests/`.
- If a change touches how memory, extended memory, or program memory is
  decoded, check it against [`docs/memory.md`](docs/memory.md),
  [`docs/flags.md`](docs/flags.md), and [`docs/program.md`](docs/program.md)
  — those docs describe what's confirmed vs. still-under-research, and
  should stay in sync with the code.
- Describe *why* a change is needed in the PR description, not just
  what changed — especially for anything reverse-engineered from real
  DM41L memory states, since the reasoning is often as valuable as the
  fix itself.

## Reporting bugs / requesting features

Open a [GitHub issue](https://github.com/mwheinz/DM41_Explorer/issues)
with:

- What you did, what you expected, and what actually happened.
- Your OS and how you're running the app (from source vs. a built
  binary).
- A `.dm41` state file if the issue is about how memory is decoded or
  displayed — that's usually the fastest way to reproduce it.

See the README's [Known limitations](README.md#known-limitations)
section before filing — a few gaps (key assignments/alarms decoding,
program editing) are already tracked there rather than as open issues.

## Screenshots

The pictures in the README (`resources/screenshots/`) are made by
`tools/make_screenshots.py`, which starts the app with a throwaway preferences
file and no serial port, loads sample states from `src/tests/data`, and
photographs each tab. Run it from the repository root with the project's
environment active, and leave the window uncovered while it runs:

```sh
python3 tools/make_screenshots.py              # all of them
python3 tools/make_screenshots.py --only overview xm_files
```

On a Mac the window comes out with its native title bar, at Retina size. Check
the pictures before committing them, since they show whatever the app looks
like at that moment.

## License

By contributing, you agree your changes are licensed under this
project's [GNU General Public License, version 3](LICENSE), same as the rest
of the codebase.
