"""Capture a PX-41CX DUMP as raw bytes and report what arrived (#87, step 7.1).

The script waits for the PX-41CX's USB-serial port to appear (it is there
whenever the calculator is plugged in), then opens it at 115200 8N1 and
records every byte exactly as received, with the time each chunk arrived.
Start it, wait for "Port open", then choose COM, DUMP on the calculator.

It stops a few seconds after the closing EOF line, when the port vanishes, or
on Ctrl-C, and writes into the output folder (default src/scratch/px41/,
which is gitignored):

    <stamp>[_label].raw         every byte received, unchanged
    <stamp>[_label].px41        the bytes from the PX41 line through the EOF
                                line, unchanged, for opening in the app
    <stamp>[_label].timing.tsv  one row per read: time, offset, length
    <stamp>[_label].report.txt  line endings, control characters, spacing,
                                header/EOF, timing gaps, and whether the dump
                                is valid (also printed)

Every dump is checked row by row and parsed with the app's parser, because
the link can lose bytes without warning (#87). --compare FILE also compares
its registers with another dump, e.g. one taken just before, to make sure
two dumps agree. The exit status is 0 if all is well, 2 if the dump is
invalid or incomplete, and 3 if it differs from --compare.

--repeat N takes N dumps in a row, to measure how often the link loses
bytes: choose COM, DUMP for each when asked. Each dump gets its own files
(the label ends in _01, _02, ...), and each is compared with --compare or,
without it, with the first valid dump of the series. A tally at the end,
also written to <stamp>[_label].tally.txt, counts the good and bad dumps.
The exit status is 0 only if every dump was good.

DTR and RTS are held low by default; --dtr and --rts set them high. On a
real PX-41CX no combination resets the calculator (#87).

Usage (from the repository root):

    dm41-venv/bin/python tools/px41_capture.py [--port PORT] [--label after_memory_lost]
    dm41-venv/bin/python tools/px41_capture.py --repeat 20 --label loss-xhci [--compare FILE]

The port is found by its USB ID, so --port is rarely needed. It is
/dev/cu.wchusbserial<location> on macOS, once WCH's CH34xVCPDriver is
approved under System Settings, General, Login Items & Extensions; and
/dev/ttyUSB0 or similar on Linux.
"""

import argparse
import datetime
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path

import serial
from serial.tools import list_ports

from px41_verify import check_dump, compare_dumps, describe_differences

BAUD = 115200
PX41_USB_ID = (0x1A86, 0x7522)  # WCH CH340 variant used by the PX-41CX
DEFAULT_OUT = Path(__file__).resolve().parent.parent / "src" / "scratch" / "px41"

# A line that is exactly "EOF" or "PX41", whatever line ending follows it
# (or none, if it is the last thing received).
EOF_LINE = re.compile(rb"(?:^|[\r\n])EOF(?:\r\n|\n|\r|\Z)")
PX41_LINE = re.compile(rb"(?:^|[\r\n])PX41(?:\r\n|\n|\r|\Z)")


def line_start(data, match):
    """Offset of the matched line's first character (skipping the newline)."""
    pos = match.start()
    return pos if data[pos : pos + 1] not in (b"\r", b"\n") else pos + 1


def find_port(explicit):
    """Return the port path if it exists now, else None."""
    if explicit:
        return explicit if os.path.exists(explicit) else None
    for p in list_ports.comports():
        if (p.vid, p.pid) == PX41_USB_ID:
            return p.device
    return None


def wait_for_port(explicit, timeout):
    port = find_port(explicit)
    if port:
        return port
    want = explicit or "a %04X:%04X device" % PX41_USB_ID
    print(f"Waiting for {want}. Plug the calculator in.", flush=True)
    deadline = None if timeout is None else time.monotonic() + timeout
    while True:
        port = find_port(explicit)
        if port:
            return port
        if deadline is not None and time.monotonic() > deadline:
            return None
        time.sleep(0.2)


def open_port(path, dtr, rts):
    ser = serial.Serial()
    ser.port = path
    ser.baudrate = BAUD
    ser.bytesize = serial.EIGHTBITS
    ser.parity = serial.PARITY_NONE
    ser.stopbits = serial.STOPBITS_ONE
    ser.xonxoff = False
    ser.rtscts = False
    ser.dsrdtr = False
    ser.timeout = 0.05
    # Set before open() so pyserial applies them as soon as the port opens.
    ser.dtr = dtr
    ser.rts = rts
    ser.open()
    return ser


