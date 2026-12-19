# DM41_Explorer

A Windows, MacOS, and Linux desktop GUI for reading, writing, and editing the
memory of a [DM41L/X](https://www.swissmicros.com/) (HP‑41CX emulator) over its
serial console or USB disk interface. It also opens and saves the memory dumps
of a PX-41CX (an HP-41CX clone).

> **Have a PX-41CX?** Its sister app, **PX41_Explorer**, edits its memory, gets
> and sends its state over USB, and edits and flashes its firmware. See
> [README_PX41.md](README_PX41.md).

## Features

- **Serial or Disk-based interface** — connect directly to a DM41L over USB
  serial, or work offline from a saved `.dm41` or `.d41` state file or a
  PX-41CX `.px41` memory dump.
- **Overview** — a quick summary of the calculator's state, including the stack
  and alpha registers, main memory, and extended memory. Also shows the current
  values of R00, .END., ΣREG, and a memory-usage summary at a glance.
- **Flags** — all 56 status flags, named and editable.
- **Programs** — list, import, export, and remove programs from the
  calculator's memory.
- **Key Assignments** — view, add, edit, and remove user key assignments,
  including any XROM function, by name or by its module and function numbers,
  and save a printable PDF diagram of the keyboard.
- **Alarms** — list, add, edit, and remove the calculator's alarms (message,
  control, and conditional), with past-due alarms marked.
- **Data Registers** — browse and edit the user memory registers as numbers,
  text, or raw hex.
- **XM Files** — list, add, edit, and remove files stored in extended memory
  (Data, ASCII, and Program types).
- **Hex View** — a full, color-coded map of the entire memory space (status
  registers, extended memory, program memory, data memory, and unused space).
- **XROM libraries** — names for the functions of the DM41X's application pacs
  (Math, Stat, Advantage, PPC and the rest) and of any other ROM you add as a
  `.mod` file or an hp41uc XROM list (Tools > XROM Libraries).
- **Pack Memory** (Tools menu) — reclaims unused registers the way the
  calculator's PACK does.
- **FOCAL Mnemonics Reference** (Help menu) — every instruction name that
  importing a TXT program and the key assignment dialog accept, with the
  trigraph tables.

## Requirements

- Python 3.10 or later (tested with 3.12 and 3.14).
- A DM41L connected over USB, if you want to talk to real hardware —
  otherwise you only need a `.dm41`, `.d41` or `.px41` file to explore.

## Using DM41_Explorer

DM41_Explorer works in one of two ways: connected over USB serial (for the
DM41L), or disk-based (for the DM41X, or for editing saved state files,
PX-41CX memory dumps included).

### Connecting to a DM41L

A serial connection is necessary only for data transfer to or from the DM41L.
To configure the device for connectivity, power the calculator off and then
press and release the “ON” and “C” keys simultaneously to enable the serial
console.

Once the calculator is set to SERIAL CONSOLE mode and a USB connection is
established with your computer, make sure DM41_Explorer is in **DM41L mode**
(Preferences → General → Calculator model; the status bar shows the current
one), then choose “Connect / Reconnect…” from the “Connect” menu (Ctrl+K or
Cmd+K on macOS).

DM41_Explorer finds the DM41L by the USB ID of its USB-serial chip, a Silicon
Labs CP2102 (`10C4:EA60`), and connects to it straight away. If no port has
that ID, or more than one does, it shows a dialog like this one, with any port
that could be the DM41L listed first and marked “(DM41L)”:

![Connection](resources/screenshots/connection.png)

Choose the port and press the Connect button. If a port has the DM41L's USB
ID but doesn't answer like a DM41L, the dialog comes back to say so: other
devices use the same chip.

Once connected, if no state has been opened or changed, DM41_Explorer reads
the calculator's memory and shows it in the Overview tab. To read it again
later, choose “Get State from DM41L” from the Connect menu.

#### If the DM41L isn't found

- **Check the cable.** Some USB cables only charge. With a charge-only cable,
  or one that isn't seated properly, the computer doesn't see the calculator
  at all.
- **Turn the serial console on:** with the calculator off, press ON and C
  together.
- **Windows** needs Silicon Labs' CP210x USB to UART Bridge VCP driver.
  Without it, Device Manager shows “CP2102 USB to UART Bridge Controller”
  with a warning (code 28) and no COM port appears. Once the driver is
  installed, the calculator appears as “Silicon Labs CP210x USB to UART
  Bridge (COM4)” or similar.
- **macOS** and **Linux** need no driver. On macOS the port is
  `/dev/cu.usbserial-0001`; on Linux it is `/dev/ttyUSB0` or similar.
- **Linux:** to open the port, your user must be in the group that owns it,
  `dialout` on Debian and Ubuntu (`sudo usermod -aG dialout $USER`, then log
  out and back in).

### Working in Disk-Based Mode

The DM41X uses a disk-based USB interface and supports the storage of multiple
state files.

#### DM41X

To generate a state file on the DM41X, press SETUP, select “File,” and choose
“Save DM41 state file.” This procedure must be completed before DM41_Explorer
can load the calculator’s state.

