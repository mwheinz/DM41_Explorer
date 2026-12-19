# DM41_Explorer

Desktop apps for Windows, macOS, and Linux that read, write, and edit the
memory of HP-41CX clones and emulators.

| App | For | Guide |
| --- | --- | --- |
| **DM41_Explorer** | SwissMicros DM41L (over its serial console) and DM41X (from its state files); it also opens PX-41CX memory dumps | [README_DM41.md](README_DM41.md) |
| **PX41_Explorer** (in development) | Paxer Labs' PX-41CX: memory, state transfers over USB, firmware editing and flashing | [README_PX41.md](README_PX41.md) |

The main window the two apps share (its tabs, menus, keyboard shortcuts and
preferences) is described in [README_common.md](README_common.md). Each app's
release build carries a single README that includes it.

![Overview](resources/screenshots/overview.png)

## Documentation

[`docs/xrom_libraries.md`](docs/xrom_libraries.md) is the user's guide to XROM
libraries, including the file format for writing your own. There are many other
markdown files in the
[`docs`](https://github.com/mwheinz/DM41_Explorer/tree/main/docs) directory.
These represent my research notes from developing this project. Hopefully they
will be useful to you if you are curious about the internals of the HP41 and
the DM41L/X emulator.

Most of my notes are derived from 40 year old memories and classic HP41 texts
like *Synthetic Programming* by Jonathan Wickes, supplemented by
reverse-engineering DM41L memory states. Other sources include *A Programmer's
Handbook* by Poul Kaarup, *HP-41 Advanced Programming Tips* by Alan McCornack &
Keith Jarett, and *Synthetic Programming Made Easy* by Keith Jarett. Other
information came from conducting experiments and studying the resulting memory
states.

## Building the standalone application

To build the standalone applications (DM41_Explorer and PX41_Explorer) for
MacOS, Windows, or Linux, use the following instructions:
```sh
git clone https://github.com/mwheinz/DM41_Explorer.git
cd DM41_Explorer
python3 -m venv venv
source venv/bin/activate   # on Windows: venv\Scripts\activate
pip install -r requirements-dev.txt
cd src
./build.sh          # both apps; ./build.sh dm41 or ./build.sh px41 for one
```
Each application gets its own folder in `src/dist/`: `DM41_Explorer/` and
`PX41_Explorer/` on macOS (the `.app` with its README beside it),
`dm41explorer/` and `px41explorer/` on Linux and Windows. Each README is
assembled from the app's own (`README_DM41.md` or `README_PX41.md`) and
`README_common.md` (see [`tools/assemble_readme.py`](tools/assemble_readme.py)).
Start a built app with `--smoke-test` to check it: it opens its window,
checks what a build could leave out, and quits with status 0 if all is
well. The release workflow does this for every build.

`build.sh` is a shell script — on Windows, run it from Git Bash (installed
alongside [Git for Windows](https://git-scm.com/download/win)) or WSL, or
invoke PyInstaller directly with `pyinstaller dm41explorer.spec` (or
`px41explorer.spec`) after
generating `dm41version.py` yourself (see the comment at the top of
`build.sh`).

On Linux and Windows, the executable needs the `_internal/` folder that's
built alongside it — don't separate them, or move the exe without also
moving `_internal/`. A `README.txt` explaining this ships in that same
output folder (and in every Linux and Windows release download) for anyone
unzipping it without this context. The Linux build also includes `MyIcon.png`, ready
to use as a `.desktop` file's `Icon=` entry if you set one up yourself.

The built binaries aren't code-signed (this is an independently-developed
hobby project without an Apple or Microsoft developer account), so they can't
be redistributed to other machines without extra work:

- **macOS** will refuse to open it as coming from an "unidentified developer" —
  right-click (or Control-click) the app and choose Open, then confirm once,
  instead of double-clicking it.
- **Windows** will show a SmartScreen warning — click "More info", then "Run
  anyway".

## Contributing

Bug reports, feature requests, and pull requests are welcome — see
[`CONTRIBUTING.md`](https://github.com/mwheinz/DM41_Explorer/blob/main/CONTRIBUTING.md)
for how to get set up, run the tests, and what makes a good bug report or PR.

## Running the tests

```sh
pip install -r requirements-dev.txt
pytest
```

## License

Copyright (C) 2026 Michael Heinz.

DM41_Explorer is free software: you can redistribute it and/or modify it
under the terms of the GNU General Public License, version 3, as published by
the Free Software Foundation. It is distributed in the hope that it will be
useful, but WITHOUT ANY WARRANTY; without even the implied warranty of
MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General
Public License for more details.

The full text is in [`LICENSE`](LICENSE), and is also at
<https://www.gnu.org/licenses/gpl-3.0.html>.