def modem_lines(ser):
    try:
        return (
            f"CTS={int(ser.cts)} DSR={int(ser.dsr)} RI={int(ser.ri)} CD={int(ser.cd)}"
        )
    except (OSError, serial.SerialException) as exc:
        return f"(could not read modem lines: {exc})"


def capture(ser, idle_after_eof, max_seconds):
    """Read until EOF + idle, port loss, max_seconds or Ctrl-C.

    Returns (data, chunks, end_reason) where chunks is a list of
    (seconds_since_open, offset, length).
    """
    data = bytearray()
    chunks = []
    t_open = time.monotonic()
    eof_seen_at = None
    last_report = 0
    try:
        while True:
            now = time.monotonic()
            if max_seconds is not None and now - t_open > max_seconds:
                return bytes(data), chunks, f"stopped after --max-seconds {max_seconds}"
            if eof_seen_at is not None and now - eof_seen_at > idle_after_eof:
                if not chunks or now - (t_open + chunks[-1][0]) > idle_after_eof:
                    return bytes(data), chunks, "EOF line seen, then idle"
            try:
                chunk = ser.read(4096)
            except serial.SerialException as exc:
                return bytes(data), chunks, f"port lost: {exc}"
            if not chunk:
                continue
            chunks.append((time.monotonic() - t_open, len(data), len(chunk)))
            data += chunk
            if eof_seen_at is None and EOF_LINE.search(data):
                eof_seen_at = time.monotonic()
                print("\nEOF line received; waiting for anything after it...")
            if len(data) - last_report >= 256 or eof_seen_at:
                last_report = len(data)
                print(f"\r{len(data)} bytes", end="", flush=True)
    except KeyboardInterrupt:
        return bytes(data), chunks, "Ctrl-C"


def open_and_capture(explicit, wait, dtr, rts, idle_after_eof, max_seconds, ready):
    """Find and open the port, then capture, reopening it if it drops out early.

    The calculator leaves USB for a moment when its RUN/FLASH switch moves,
    and a VM can take the device; if that happens before any byte arrives,
    wait for the port to come back and open it again (#87). ready is printed
    each time the port is open.

    Returns (port, data, chunks, end_reason, lines_before, lines_after), with
    port None if it never appeared or could not be opened."""
    while True:
        port = wait_for_port(explicit, wait)
        if not port:
            print("The port did not appear.", file=sys.stderr)
            return None, b"", [], "port did not appear", "", ""
        try:
            ser = open_port(port, dtr, rts)
        except (OSError, serial.SerialException) as exc:
            print(f"Could not open {port}: {exc}", file=sys.stderr)
            return None, b"", [], f"could not open: {exc}", "", ""
        lines_before = modem_lines(ser)
        print(f"Port open: {port}. {ready}", flush=True)
        data, chunks, end_reason = capture(ser, idle_after_eof, max_seconds)
        lost = end_reason.startswith("port lost")
        lines_after = modem_lines(ser) if not lost else "(port gone)"
        try:
            ser.close()
        except (OSError, serial.SerialException):
            pass
        if not (lost and not data):
            return port, data, chunks, end_reason, lines_before, lines_after
        print(
            f"The port went away before anything arrived ({end_reason}): the "
            "switch was moved, or another program (a VM?) took the calculator.",
            flush=True,
        )
        time.sleep(1.0)  # let the old device node go before looking again


def split_lines(data):
    """Split on CRLF, LF or CR, keeping no endings."""
    return re.split(rb"\r\n|\n|\r", data)


def dump_slice(data):
    """Bytes from the PX41 line through the EOF line, or None."""
    start = PX41_LINE.search(data)
    if not start:
        return None
    begin = line_start(data, start)
    end = EOF_LINE.search(data, begin)
    if not end:
        return None
    return data[begin : end.end()]