Once a state file is stored on the device, connect the DM41X to your computer,
press CST, and select “USB Disk” from the calculator menu; the unit will appear
as a removable drive.  

To load a state file into DM41_Explorer, select “Open State…” from the “File”
menu; “Open Recent” lists the last ten state files you opened or saved. While
the DM41X's disk is mounted, “Open State…” and “Save State As…” start in its
`STATE` folder. DM41_Explorer recognises the disk by its name, `DM41X`, or by
the calculator's quick reference, `HELP/41x.html`, on it. To transfer a state
file back to the calculator, use the “Save State” command. Eject the disk from
the computer when you are finished, before you leave USB disk mode on the
calculator.

The DM41X can store multiple state files. To load a particular state file onto
the calculator, eject the device from the computer, press SETUP, select “File,”
and choose “Load DM41 State File.”  

Additionally, the “File” menu may be used to load and save state files from
other directories on your computer.

#### PX-41CX Memory Dumps

DM41_Explorer opens and saves PX-41CX memory dumps (`.px41`) in DM41L or DM41X
mode; see [Calculator model](#calculator-model). To get a dump from the
calculator or send one back, or to work with its firmware, use
[PX41_Explorer](README_PX41.md).

<!-- include README_common.md -->
The main window's tabs, menus, keyboard shortcuts and preferences are the same
in DM41_Explorer and PX41_Explorer, and are described in
[README_common.md](README_common.md).
<!-- end include -->

## DM41_Explorer's menus and preferences

### Connect menu shortcuts

| Action | Windows / Linux | macOS |
| --- | --- | --- |
| Connect / Reconnect... | Ctrl+K | Cmd+K |
| Disconnect | Ctrl+D | Cmd+D |
| Set Calculator Time | Ctrl+T | Cmd+T |
| Get State from DM41L | Ctrl+G | Cmd+G |
| Send State to DM41L | Ctrl+U | Cmd+U |

These work in **DM41L mode** only. A DM41X has no serial console, so in DM41X
mode the Connect menu items are greyed out and the shortcuts say so rather than
doing anything — see [Calculator model](#calculator-model). The shortcuts
every app shares are in [Keyboard
Shortcuts](README_common.md#keyboard-shortcuts).

### Preferences → Connection

![Preferences, Connection tab](resources/screenshots/prefs_connection.png)

These settings matter only for a DM41L connected over USB serial.

- **Default serial port:** **Automatic**, the default, finds the DM41L by its
  USB ID each time you connect. A port chosen here is the one Connect offers
  first, and DM41_Explorer then remembers the last port that connected
  successfully. **Rescan Ports** refreshes the list after you plug the
  calculator in.
- **Baud rate:** leave this at 38400, the only speed the DM41L supports.
- **Calculator console timeout (minutes):** DM41_Explorer sets the
  calculator's serial console timeout to this (its `ct` command) each time it
  connects.

## Calculator model

DM41_Explorer works as one model at a time, chosen in Preferences → General
→ Calculator model and shown in the status bar. New installations start in
**DM41X mode**, the more common device.

| | DM41L mode | DM41X mode |
| --- | --- | --- |
| Serial connection | Yes | No — a DM41X has no serial console |
| Extended memory | 362 registers | 600 registers |
| Functions | the HP-41CX set | that, plus the DM41X’s own |
| Plug-in modules | none — it can’t load modules | any, named by the [XROM libraries](README_common.md#xrom-libraries) you turn on |
| Key Assignments tab | the DM41L keyboard | the classic HP-41 keyboard |
| New files default to | `.dm41` | `.d41` |

The PX-41CX has its own app, [PX41_Explorer](README_PX41.md).

A few things follow from this:

- **Changing the model starts a new, empty memory state.** To move programs or
  data from one model to the other, export them before switching and import
  them afterwards.
- **Opening a state that is too large for a DM41L**, while in DM41L mode,
  offers to switch to DM41X mode so it can be opened. Accepting
  applies for that session only and does not change the saved setting; the
  status bar then reads “DM41X mode (this session)”. Declining leaves
  everything as it was.
- **Opening a PX-41CX dump** opens it in the current mode, as long as it fits;
  in DM41L mode, a dump too large for a DM41L offers DM41X mode, as above.

A `.dm41` or `.d41` file says nothing about which DM41 wrote it — the two are
the same format — so the mode, not the file, decides how one is read. When
you save, the file's extension decides its layout: `.px41`
writes a PX-41CX dump, and `.dm41` or `.d41` a DM41 state file. Save State
As… suggests the extension of the file you opened, or, for a new state, the
current mode's.

## Running from source

```sh
git clone https://github.com/mwheinz/DM41_Explorer.git
cd DM41_Explorer
python3 -m venv venv
source venv/bin/activate   # on Windows: venv\Scripts\activate
pip install -r requirements.txt
cd src
python3 -m gui.app
```

On Linux, `tkinter` isn't always bundled with Python — if the app fails to
import `tkinter`, install it separately first (e.g. `sudo apt install
python3-tk` on Debian/Ubuntu)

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
