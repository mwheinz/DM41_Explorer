"""Read a PX-41CX's flash over UPDI without resetting the AVR (#105).

Every pymcuprog session (and so every prog.py command and every read in
PX41_Explorer) clears the calculator's memory and resets its clock (#87,
7.5). The read isn't the cause: pymcuprog's enter_progmode() holds the AVR
in reset, sends the NVM programming key and toggles reset, and
leave_progmode() resets it again, and the firmware treats any restart as a
cold start. Reading flash is only UPDI loads from 0x800000 + offset, which
an unlocked AVR Dx should allow without the key and so without a reset.

This script tests that. It builds pymcuprog's UPDI stack from its lowest
layers (physical, 24-bit datalink, read/write) and, through ReadOnlyUpdi,
can only:

- read the SIB, the UPDI control/status registers and the signature row;
- read flash (UPDI address 0x800000 up), in 256-byte pieces;
- set CLKREQ in ASI_SYS_CTRLA if it isn't set (it was, by default, on
  the calculator); --no-clkreq leaves it alone;
- after a failed read, send a double BREAK, which restarts UPDI's own
  state machine (not the AVR), and read UPDI's error code;
- with --baud above 115200, raise UPDI's own clock (ASI_CTRLA) and the
  guard time (CS_CTRLA), as DxCore's prog.py does, then the port's rate.

The first runs found the CPU asleep (INSLEEP) and every bus read empty,
even with CLKREQ, and UPDI silent after the failed read. So the script
waits (--wait, 60 s) for the CPU to wake: run a looping program on the
calculator (LBL 01, GTO 01, R/S) before typing READ, and leave it running
until the reads end. The third run proved the point: awake, the signature
and 15 KB of flash read cleanly; once the CPU slept again, every read
failed with PESIG 3 (bus access). So a read that fails while the CPU
sleeps waits for it to wake and goes on from the same address.

The CX clock display keeps the CPU awake for a while (about 25 s once),
not for good, and only a running program kept it awake throughout. At
115200 a read takes 18 s; --baud 460800 should bring it to about 5 s, so
both reads fit while the clock display runs.
- at the end, set UPDIDIS in UPDI CTRLB, which turns UPDI off again.

It never writes the reset request (ASI_RESET_REQ), never sends a key and
never touches NVM. If the chip is locked it stops before reading flash.

It reads the whole flash twice (--reads to change that) and keeps the image
only if two reads agree, as tools/px41_read_firmware.py does. With
--compare FILE (an earlier read-back, e.g. from ~/PX41_Explorer Backups) it
also checks the image against that.

Before running it:

1. Get State (PX41_Explorer, or tools/px41_capture.py) and keep the dump.
2. Note the time on the calculator's clock.
3. Put the switch on FLASH.

Afterwards, put the switch on RUN and record in #105:

- whether the calculator shows MEMORY LOST, and whether the clock kept time;
- a new Get State, compared with the one before (tools/px41_capture.py
  --compare BEFORE.px41);
- this script's report.

Output (default src/scratch/px41/firmware/readback/, gitignored):

    <stamp>[_label].noreset.hex         the image, only if two reads agree
    <stamp>[_label].noreset.readN.hex   each complete read
    <stamp>[_label].noreset.report.txt  status registers, signature, reads

--watch SECONDS reads no memory at all. It polls the sleep status and,
for each phase you label as you go (type a word and Enter: off, on,
clock, ...), reports the share of time the CPU was awake and how long its
awake and asleep spells were. That shows which calculator state, if any,
keeps the CPU awake long enough for a read.

Usage (from the repository root):

    dm41-venv/bin/python tools/px41_updi_read.py [--label first]
        [--compare ~/PX41_Explorer\\ Backups/.../installed.hex]
    dm41-venv/bin/python tools/px41_updi_read.py --watch 300
"""

import argparse
import datetime
import hashlib
import logging
import queue
import statistics
import sys
import threading
import time
from pathlib import Path

from px41_capture import find_port  # also puts src/ on the path
from px41_verify import compare_images, read_hex

