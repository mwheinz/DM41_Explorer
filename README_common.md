# The main window: tabs, menus, shortcuts and preferences

DM41_Explorer and PX41_Explorer share the same main window. This part of their
documentation is kept in one file and copied into each app's README when it is
built; the screenshots show DM41_Explorer.

## The Tabs

### Overview Tab

![Overview](resources/screenshots/overview.png)

The Overview tab shows a quick summary of the loaded memory state. It is almost
entirely read-only, except for the address of the R00 register, which you can
adjust if you want to experiment with synthetic programming.

### Flags Tab

![Flags](resources/screenshots/flags_view.png)

A complete list of all the user and system flags and their current values.
Some of the flags are available for use by HP41 applications, some control
system behavior, and others pertain to peripherals and may have no effect on
your calculator. Some flags are automatically reset each time the calculator is
turned on. See the HP-41 documentation for details.

### Programs Tab

![Programs](resources/screenshots/program_view.png)

The Programs tab lists the programs currently loaded into the program
memory portion of the loaded state file. From this view you can export and
remove loaded programs, and import new ones. Programs can be imported or
exported in RAW, TXT, or DAT format. The app also supports "PPC" format,
which is the same as DAT format but with line breaks. RAW files are read with
or without hp41uc's checksum trailer; exported RAW files have one unless you
turn it off in Preferences → General. A file to import can hold
several programs, each ending with its own END; they are all imported, in the
order they appear in the file. To export several programs into one file,
Shift- or Cmd/Ctrl-click to select their rows before choosing Export.

### Key Assignments Tab

![Key Assigns - DM41L layout](resources/screenshots/key_assigns_dm41l.png)

![Key Assigns - DM41X layout](resources/screenshots/key_assigns_dm41x.png)

The Key Assignments tab allows you to view and edit the user key assignments
in the loaded state file. It shows the DM41L's own keyboard in DM41L mode, the
PX-41CX's in PX41_Explorer, and the classic HP-41 keyboard otherwise.

Each key has a button for its unshifted assignment and one for its
shifted assignment; clicking either lets you edit it. You can choose:

- **Function:** a built-in function, or one from an active [XROM
  library](#xrom-libraries), by picking it or typing its name. A typed name is
  looked up the way `ASN` does it on the calculator, so with the Standard
  Applications Pac active, `LOG` is the pac's LOG. When two functions share a
  name, the list shows where each comes from. You can also type `XROM 26,38` or
  `XROM "LOG"`.
- **XROM:** any XROM function by its module (1–31) and function (0–63) numbers,
  whether or not a library names it.
- **Program:** one of the currently defined global labels.
- **Raw Hex:** one or two hexadecimal bytes, allowing you to directly assign
  synthetic instructions.

![Key assignment dialog, XROM tab](resources/screenshots/key_assign_xrom.png)

**Save PDF…** (or Cmd/Ctrl+E) saves a printable diagram of the keyboard,
titled with the state's name, with every assignment on its key: shifted
assignments on a gold strip across the top of the key, unshifted ones below.
Global labels are marked with ▸, and an assignment whose key flag is clear
(as after `LKAOFF`) has a dashed outline. A list of all the assignments
follows on a second page.

### Alarms Tab

![Alarms](resources/screenshots/alarms_view.png)

The Alarms tab lists the alarms in the loaded state in the order they will go
off, with each one's trigger time, repeat interval, type, and message or
program label. An alarm marked past due in the Status column won't go off by
itself until it is reactivated on the calculator (see the HP-41CX Owner's
Manual).

An alarm is one of three types:

- **Message:** shows a message of up to 24 characters.
- **Control:** runs the specified global label of up to 22 characters. With
  no label, it resumes the current program from its current line.
- **Conditional:** like Control, but runs the program only if the calculator
  is off when the alarm goes off.

#### Adding an alarm

![Add Alarm dialog](resources/screenshots/alarm_add.png)

Click **Add Alarm** and fill in:

- **Trigger date** as YYYY-MM-DD and **trigger time** as 24-hour HH:MM:SS.
- **Type**, then the **message** or **global label** it asks for. These use
  the calculator's character set: it has no lowercase letters above `e`, so
  use uppercase, or a trigraph such as `\nnn` for a special character (see
  [docs/trigraphs.md](docs/trigraphs.md)).
- **Repeats**, if the alarm should go off again, with the interval in days,
  hours, minutes, and seconds.
- **Past due**, to store the alarm already past due.

Click **Save**. The alarm takes its place in the list by trigger time. If it
can't be stored, for instance because memory is full or the message is too
long, the app says why and leaves the alarms as they were. The same
applies when you edit an alarm.

#### Editing and removing an alarm

![Edit Alarm dialog](resources/screenshots/alarm_edit.png)

Select an alarm and click **Edit**, or double-click it, to open the same
dialog filled in with that alarm's settings. Change what you need and click
**Save**. To delete an alarm, select it and click **Remove**; the app
asks you to confirm first.

### Data Registers Tab

![Data Registers](resources/screenshots/registers_view.png)

The Data Registers view shows the contents of user memory, and allows you to
import, export, and alter portions of it. It's broken into two halves (to make
better use of space) and you can enter BCD, ASCII, or hexadecimal data into any
register. Select a register with the mouse, then click on the desired action.

### XM Files Tab

![XM Files](resources/screenshots/xm_files.png)