def analyze(data, chunks, end_reason, port, dtr, rts, lines_before, lines_after):
    out = []
    w = out.append
    w(
        f"Port: {port}  {BAUD} 8N1  DTR={'high' if dtr else 'low'} RTS={'high' if rts else 'low'}"
    )
    w(f"Modem lines after open: {lines_before}")
    w(f"Modem lines at end:     {lines_after}")
    w(f"Ended: {end_reason}")
    w(f"Bytes received: {len(data)} in {len(chunks)} reads")
    if not data:
        return out

    crlf = data.count(b"\r\n")
    lf = data.count(b"\n") - crlf
    cr = data.count(b"\r") - crlf
    w(f"Line endings: CRLF={crlf}  bare LF={lf}  bare CR={cr}")

    ctrl = Counter(b for b in data if (b < 0x20 and b not in (0x0A, 0x0D)) or b == 0x7F)
    w(
        "Other control bytes: "
        + (", ".join(f"0x{b:02X} x{n}" for b, n in sorted(ctrl.items())) or "none")
    )
    high = sum(1 for b in data if b >= 0x80)
    w(f"Bytes >= 0x80: {high}")

    hdr = PX41_LINE.search(data)
    if hdr:
        pos = line_start(data, hdr)
        w(
            f"PX41 header line at byte {pos} ({pos} bytes before it: {data[:pos][:60]!r})"
        )
    else:
        w("PX41 header line: not found")
    eof = EOF_LINE.search(data)
    if eof:
        after = data[eof.end() :]
        w(
            f"EOF line ends at byte {eof.end()}; {len(after)} bytes after it: {after[:60]!r}"
        )
    else:
        w("EOF line: not found")

    lines = split_lines(data)
    w(f"Lines: {len(lines)} (empty: {sum(1 for x in lines if not x)})")
    w(f"First line: {lines[0][:80]!r}")
    last = next((x for x in reversed(lines) if x), b"")
    w(f"Last non-empty line: {last[:80]!r}")
    trailing = [i for i, x in enumerate(lines) if x.endswith(b" ")]
    w(
        f"Lines with trailing spaces: {len(trailing)}"
        + (
            f" (first at line {trailing[0] + 1}: {lines[trailing[0]][-20:]!r})"
            if trailing
            else ""
        )
    )
    tabs = sum(x.count(b"\t") for x in lines)
    w(f"Tabs: {tabs}")
    runs = Counter(len(m) for x in lines for m in re.findall(rb"(?<=\S) +(?=\S)", x))
    w(
        "Space runs between fields: "
        + (", ".join(f"{k} space(s) x{n}" for k, n in sorted(runs.items())) or "none")
    )

    first_t, last_t = chunks[0][0], chunks[-1][0]
    w(f"First byte {first_t:.3f} s after open; last byte {last_t:.3f} s after open")
    span = last_t - first_t
    if span > 0:
        w(
            f"Transfer: {span:.3f} s, {len(data) * 10 / span:.0f} baud effective (line rate {BAUD})"
        )
    gaps = sorted(
        (
            (chunks[i][0] - chunks[i - 1][0], chunks[i][1])
            for i in range(1, len(chunks))
        ),
        reverse=True,
    )[:5]
    if gaps:
        w("Longest gaps between reads:")
        for gap, offset in gaps:
            line_no = data[:offset].count(b"\n") + 1
            w(f"  {gap * 1000:8.1f} ms before byte {offset} (around line {line_no})")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument(
        "--port", help="serial port path (default: find %04X:%04X)" % PX41_USB_ID
    )
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output folder")
    ap.add_argument(
        "--label", default="", help="added to the file names, e.g. after_memory_lost"
    )
    ap.add_argument(
        "--wait",
        type=float,
        default=None,
        help="give up if the port has not appeared after this many seconds",
    )
    ap.add_argument(
        "--idle",
        type=float,
        default=3.0,
        help="seconds of quiet after EOF before stopping (default 3)",
    )
    ap.add_argument(
        "--max-seconds",
        type=float,
        default=None,
        help="stop after this long whatever arrives",
    )
    ap.add_argument(
        "--compare",
        type=Path,
        help="another dump whose registers this one must match",
    )
    ap.add_argument(
        "--repeat",
        type=int,
        default=1,
        help="take this many dumps in a row and tally how many were good",
    )
    ap.add_argument("--dtr", choices=("low", "high"), default="low")
    ap.add_argument("--rts", choices=("low", "high"), default="low")
    args = ap.parse_args(argv)
    if args.repeat < 1:
        ap.error("--repeat must be at least 1")

    reference = None
    if args.compare:
        reference = check_dump(args.compare.read_bytes())
        if not reference.ok:
            print(f"{args.compare} is not a valid dump itself:", file=sys.stderr)
            print(reference.summary(), file=sys.stderr)
            return 2

    if args.repeat == 1:
        status, _ = capture_one(args, reference, args.compare, args.label)
        return 1 if status is None else status
    return capture_series(args, reference)


# What each status means in a tally; 1 is "nothing usable arrived".
OUTCOMES = {
    0: "good",
    1: "nothing received",
    2: "invalid or incomplete (bytes lost)",
    3: "valid, but registers differ",
}