from px41 import intel_hex  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
DEFAULT_OUT = REPO / "src" / "scratch" / "px41" / "firmware" / "readback"
BAUD = 115200
FLASH_SIZE = 0x20000
FLASH_UPDI = 0x800000  # where an AVR Dx's flash sits in UPDI's address space
SIGROW = 0x1100
PIECE = 0x100  # UPDI's longest repeat
PIECE_TRIES = 3
DEVICES = {0x1E9709: "AVR128DA32", 0x1E970A: "AVR128DA28"}

# UPDI control/status registers and bits (pymcuprog serialupdi/constants.py)
CS_STATUSA, CS_STATUSB, CS_CTRLA, CS_CTRLB = 0x00, 0x01, 0x02, 0x03
ASI_KEY_STATUS, ASI_CTRLA = 0x07, 0x09
ASI_SYS_CTRLA, ASI_SYS_STATUS = 0x0A, 0x0B
# ASI_SYS_CTRLA bit 0: UPDI asks for the system clock, so it can reach the
# bus while the CPU sleeps. Bit 1 (UROWWRITE_FINAL) is never set here.
SYS_CTRLA_CLKREQ, SYS_CTRLA_UROW_FINAL = 1 << 0, 1 << 1
CTRLB_UPDIDIS, CTRLB_CCDETDIS = 1 << 2, 1 << 3
INSLEEP = 1 << 4
SYS_STATUS_BITS = {
    5: "RSTSYS (in reset)",
    4: "INSLEEP",
    3: "NVMPROG",
    2: "UROWPROG",
    0: "LOCKSTATUS (locked)",
}


class ReadOnlyUpdi:
    """pymcuprog's UPDI read/write layer, with only reads exposed, plus
    the one write that turns UPDI off. Nothing here can reset the AVR."""

    def __init__(self, port, baud):
        """Connects at BAUD, then switches to `baud` if it is faster."""
        from pymcuprog.serialupdi.link import UpdiDatalink24bit
        from pymcuprog.serialupdi.physical import UpdiPhysical
        from pymcuprog.serialupdi.readwrite import UpdiReadWrite

        self.baud = baud
        self._phy = UpdiPhysical(port, BAUD)  # sends one BREAK
        self._link = UpdiDatalink24bit()
        self._link.set_physical(self._phy)
        self._link.init_datalink()  # sets guard time and CCDETDIS in CTRLA/CTRLB
        self._rw = UpdiReadWrite(self._link)
        self._go_fast()

    def _go_fast(self):
        """As DxCore's prog.py does for a faster link: a longer guard time
        (CS_CTRLA), UPDI's own clock raised (ASI_CTRLA UPDICLKDIV: 3 is
        4 MHz, the default; 2 is 8 MHz; 1 is 16 MHz), then the port's baud
        rate. UPDI registers only; the AVR's clock is untouched."""
        if self.baud <= BAUD:
            return
        self._link.stcs(CS_CTRLA, 0x06)
        self._link.stcs(ASI_CTRLA, 0x01 if self.baud >= 460800 else 0x02)
        self._phy.ser.baudrate = self.baud

    def sib(self) -> str:
        return bytes(self._rw.read_sib()).decode("ascii", "replace").strip()

    def cs(self, address) -> int:
        return self._rw.read_cs(address)

    def read(self, address, size) -> bytes:
        return bytes(self._rw.read_data(address, size))

    def recover(self):
        """After a failed bus read UPDI stops answering: a double BREAK
        puts its state machine back to the start (UPDI's, not the AVR's),
        and the link settings are sent again."""
        self._phy.send_double_break()  # reopens the port at BAUD
        self._link.init_datalink()
        self._go_fast()  # the BREAK set UPDI back to its defaults

    def request_clock(self, sys_ctrla):
        """Sets CLKREQ, keeping the other bits of ASI_SYS_CTRLA but never
        UROWWRITE_FINAL. Keeps the clock running for UPDI; resets nothing."""
        value = (sys_ctrla | SYS_CTRLA_CLKREQ) & ~SYS_CTRLA_UROW_FINAL
        self._rw.write_cs(ASI_SYS_CTRLA, value)

    def disable_and_close(self):
        """Turns UPDI off (as pymcuprog does, but without its reset first)
        and lets the port go."""
        try:
            self._rw.write_cs(CS_CTRLB, CTRLB_UPDIDIS | CTRLB_CCDETDIS)
        finally:
            if self._phy.ser:
                self._phy.ser.close()
                self._phy.ser = None


