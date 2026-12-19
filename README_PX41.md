# PX41_Explorer

A Windows, macOS, and Linux desktop GUI for the PX-41CX, Paxer Labs' HP-41CX
clone. It is DM41_Explorer's sister app: the same tabs for exploring and
editing calculator memory, plus the PX-41CX's own USB link and firmware.

> **Download:** builds for macOS, Windows and Linux are on the
> [Releases page](https://github.com/mwheinz/DM41_Explorer/releases), as
> `PX41_Explorer-<version>-<platform>.zip`, beside DM41_Explorer's. You can
> also [run it from source](#running-from-source).

![PX41_Explorer's main window, with a PX-41CX dump open](resources/screenshots/px41_main.png)

## What it does

- **Edits PX-41CX memory dumps** (`.px41`): flags, programs, key assignments,
  alarms, data registers, extended memory files and the hex view, as in
  DM41_Explorer. [The Tabs](README_common.md#the-tabs) describes each one.
- **Gets and sends the calculator's state** over USB, with the calculator's
  own COM → DUMP and COM → LOAD.
- **Sets the calculator's clock** from the computer's, to the second.
- **Edits firmware images:** which modules are installed and where, the Info
  lines, the date language and the power-off image.
- **Reads the calculator's firmware** to edit, and **flashes firmware** to it,
  keeping a backup of the firmware it replaces.

## Connecting a PX-41CX

Plug the calculator into the computer with a USB cable. Everything
PX41_Explorer does over USB is started from the **Calculator** or
**Firmware** menu, and each dialog tells you what to do on the calculator and
when.

### The RUN/FLASH switch

The switch on the calculator chooses what its USB port talks to:

- **RUN** for everything except flashing: Get State, Send State and Set Clock.
- **FLASH** only while flashing firmware. The flash dialog says when to move
  the switch each way.

Moving the switch on its own doesn't change the calculator's memory. Its USB
port drops out for a moment when you move it, and PX41_Explorer waits for it
to come back.

### Getting and sending the state

![Get State, waiting for the calculator's DUMP](resources/screenshots/px41_get_state.png)

- **Calculator → Get State from PX-41CX...**: with the switch on RUN, choose
  COM, then DUMP, on the calculator. The state opens in a new, unsaved buffer;
  save it with File → Save State As....
- **Calculator → Send State to PX-41CX...**: choose COM, then LOAD, on the
  calculator, then click Send. Tick *Check the load afterwards with a DUMP* to
  have the app compare what the calculator loaded with what it sent. Don't
  cancel LOAD on the calculator once it has started: that clears its memory
  (MEMORY LOST).
- **Calculator → Set Clock...** loads a small program with COM → LOAD that sets
  the date, and sets the time when you press R/S at the moment the dialog
  counts down to. **Loading it replaces all of the calculator's memory**, so
  use Get State first if you want it back, and Send State afterwards.

### The serial port

![Preferences, Connection tab](resources/screenshots/px41_prefs_connection.png)

Preferences → Connection → **PX-41CX serial port**. Leave it on
**Automatic**: PX41_Explorer then finds the calculator by its USB ID
(`1A86:7522`). Choose a port by hand only if that fails; **Rescan Ports**
refreshes the list after you plug the calculator in.

### The USB driver

The calculator's USB-serial chip is a WCH CH340 variant, USB ID `1A86:7522`.
If no port appears when it's plugged in, the computer is missing its driver.

**macOS.** macOS's built-in driver doesn't cover this chip, so install WCH's:

1. Download WCH's CH34x driver from
   <https://github.com/WCHSoftGroup/ch34xser_macos> (`CH34xVCPDriver.dmg` on
   Apple Silicon). Drag the app to Applications, open it and click
   **Install**.
2. Approve it in System Settings → General → Login Items & Extensions →
   Driver Extensions.
3. Unplug the calculator and plug it in again.

The port then appears as `/dev/cu.wchusbserial…`. A running virtual machine
(UTM, for example) can take the calculator for itself when it's plugged in,
and then no port appears on the Mac: shut the VM down, or turn off its USB
auto-connect, first.

**Linux.** The kernel's `ch341` driver supports this chip, and the port
appears as `/dev/ttyUSB0` or similar. If PX41_Explorer can't open it, add
yourself to the `dialout` group (or your distribution's equivalent) and log
in again:

```sh
sudo usermod -aG dialout $USER
```

**Windows.** Windows may not have a driver for this chip, even from Windows
Update: the calculator then shows in Device Manager as "USB Serial" with a
warning (code 28), and no COM port appears. Install WCH's driver:

1. Download `CH341SER.EXE` from
   <https://www.wch-ic.com/downloads/CH341SER_EXE.html>. The one installer
   covers x64 and ARM64 Windows.
2. Run it and click **INSTALL**.

The calculator then appears under Ports (COM & LPT) as "USB-SERIAL CH340K
(COM3)" or similar. The COM number varies; Automatic finds the calculator
whatever it is.

## Firmware

Choose **Firmware → Open Firmware Image...** to open an image (`.hex`) in a
Firmware window. Each image gets its own window. The window never saves over
the file it opened: use **Save As...**, or **Flash to PX-41CX...** to write it
to the calculator.

![The Firmware window](resources/screenshots/px41_firmware.png)

**Start from your own calculator's firmware.** The images built from Paxer
Labs' public release files can be a different build from the one on your
calculator. The safest image to customise is exactly what your calculator
runs: choose **Firmware → Read Installed Firmware...**. It reads the firmware
the same way a flash's first step does (with the switch on FLASH, then back on
RUN), keeps it in the [backup folder](#backups-and-recovery), and opens it in
a Firmware window when you close the dialog. Edit it, then use **Flash to
PX-41CX...**.

Like a flash, a read **erases the calculator's memory and resets its clock**:
use **Get State** first to keep the memory, and leave *Then set the
calculator's clock* ticked to set the clock afterwards. Every backup a flash
saves (`installed.hex`) is such a read too, and can be opened with **Open
Firmware Image...**.

### Info lines and date language

The **Info Lines** box holds the firmware's four Info lines, up to 31
characters each. An empty line is saved blank. Info lines can be changed only
in firmware versions PX41_Explorer knows; in others the box is read-only.

**Date language** sets the language of the calculator's dates. Firmware
before 0.903 can't change it.

### Power-off image

The calculator can show a picture when it's turned off, if that's on in its
configuration menu. The **Power-Off Image** box shows the image's picture.

- **Choose Image...** makes a picture file (PNG, BMP, GIF, JPEG or TIFF) the
  new image. The screen is 250 × 122 pixels and black and white: a picture of
  that size is used as it is, and any other is scaled to fit, keeping its
  shape, on a white background. Colour and grey are dithered to black and
  white.
- **Export Image...** saves the image as a black-and-white PNG or BMP.

Firmware 0.904 and later can have the image changed. Earlier versions store it
in another format, so their image can be exported but not changed.

**Don't use px41cx-utility's `-b` option on firmware 0.904 or later.** It
writes the image in the format of 0.901–0.903, so on later firmware the top
half of the screen shows garbage and the bottom half keeps the stock picture.

### Modules

The **ROM Slots** list shows each installed module, the pages it is on and
its XROM number. Modules come from **MOD files** (`.mod`):

- **Load Module...** reads a MOD file and places its pages by the file's own
  page fields. Every field of the placement is shown, and you can change any
  of them before loading.
- **Edit Placement...** moves an installed module.
- **Empty Module** removes the selected module; **Empty All Modules...**
  removes them all.

**Where to get MOD files.** The MOD files of the HP application pacs, the
PPC ROM, ZENROM and MATHSTAT match the PX-41CX's stock ROMs word for word.
Ángel Martin's current modules are on the DM41X resources page of
[SwissMicros' site](https://www.swissmicros.com/).

**Where modules can go.** From testing on the calculator:

- By default, a module goes on the first free pages from 8 up. Every stock
  module works there.
- **Pages 6 and 7** work for most modules, but not the PPC ROM (it crashes
  CAT 2 there) or the HP-16C emulator (its manual says so).
- **Page 4** is only for modules written for it, such as Library#4 and OS4.
  An ordinary module's functions are never found there.
- A module with lower and upper halves needs two **adjacent** pages, not
  necessarily an even/odd pair: Advantage on 7/8 and the PPC ROM on B/C both
  work.
- When two modules share an XROM number or a page, only one of them can be
  plugged in at a time.
- Check each module's own needs: Ladybug needs OS4 on page 4, and modules
  written for Library#4 need Library#4.

### Flashing

**Flash to PX-41CX...** in a Firmware window writes its image to the
calculator. **Flashing erases the calculator's memory and resets its clock to
2021-03-05 01:00.** To keep the memory, use Get State before flashing and Send
State afterwards.

A flash takes a few minutes and two moves of the RUN/FLASH switch. Keep the
calculator plugged in until the dialog says it's done. The dialog:

1. asks you to set the switch to FLASH, then reads the installed firmware until
   two reads agree, and saves it as the recovery image;
2. shows what the new image changes, and asks you to confirm (twice if it is a
   different firmware version);
3. writes the image and reads it back to check it;
4. asks you to set the switch back to RUN, and, if *Then set the calculator's
   clock* is ticked, goes on to set the clock as Set Clock does.

You can cancel until the write starts.

### Backups and recovery

Every flash, and every Read Installed Firmware..., makes a new folder, named
for the date and time it started, in the backup folder (`PX41_Explorer
Backups` in your home folder unless you choose another). It holds:

- `installed.hex`, the firmware that was on the calculator before the flash;
- `report.txt`, a record of each step.

Both are written as the flash goes, so a flash that's cut short still leaves
them. If the backup folder can't be written, the flash stops before it
touches the calculator.

![Preferences, Backups tab](resources/screenshots/px41_prefs_backups.png)

**Preferences → Backups** sets:

- **Backup folder**, with **Browse...**, and **Open Backup Folder** to look
  at it in Finder, Explorer or your file manager. Changing it doesn't move
  the backups already made.
- **Keep the last** *N* **backups**, 10 by default, or **All**. After each
  flash, older backup folders are deleted. Only folders a flash made are
  ever deleted, never anything else you keep there. The backup from a flash
  whose write failed or didn't read back is always kept (it holds a `KEEP`
  file), however many flashes follow; delete it yourself once you don't
  need it.

If a flash goes wrong, choose **Firmware → Flash Recovery Image...**, which
opens in the backup folder, and pick that `installed.hex`.

If the app can't, flash it by hand with Microchip's
[pymcuprog](https://pypi.org/project/pymcuprog/), with the switch on FLASH
(the port name differs by computer):

```sh
pymcuprog write -t uart -u /dev/cu.wchusbserial210 -d avr128da32 -f installed.hex --erase --verify
```

Use `avr128da28` on a board with the 28-pin chip. Then set the switch to RUN
and set the clock.

<!-- include README_common.md -->
The main window's tabs, menus, keyboard shortcuts and preferences are the same
in DM41_Explorer and PX41_Explorer, and are described in
[README_common.md](README_common.md).
<!-- end include -->

## PX41_Explorer's menus and preferences

### Calculator menu shortcuts

| Action | Windows / Linux | macOS |
| --- | --- | --- |
| Get State from PX-41CX... | Ctrl+G | Cmd+G |
| Send State to PX-41CX... | Ctrl+U | Cmd+U |

The shortcuts every app shares are in [Keyboard
Shortcuts](README_common.md#keyboard-shortcuts).

### Preferences → Connection and Backups

PX41_Explorer keeps its own preferences, recent files and XROM libraries in
`.px41_explorer.json` in your home folder, apart from DM41_Explorer's. Its
Connection tab holds the [serial port](#the-serial-port), and its Backups tab
the flash [backup folder and how many backups to
keep](#backups-and-recovery).

## Running from source

```sh
git clone https://github.com/mwheinz/DM41_Explorer.git
cd DM41_Explorer
python3 -m venv venv
source venv/bin/activate   # on Windows: venv\Scripts\activate
pip install -r requirements.txt
cd src
python3 -m gui.px41.app
```

On Linux, install `tkinter` first if Python doesn't include it (e.g. `sudo apt
install python3-tk` on Debian/Ubuntu).

## More information

- [Pierre Houbert's PX-41CX page](http://www.phweb.me/clones/px41cx/index.php)
  has the calculator's manuals.
- [More about the HP-41](README_common.md#more-about-the-hp-41) lists
  general HP-41 resources.

## License

PX41_Explorer is part of DM41_Explorer: Copyright (C) 2026 Michael Heinz,
under the GNU General Public License, version 3. See [`LICENSE`](LICENSE).