def capture_series(args, reference):
    """Take --repeat dumps; print and write a tally. Returns the exit status."""
    reference_path = args.compare
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    results = []
    for number in range(1, args.repeat + 1):
        print(f"\n===== Dump {number} of {args.repeat} =====")
        label = f"{args.label}_{number:02d}" if args.label else f"{number:02d}"
        status, check = capture_one(args, reference, reference_path, label)
        if status is None:  # Ctrl-C or the port did not come back
            print("Series stopped.")
            break
        results.append(status)
        if reference is None and check is not None and check.ok:
            reference, reference_path = check, f"dump {number} of this series"
            print(f"Dump {number} is the reference for the rest of the series.")
        good = results.count(0)
        print(f"So far: {good} of {len(results)} good.")
    tally = [
        f"Series of {args.repeat} dumps"
        + (f" ({args.label})" if args.label else "")
        + f", {len(results)} taken, compared with "
        + (str(args.compare) if args.compare else "the first valid dump"),
    ]
    for code, meaning in OUTCOMES.items():
        tally.append(f"  {results.count(code):3}  {meaning}")
    if results:
        bad = [i for i, code in enumerate(results, 1) if code != 0]
        tally.append("  bad dumps: " + (", ".join(map(str, bad)) if bad else "none"))
    print("\n" + "\n".join(tally))
    if results:
        args.out.mkdir(parents=True, exist_ok=True)
        name = stamp + (f"_{args.label}" if args.label else "") + ".tally.txt"
        (args.out / name).write_text("\n".join(tally) + "\n")
        print(f"Wrote {args.out / name}")
    all_good = results and len(results) == args.repeat and set(results) == {0}
    return 0 if all_good else 2


def capture_one(args, reference, reference_path, label):
    """Wait for, capture, check and save one dump.

    Returns (status, check): the exit status for this dump (None if stopped
    by Ctrl-C or the port never appeared) and its DumpCheck (or None)."""
    dtr, rts = args.dtr == "high", args.rts == "high"
    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    port, data, chunks, end_reason, lines_before, lines_after = open_and_capture(
        args.port,
        args.wait,
        dtr,
        rts,
        args.idle,
        args.max_seconds,
        "Choose COM, DUMP on the calculator (Ctrl-C to stop).",
    )
    if not port:
        return None, None
    print()

    report = analyze(
        data, chunks, end_reason, port, dtr, rts, lines_before, lines_after
    )
    status, check_lines = verify(data, reference, reference_path)
    report += check_lines
    if args.repeat == 1:
        print("\n".join(report))
    else:
        print("\n".join(line for line in check_lines if line))
    if not data:
        print("Nothing received; no files written.")
        return (None if end_reason == "Ctrl-C" else 1), None
    if end_reason == "Ctrl-C" and status != 0:
        print("Stopped with Ctrl-C before a complete dump arrived.")

    args.out.mkdir(parents=True, exist_ok=True)
    base = stamp + (f"_{label}" if label else "")

    def path(ext):
        return args.out / f"{base}{ext}"

    path(".raw").write_bytes(data)
    timing = "seconds_since_open\toffset\tlength\n" + "".join(
        f"{t:.6f}\t{off}\t{n}\n" for t, off, n in chunks
    )
    path(".timing.tsv").write_text(timing)
    path(".report.txt").write_text("\n".join(report) + "\n")
    written = [path(".raw"), path(".timing.tsv"), path(".report.txt")]
    dump = dump_slice(data)
    check = None
    if dump is not None:
        path(".px41").write_bytes(dump)
        written.append(path(".px41"))
        check = check_dump(dump)
    if args.repeat == 1:
        print("Wrote:")
        for p in written:
            print(f"  {p}")
    else:
        print(f"Wrote {base}.*")
    if end_reason == "Ctrl-C" and status != 0:
        return None, check
    return status, check


def verify(data, reference=None, reference_path=None):
    """Check a captured dump; returns (exit status, report lines)."""
    dump = dump_slice(data)
    if dump is None:
        return 2, ["", "DUMP IS INCOMPLETE: no PX41 ... EOF in what arrived."]
    check = check_dump(dump)
    lines = ["", check.summary()]
    if not check.ok:
        return 2, lines
    if reference is None:
        return 0, lines
    differences = compare_dumps(reference.memory, check.memory)
    lines.append(f"Compared with {reference_path}:")
    lines += ["  " + line for line in describe_differences(differences)]
    return (3 if differences else 0), lines


if __name__ == "__main__":
    sys.exit(main())
