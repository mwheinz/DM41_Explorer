# The PX-41CX's Serial Link

2026-12-19 · Michael Heinz (research by Claude)

This document describes how a PX-41CX exchanges its memory with a computer: the USB serial port, what COM → DUMP sends, what COM → LOAD takes and answers, and what PX41_Explorer does to allow for it. The text of a dump is described in `state_format.md` (section 4.1 for the PX-41CX layout). Flashing firmware is a different link, UPDI, and is covered only where it affects the memory (section 7).

## 1. Source Material

- **Tests on a real PX-41CX** (firmware 0.905, AVR128DA32 board) from 2026-12-11 to 2026-12-19, recorded in [issue #87](https://github.com/mwheinz/DM41_Explorer/issues/87): experiments 7.1 (the port), 7.2 (dumps), 7.4 (LOAD), 7.5 (reading firmware) and the measurements of byte loss, plus the device tests of PX41_Explorer in [#94](https://github.com/mwheinz/DM41_Explorer/issues/94) and [#106](https://github.com/mwheinz/DM41_Explorer/issues/106).
- **Paxer Labs' [manual](https://paxerlabs.com/px41cx/manual.html)** (the COM menu, serial settings) and **Martin Krischik's [dump scripts](https://calculator-scripts.sourceforge.io/px-41cx/dump/)** (Receive.py, Send.py), the starting point. Where they differ from what the calculator did, this document follows the calculator.
- The captures from the tests are kept outside the repository; `src/tests/data/px41cx_*.px41` holds dumps from other calculators.

## 2. The Port

| | |
| --- | --- |
| Chip | WCH CH340 variant, USB ID `1A86:7522`, product name "USB Serial" |
| Settings | 115200 baud, 8 data bits, no parity, 1 stop bit, no flow control |
| macOS | WCH's CH34xVCPDriver, approved under System Settings → General → Login Items & Extensions → Driver Extensions; `/dev/cu.wchusbserial<location>`, the number depending on the USB socket. macOS's own CH340 driver doesn't match `7522`. |
| Linux | the kernel's `ch341` driver, `/dev/ttyUSB<n>`; the user needs to be in `dialout` |
| Windows | "USB-SERIAL CH340K (COM<n>)" under Ports (COM & LPT) |

- **The port is there whenever the cable is plugged in,** with the calculator on or off, in the COM menu or not, and it stays after a DUMP. The chip is powered from USB.
- **Opening the port doesn't reset the calculator,** with DTR and RTS in any of the four combinations. The modem inputs (CTS, DSR, RI, CD) always read 0, so they can't tell whether the calculator is there; only the USB ID can.
- **The RUN/FLASH switch** connects the USB chip either to the calculator's serial port (RUN) or to the chip's programming pin (FLASH). Moving it takes the calculator off USB for a moment; it then comes back under the same name. Moving the switch doesn't change the memory. On FLASH, COM → DUMP sends nothing.
- **The calculator takes no commands.** There is no prompt, console or handshake: every transfer is started on the calculator, and the computer only receives or sends text.

## 3. DUMP

The user chooses **COM → DUMP** (switch on RUN). The calculator sends its whole memory at once, without waiting for anything from the computer:

```

PX41
0c 1000000000019c 1a70016919c19b 0000002c048020 00000000000000 
198 00000000000000 00000000000000 00000000000000 00000000c00020 
A: 09999999999000  B: 00000000000000  C: 200000002c00fd
S: 00001010000000
M: 000018a5ff83d3  N: 00000000000000  G: 00
EOF
```

A whole dump, taken right after MEMORY LOST (2026-12-12): SIZE 100 and nothing else in memory, so only two rows aren't all zeros.

- **Bytes:** ASCII only, LF line endings, no other control characters.
- **An empty line comes first,** before `PX41`. A reader has to skip it, and anything else before the header.
- **Register rows** have one space between the address and the registers and between registers, and a trailing space. **Rows that are all zeros are left out.** The special-register lines have two spaces between pairs and no trailing space. `EOF` ends the dump (`state_format.md`, section 4.1).
- **Timing:** nothing arrives until DUMP is pressed; then a full memory (about 10,000 bytes) arrives in under a second, about 110,000 baud in effect. Nothing follows `EOF`.
- **No check:** a dump has no checksum or length. A lost byte shows only as a row of the wrong shape.

## 4. LOAD

The user chooses **COM → LOAD** (switch on RUN); the computer sends a state as text.

- **When LOAD starts,** the calculator sends `Waiting for data...`.
- **It answers `OK\n`** about 12 ms after the `A:` line, the first special-register line, before the rest has been sent. So the end of the register rows ends the load, and **`EOF` is optional**.
- **What it accepts:** one space between registers (its own layout) or two (the DM41 layout), LF or CR LF line endings, with or without `EOF`. Rows left out are loaded as zeros.
- **No pacing is needed.** Send.py waits 0.1 s after each line; a full state sent with no pauses (10,040 bytes in 0.87 s) loaded correctly.
- **`OK` doesn't mean the state arrived intact.** In one test a row was lost or garbled and the calculator still answered `OK`. The firmware holds an `ERROR\n` string beside `OK\n`, but no load has produced it. The only check is to DUMP afterwards and compare.
- **The power-up flags change.** A state sent with flag 25 (error ignore) set came back with it clear; loading that dump again changed nothing more. LOAD seems to do what turning on an HP-41 does: flags 11–20 and 22–25 cleared, 26 set, 21 following 55, and 45–55 the system's own.
- **Special register `S`** came back as `00001010000000` after every load in 7.4, whatever was sent (`00101010000000`). `A`, `B`, `C`, `M`, `N` and `G` matched what was sent, but those may simply be what the COM menu leaves.
- **The clock isn't changed** by a LOAD.
- **Cancelling LOAD on the calculator once data has started arriving clears the memory** (MEMORY LOST).
- **Data sent before LOAD is chosen is lost.** The calculator doesn't buffer it.

## 5. How PX41_Explorer Uses the Link

`src/engine/px41_link.py` does the transfers, with no Tk, so tests can drive a fake calculator.

- **Finding the port:** the first port with USB ID `1A86:7522`, unless the user chose one in Preferences (`engine/usb_ports.py`, #106).
- **Opening it:** only for a transfer, at 115200 8N1 with DTR and RTS low, and closed afterwards. If the port vanishes before any data arrives (the switch moved), it is looked for again.
- **Get State:** waits, with no time limit but Cancel, for the dump. It ends 0.5 s after `EOF`, or 3 s after the `M:` line if no `EOF` comes. It skips anything before `PX41`, then checks every line (row shape, addresses in order, the `A:`, `S:`, `M:` lines) and parses the dump; a damaged dump is refused, and the user asked to DUMP again.
- **Send State:** sends the state in the PX-41CX's own layout, all at once, whatever layout it was opened in. The user may click Send before choosing LOAD: when `Waiting for data...` arrives after the state went out, the state is sent again (up to three times). It waits up to 10 s for `OK` once the calculator has said anything.
- **The check after a load** (optional, on by default): the user DUMPs, and the app compares every register with what it sent, allowing for changes in the power-up flags and naming those that changed. The CPU's special registers are left out of the comparison.
- **Set Clock** (#99) uses LOAD too: it sends a state holding a program that sets the date and waits at a prompt for R/S at the minute the dialog counts down to. It replaces the whole memory.

## 6. Byte Loss

Lost bytes were seen in dumps, a LOAD and firmware reads while the calculator was reached through a Linux VM under UTM on a Mac: 9 of 40 dumps lost runs of 1 to 198 bytes from the middle of the stream, under either of UTM's USB controllers. Timing showed the calculator had sent them. Natively on macOS, 0 of 21 dumps lost any, and firmware reads and loads were clean too. So the loss came from the VM's USB passthrough, not the calculator or the cable. On Linux itself, in the same VM, Get State and Send State with the check both passed (2026-12-18).

PX41_Explorer still assumes bytes can be lost: every dump is checked line by line, every load can be checked with a DUMP, and firmware is read until two reads agree.

## 7. UPDI and the Memory

Flashing and reading the firmware (switch on FLASH) go through the AVR's UPDI programming interface, not COM. **Every UPDI session, even one that only reads or fails its device check, resets the calculator: it clears the HP-41 memory and sets the clock to 2021-03-05 01:00.** A DUMP before and a LOAD after restore the memory byte for byte; the clock has to be set again (Set Clock, or on the calculator). #105 looks for a way to read the firmware without the reset.

## 8. Open Questions

- Does anything make LOAD answer `ERROR`?
- Does LOAD restore the CPU registers `A`, `B`, `C`, `M`, `N` and `G`, and why does `S` always come back as `00001010000000`?
- Two early sends in #94, right after a MEMORY LOST, reported differences in registers `003`, `008`–`00a` and `1ac`. They haven't come back.
- Special register `C` after MEMORY LOST had a leading `2` where #82's rule (the flags shifted right two digits, ending `00fd`) predicts `0`.
- Does byte loss happen on a bare-metal Linux machine, or only in a VM?