def describe_sys_status(value) -> str:
    bits = [name for bit, name in SYS_STATUS_BITS.items() if value & (1 << bit)]
    return f"0x{value:02X}" + (f" ({', '.join(bits)})" if bits else " (none set)")


def wait_awake(updi, seconds, log):
    """Polls ASI_SYS_STATUS until the CPU is awake or `seconds` pass;
    returns the last status read."""
    print(
        f"The CPU is asleep. Waiting up to {seconds} s for it to wake: run a "
        "program that loops (LBL 01, GTO 01, then R/S), or press keys.",
        flush=True,
    )
    deadline = time.monotonic() + seconds
    status = updi.cs(ASI_SYS_STATUS)
    while status & INSLEEP and time.monotonic() < deadline:
        time.sleep(0.05)
        status = updi.cs(ASI_SYS_STATUS)
    log.append(f"ASI_SYS_STATUS after waiting: {describe_sys_status(status)}")
    print(log[-1])
    return status


def read_or_recover(updi, address, size, log):
    """A bus read. If it comes back short, UPDI is brought back (double
    BREAK), its error code logged, and what arrived returned."""
    try:
        data = updi.read(address, size)
    except Exception as e:  # pymcuprog's protocol errors
        log.append(f"read of {size} at 0x{address:06X} failed: {e}")
        data = b""
    if len(data) == size:
        return data
    log.append(f"read of {size} at 0x{address:06X}: {len(data)} bytes")
    try:
        updi.recover()
        # PESIG, UPDI's last error: 3 is "access to the bus failed"
        statusb = updi.cs(CS_STATUSB)
        status = updi.cs(ASI_SYS_STATUS)
        log.append(
            f"recovered: STATUSB 0x{statusb:02X}, SYS {describe_sys_status(status)}"
        )
    except Exception as e:
        log.append(f"recovery failed: {e}")
    print("\n".join(log[-2:]))
    return data


class Phase:
    """One labelled stretch of --watch: how the CPU's sleep status changed."""

    def __init__(self, label, now):
        self.label = label
        self.start = self.last = now
        self.awake = None  # state at the last poll
        self.since = now  # when that state began
        self.awake_time = 0.0
        self.polls = 0
        self.spells = {True: [], False: []}  # finished awake / asleep spells

    def sample(self, now, awake):
        if self.awake is not None:
            if self.awake:
                self.awake_time += now - self.last
            if awake != self.awake:
                self.spells[self.awake].append(now - self.since)
                self.since = now
        else:
            self.since = now
        self.awake, self.last = awake, now
        self.polls += 1

    def end(self, now):
        if self.awake is not None:
            if self.awake:
                self.awake_time += now - self.last
            self.spells[self.awake].append(now - self.since)
        self.last = now

    def summary(self) -> str:
        length = self.last - self.start
        share = self.awake_time / length if length else 0.0

        def spells(durations):
            if not durations:
                return "none"
            ms = [d * 1000 for d in durations]
            return (
                f"{len(ms)}, median {statistics.median(ms):.0f} ms, "
                f"shortest {min(ms):.0f} ms, longest {max(ms):.0f} ms"
            )

        return (
            f"{self.label}: {length:.1f} s, {self.polls} polls "
            f"({self.polls / length if length else 0:.0f}/s), awake {share:.0%}\n"
            f"    awake spells: {spells(self.spells[True])}\n"
            f"    asleep spells: {spells(self.spells[False])}"
        )