The XM Files view is organized similarly to the Data Registers view, and allows
you to import, export, and alter files in Extended Memory. Unlike the Data
Registers view, there is no raw hex entry: a Data file holds numbers and an
ASCII file holds text. Program files can be viewed and removed, but not created
or edited.

### Hex View Tab

![Hex View](resources/screenshots/hex_view.png)

The Hex view shows the raw contents of calculator memory, color-coded by the
region. It is useful for studying how HP41 memory is organized.

## Tools and Help Menus

- **Tools > Pack Memory…** packs program memory, key assignments, and alarms
  the way the calculator's PACK does, and reports how many registers it
  reclaimed. Packing before an import makes the most room available.
- **Tools > XROM Libraries…** — see [XROM Libraries](#xrom-libraries) below.
- **Help > FOCAL Mnemonics Reference** lists every instruction's name, the
  other spellings that importing a TXT program and the key assignment dialog
  accept, and the character-substitution and trigraph tables. It can stay open
  while you work.
- **Help > Keyboard Shortcuts** lists the [keyboard
  shortcuts](#keyboard-shortcuts).

### XROM Libraries

![XROM Libraries](resources/screenshots/xrom_libraries.png)

An XROM instruction stores only a module and function number; its name
comes from the ROM it calls. The app knows the built-in ROMs of each
model, and **Tools > XROM Libraries** lets you turn on names for others:
the 20 application pacs on the DM41X's disk and the Thermal Printer come
with the app, and **Add…** imports any other ROM from a `.mod` file,
an hp41uc XROM list or a library file. Tick the libraries you use and put
them in the order of the calculator's ROM pages. A conflict panel shows
where they clash, for instance two modules that share an XROM number.

See [docs/xrom_libraries.md](docs/xrom_libraries.md) for how names are
looked up, what the conflict messages mean and the library file format.

## Keyboard Shortcuts

The apps are menu-driven, and every shortcut below mirrors a menu item (or,
for Export/Import, a tab's header button). `Ctrl` is used on Windows and Linux;
macOS uses `Cmd` for the same shortcuts.

| Action | Windows / Linux | macOS |
| --- | --- | --- |
| New Memory Buffer | Ctrl+N | Cmd+N |
| Open State... | Ctrl+O | Cmd+O |
| Save State | Ctrl+S | Cmd+S |
| Save State As... | Ctrl+Shift+S | Cmd+Shift+S |
| Preferences | Ctrl+, | Cmd+, |
| Quit | Ctrl+Q | Cmd+Q |
| Refresh Tabs | F5 | F5 |
| Export... | Ctrl+E | Cmd+E |
| Import... | Ctrl+I | Cmd+I |

Each app adds shortcuts for its own calculator menu; its README lists them.

Export and Import act on whichever tab is currently active. Export works on
the Data Registers, XM Files, Programs, and Key Assignments tabs (where it is
Save PDF…), and Import on the Data Registers, XM Files, and Programs tabs;
elsewhere they do nothing.

## Preferences

Open Preferences from the File menu on Windows and Linux, or from the
application menu on macOS (Ctrl+, or Cmd+,). Settings are grouped in four
tabs, and nothing changes until you click **Save**. Each app keeps its own
preferences in your home folder: `.dm41_explorer.json` for DM41_Explorer and
`.px41_explorer.json` for PX41_Explorer.

### General

![Preferences, General tab](resources/screenshots/prefs_general.png)

- **Calculator model** (DM41_Explorer only): DM41L or DM41X. Changing the
  model starts a new, empty memory state.
- **Log level** and **Log file directory:** how much the app records in its
  log file (`dm41_explorer.log` or `px41_explorer.log`), and where that file
  goes. Attach the log to a bug report. The default level, INFO, is enough for
  most problems; DEBUG records much more.
- **Write a checksum in exported RAW files:** on by default. Turn it off for
  tools that expect the program bytes alone, such as V41 or hp41uc's `/k`
  option.

### Appearance

![Preferences, Appearance tab](resources/screenshots/prefs_appearance.png)

- **Appearance mode:** System (follows your computer's light or dark
  setting), Light, or Dark.
- **Color theme:** the color of buttons and other controls: blue, dark-blue,
  gold, or green.
- **Higher-contrast colors:** on by default; adjusts the theme's colors so
  text is easier to read.

The appearance mode changes as soon as you save. The color theme and contrast
take effect the next time you start the app.

### Fonts

![Preferences, Fonts tab](resources/screenshots/prefs_fonts.png)

The apps use four fonts: **Application** for labels, buttons, and
tables; **Small text** for captions and hints; **Headings**; and **Monospace**
for addresses, register contents, and other fixed-width text. For each one you
can choose a family (click the button to pick from a list; Monospace lists
only fixed-width fonts), a size, and bold. The sample under each row shows how
it will look. **System Default** and **Default** use your platform's usual
font and size, and **Restore Defaults** sets every row back to them. Font
changes take effect the next time you start the app.

### Connection

The Connection tab is different in each app, and is described with that app's
own menus.

## More about the HP-41

- [HP41.org](https://www.hp41.org) is a large archive of HP-41 software,
  manuals and articles.
- [The Museum of HP Calculators](https://www.hpmuseum.org) has the history of
  the HP-41 and its peripherals, and a forum where HP-41 users and clone makers
  meet.
- [hp41uc](https://sourceforge.net/projects/hp41uc/) converts HP-41 programs
  between text, RAW and other formats, and lists XROM modules.