def _lines(into):
    """Feeds lines typed on stdin into a queue (for --watch)."""
    try:
        for line in sys.stdin:
            into.put(line.strip())
    except (OSError, ValueError):
        pass
    into.put(None)


def watch(updi, seconds, log):
    """Polls ASI_SYS_STATUS for `seconds` (or until Ctrl-C or "q") and
    measures how long the CPU stays awake and asleep. Typing a label and
    Enter starts a new phase, so each calculator state gets its own
    numbers. Reads no memory."""
    print(
        f"Watching the CPU's sleep for up to {seconds} s. Put the calculator in "
        "a state, type a word for it (e.g. off, on, clock, key) and press "
        "Enter; repeat for each state. Type q or press Ctrl-C to stop.",
        flush=True,
    )
    lines = queue.Queue()
    threading.Thread(target=_lines, args=(lines,), daemon=True).start()
    now = time.monotonic()
    end = now + seconds
    phases = [Phase("start", now)]
    shown = now
    try:
        while now < end:
            try:
                line = lines.get_nowait()
            except queue.Empty:
                pass
            else:
                if line is None or line.lower() == "q":
                    break
                phases[-1].end(now)
                print(f"\n{phases[-1].summary()}", flush=True)
                phases.append(Phase(line or f"phase {len(phases) + 1}", now))
            try:
                awake = not updi.cs(ASI_SYS_STATUS) & INSLEEP
            except Exception as e:  # pymcuprog's protocol errors
                log.append(f"status read failed: {e}")
                updi.recover()
                now = time.monotonic()
                continue
            now = time.monotonic()
            phases[-1].sample(now, awake)
            if now - shown >= 0.5:
                shown = now
                phase = phases[-1]
                state = "AWAKE " if awake else "asleep"
                share = phase.awake_time / max(now - phase.start, 1e-9)
                print(
                    f"\r  [{phase.label}] {state} {now - phase.start:5.1f} s, "
                    f"awake {share:4.0%}   ",
                    end="",
                    flush=True,
                )
    except KeyboardInterrupt:
        pass
    phases[-1].end(time.monotonic())
    print()
    log.append("Watched ASI_SYS_STATUS INSLEEP; no memory read.")
    summaries = [phase.summary() for phase in phases if phase.polls]
    return 0, ["Watch, by phase:"] + summaries


def read_flash(updi, log, number, wait):
    """All of flash, or None if a piece kept coming back short. A piece
    that fails because the CPU fell asleep is read again once it wakes
    (up to `wait` seconds each time); such retries don't count as tries."""
    data = bytearray()
    retries = sleeps = 0
    started = time.monotonic()
    for offset in range(0, FLASH_SIZE, PIECE):
        attempt = 0
        while True:
            piece = read_or_recover(updi, FLASH_UPDI + offset, PIECE, log)
            if len(piece) == PIECE:
                break
            if wait > 0 and updi.cs(ASI_SYS_STATUS) & INSLEEP:
                sleeps += 1
                log.append(f"read {number}: 0x{offset:05X}: the CPU fell asleep")
                print()
                if not wait_awake(updi, wait, log) & INSLEEP:
                    continue  # awake again: this didn't count as a try
            attempt += 1
            retries += 1
            log.append(
                f"read {number}: 0x{offset:05X} try {attempt}: "
                f"{len(piece)} of {PIECE} bytes"
            )
            if attempt >= PIECE_TRIES:
                log.append(f"read {number}: gave up at 0x{offset:05X}")
                print(f"\n  gave up at 0x{offset:05X}", flush=True)
                return None
        data += piece
        if offset % 0x2000 == 0:
            print(f"\r  {len(data) // 1024:3d} KB", end="", flush=True)
    seconds = time.monotonic() - started
    print(f"\r  {FLASH_SIZE // 1024} KB in {seconds:.0f} s", flush=True)
    log.append(
        f"read {number}: complete in {seconds:.1f} s, {retries} piece retries, "
        f"{sleeps} waits for the CPU to wake"
    )
    return bytes(data)


def save_hex(path, data):
    path.write_text(intel_hex.write(data, bytearray([1]) * len(data)))


def md5(data) -> str:
    return hashlib.md5(data).hexdigest()


def describe_mismatch(a, b) -> str:
    differ = [i for i in range(min(len(a), len(b))) if a[i] != b[i]]
    return f"{len(differ)} bytes differ, from 0x{differ[0]:05X} to 0x{differ[-1]:05X}"


def experiment(updi, args, base, log):
    """The reads; returns (status, result lines)."""
    log.append(f"SIB: {updi.sib()!r}")
    log.append(f"UPDI STATUSA: 0x{updi.cs(CS_STATUSA):02X}")
    log.append(f"ASI_KEY_STATUS: 0x{updi.cs(ASI_KEY_STATUS):02X}")
    status = updi.cs(ASI_SYS_STATUS)
    log.append(f"ASI_SYS_STATUS before: {describe_sys_status(status)}")
    print("\n".join(log[-4:]))
    if status & 1:
        return 1, ["The chip is LOCKED: flash can't be read without a chip erase."]
    if status & (1 << 3):
        log.append("NVMPROG was already set: some earlier session left it on.")
    shown = len(log)
    sys_ctrla = updi.cs(ASI_SYS_CTRLA)
    log.append(f"ASI_SYS_CTRLA: 0x{sys_ctrla:02X}")
    if args.clkreq and not sys_ctrla & SYS_CTRLA_CLKREQ:
        updi.request_clock(sys_ctrla)
        log.append(f"CLKREQ set: ASI_SYS_CTRLA now 0x{updi.cs(ASI_SYS_CTRLA):02X}")
        status = updi.cs(ASI_SYS_STATUS)
        log.append(f"ASI_SYS_STATUS with CLKREQ: {describe_sys_status(status)}")
    print("\n".join(log[shown:]))
    if args.watch:
        return watch(updi, args.watch, log)
    if status & INSLEEP and args.wait > 0:
        status = wait_awake(updi, args.wait, log)

    signature = read_or_recover(updi, SIGROW, 3, log)
    device_id = int.from_bytes(signature, "big") if len(signature) == 3 else None
    name = DEVICES.get(device_id, "unknown")
    log.append(f"Signature: {signature.hex(' ')} ({name})")
    print(log[-1])
    if name == "unknown":
        return 1, ["The signature isn't an AVR128DA32 or DA28's; stopping."]

    images = []
    kept = None
    for number in range(1, args.reads + 1):
        print(f"Read {number} of {args.reads}:", flush=True)
        image = read_flash(updi, log, number, args.wait)
        images.append(image)
        if image is None:
            continue
        save_hex(args.out / f"{base}.read{number}.hex", image)
        log.append(f"read {number}: MD5 {md5(image)}")
        if image == bytes([0xFF]) * FLASH_SIZE or image == bytes(FLASH_SIZE):
            log.append(f"read {number}: all 0x{image[0]:02X}: UPDI read nothing")
        for other in images[:-1]:
            if other is not None and other == image:
                kept = image
        if kept is None and number >= 2:
            earlier = next((i for i in images[:-1] if i is not None), None)
            if earlier is not None:
                log.append(
                    f"read {number} vs earlier: {describe_mismatch(earlier, image)}"
                )
    status = updi.cs(ASI_SYS_STATUS)
    log.append(f"ASI_SYS_STATUS after: {describe_sys_status(status)}")
    print(log[-1])

    if kept is None:
        return 2, [f"NOT VERIFIED: no two of {args.reads} reads agree; no image kept."]
    if kept in (bytes([0xFF]) * FLASH_SIZE, bytes(FLASH_SIZE)):
        return 2, ["The reads agree but are blank: UPDI reads don't reach flash."]
    path = args.out / f"{base}.hex"
    save_hex(path, kept)
    result = [f"VERIFIED: two reads agree. Kept {path}", f"MD5 {md5(kept)}"]
    if args.compare:
        differ = compare_images(read_hex(args.compare), dict(enumerate(kept)))
        if differ:
            result.append(f"BUT IT DIFFERS from {args.compare}:")
            result.append(
                f"  {len(differ)} bytes differ, "
                f"from 0x{differ[0]:05X} to 0x{differ[-1]:05X}"
            )
            return 3, result
        result.append(f"It matches {args.compare} exactly.")
    return 0, result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", help="serial port path (default: find the calculator)")
    ap.add_argument(
        "--baud",
        type=int,
        default=BAUD,
        help="UPDI baud rate after connecting at 115200: 230400 sets UPDI's "
        "clock to 8 MHz, 460800 or more to 16 MHz (as prog.py does)",
    )
    ap.add_argument("--reads", type=int, default=2, help="reads of the whole flash")
    ap.add_argument(
        "--compare", type=Path, help="an earlier read-back to check against"
    )
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output folder")
    ap.add_argument("--label", default="", help="added to the file names")
    ap.add_argument(
        "--no-clkreq",
        dest="clkreq",
        action="store_false",
        help="don't ask for the system clock (CLKREQ) before reading",
    )
    ap.add_argument(
        "--wait",
        type=int,
        default=60,
        help="seconds to wait for the CPU to wake before reading (0: don't)",
    )
    ap.add_argument(
        "--watch",
        type=int,
        metavar="SECONDS",
        default=0,
        help="read no memory: measure how long the CPU stays awake, in "
        "phases you label as you go, for up to SECONDS",
    )
    ap.add_argument("--verbose", action="store_true", help="pymcuprog's own log")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.WARNING)
    if args.reads < 2:
        ap.error("--reads must be at least 2, so two reads can be compared")
    if args.compare:
        args.compare = args.compare.expanduser()
        if not args.compare.exists():
            ap.error(f"--compare: {args.compare} not found")

    port = find_port(args.port)
    if not port:
        print("The calculator's port is not there. Plug it in.", file=sys.stderr)
        return 1
    word = "WATCH" if args.watch else "READ"
    if args.watch:
        print(f"About to watch the CPU's sleep on {port}; no memory is read.")
    else:
        print(f"About to read the flash on {port} without resetting the calculator.")
        print("This only reads, but if it clears the memory anyway you'll want")
        print("a Get State from before. Note the clock's time too.")
    try:
        answer = input(f"Put the switch on FLASH, then type {word} and press Enter: ")
    except (KeyboardInterrupt, EOFError):
        answer = ""
    if answer.strip().upper() != word:
        print(f"\nNot started: type {word}, not just Enter.")
        return 1

    args.out.mkdir(parents=True, exist_ok=True)
    base = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    base += (f"_{args.label}" if args.label else "") + (
        ".watch" if args.watch else ".noreset"
    )
    started = datetime.datetime.now().isoformat(timespec="seconds")
    what = "Sleep watch" if args.watch else "UPDI read without reset"
    log = [f"{what} (#105) on {port} at {args.baud} baud, {started}"]
    updi = None
    try:
        updi = ReadOnlyUpdi(port, args.baud)
        status, result = experiment(updi, args, base, log)
    except Exception as e:  # report whatever pymcuprog raised
        log.append(f"FAILED: {type(e).__name__}: {e}")
        status, result = 1, [f"FAILED: {e}", "Is the switch on FLASH?"]
    finally:
        if updi is not None:
            try:
                updi.disable_and_close()
                log.append("UPDI disabled (UPDIDIS), no reset sent.")
            except Exception as e:
                log.append(f"Turning UPDI off failed: {e}")

    result += [
        "",
        "Now put the switch on RUN and check:",
        "- MEMORY LOST on the display? Is the clock still right?",
        "- Get State, and compare it with the one taken before",
        "  (tools/px41_capture.py --compare BEFORE.px41).",
        "Record the outcome and this report in #105.",
    ]
    report = args.out / f"{base}.report.txt"
    report.write_text("\n".join(log + [""] + result) + "\n")
    print()
    print("\n".join(result))
    print(f"Report: {report}")
    return status


if __name__ == "__main__":
    sys.exit(main())
