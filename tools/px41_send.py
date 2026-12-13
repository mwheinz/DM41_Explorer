"""Send a state to a PX-41CX's COM LOAD and record what happens (#87, step 7.4).

LOAD replaces the calculator's whole memory, so capture a dump first
(tools/px41_capture.py) to restore from.

The script shows what it is about to send. Put the switch on RUN, choose COM,
LOAD on the calculator, then type SEND and press Enter; only then does it find
the calculator's USB-serial port and open it at 115200 8N1, because moving the
switch takes the calculator off USB for a moment. The file goes out one line
at a time with a pause after each line (0.1 s by default, the figure Martin
Krischik's Send.py uses), and optionally a pause after each byte. Anything
the calculator sends back, during the transfer or for a few seconds after
it, is recorded.

Options change what is sent, to test what LOAD accepts; the file on disk is
never changed:

    --endings lf|crlf|cr   line endings (default: keep the file's own)
    --no-eof               leave out the EOF line
    --two-spaces           two spaces between registers, as a DM41 writes
    --no-trailing-spaces   strip trailing spaces from every line
    --leading-blank        start with an empty line, as the calculator does

It writes into the output folder (default src/scratch/px41/, gitignored):

    <stamp>[_label].sent        every byte sent, in order
    <stamp>[_label].received    every byte received (only if there were any)
    <stamp>[_label].timing.tsv  when each line was written and each read came
    <stamp>[_label].report.txt  what was sent and received (also printed)

LOAD checks nothing and answers OK even when a line arrived damaged (#87,
7.4), so --verify checks the load: the file is checked before sending, and
afterwards the script asks for COM, DUMP, captures it into the same folder
(<stamp>[_label].verify.raw/.px41) and compares its registers with what was
sent. The CPU's special registers (A, B, C, M, N, G, S) are not compared,
as LOAD does not set them all. The exit status is 0 if the load is verified
(or not checked), 2 if a file or the verifying dump is invalid, and 3 if
the calculator's registers differ from what was sent: send again.

Without --verify, check the calculator, then capture a dump and compare it
with what was sent.

Usage (from the repository root):

    dm41-venv/bin/python tools/px41_send.py FILE --verify [--label restore]
"""

import argparse
import datetime
import re
import sys
import time
from pathlib import Path

import serial

from px41_capture import (
    BAUD,
    DEFAULT_OUT,
    open_and_capture,
    dump_slice,
    modem_lines,
    open_port,
    split_lines,
    wait_for_port,
)
from px41_verify import check_dump, compare_dumps, describe_differences

ENDINGS = {"lf": b"\n", "crlf": b"\r\n", "cr": b"\r"}
# A register row: an address, then registers, separated by spaces.
REGISTER_ROW = re.compile(rb"^[0-9a-fA-F]+( +[0-9a-fA-F]{14})+ *$")


def file_ending(data):
    """The first line ending in data, or LF if it has none."""
    match = re.search(rb"\r\n|\n|\r", data)
    return match.group(0) if match else b"\n"


def prepare(
    data,
    endings=None,
    no_eof=False,
    two_spaces=False,
    no_trailing_spaces=False,
    leading_blank=False,
):
    """The lines to send, each with its line ending, after the options."""
    ending = ENDINGS[endings] if endings else file_ending(data)
    lines = split_lines(data)
    if lines and lines[-1] == b"":
        lines.pop()  # the file's final line ending, not an empty line
    out = []
    for line in lines:
        if no_eof and line.strip() == b"EOF":
            continue
        if two_spaces and REGISTER_ROW.match(line):
            line = re.sub(rb"(?<=\S) (?=\S)", b"  ", line)
        if no_trailing_spaces:
            line = line.rstrip(b" ")
        out.append(line)
    if leading_blank:
        out.insert(0, b"")
    return [line + ending for line in out]


def describe(lines, line_pause, byte_pause):
    total = sum(len(line) for line in lines)
    endings = {repr(line[len(line.rstrip(b"\r\n")) :]) for line in lines}
    seconds = total * 10 / BAUD + len(lines) * line_pause + total * byte_pause
    return [
        f"Lines: {len(lines)}  bytes: {total}  endings: {', '.join(sorted(endings))}",
        f"First line: {lines[0][:60]!r}" if lines else "First line: (none)",
        f"Last line:  {lines[-1][:60]!r}" if lines else "Last line: (none)",
        f"Pause after each line: {line_pause} s, after each byte: {byte_pause} s",
        f"Expected time: about {seconds:.1f} s",
    ]


def drain(ser, received, reads, t0):
    """Read whatever is waiting, without blocking."""
    waiting = ser.in_waiting
    if waiting:
        chunk = ser.read(waiting)
        if chunk:
            reads.append((time.monotonic() - t0, len(received), len(chunk)))
            received += chunk


def send(ser, lines, line_pause, byte_pause, listen):
    """Send the lines, then listen. Returns (written, received, reads, end)."""
    received = bytearray()
    reads = []  # (seconds, offset, length)
    written = []  # (seconds after the line was written, line number, bytes)
    t0 = time.monotonic()
    try:
        for number, line in enumerate(lines, 1):
            if byte_pause:
                for i in range(len(line)):
                    ser.write(line[i : i + 1])
                    ser.flush()
                    time.sleep(byte_pause)
            else:
                ser.write(line)
                ser.flush()  # wait until it has left the host
            written.append((time.monotonic() - t0, number, len(line)))
            print(f"\rSent line {number}/{len(lines)}", end="", flush=True)
            deadline = time.monotonic() + line_pause
            while True:
                drain(ser, received, reads, t0)
                if time.monotonic() >= deadline:
                    break
                time.sleep(min(0.01, line_pause))
        print()
        deadline = time.monotonic() + listen
        while time.monotonic() < deadline:
            drain(ser, received, reads, t0)
            time.sleep(0.02)
        end = f"sent everything, then listened {listen} s"
    except (serial.SerialException, OSError) as exc:
        end = f"port lost after {len(written)} of {len(lines)} lines: {exc}"
    except KeyboardInterrupt:
        end = f"Ctrl-C after {len(written)} of {len(lines)} lines"
    return written, bytes(received), reads, end


def report(
    path,
    options,
    lines,
    written,
    received,
    reads,
    end,
    port,
    before,
    after,
    line_pause,
    byte_pause,
):
    out = [f"File: {path}"]
    out.append("Options: " + (", ".join(options) or "none (sent as the file is)"))
    out += describe(lines, line_pause, byte_pause)
    out.append(f"Port: {port}  {BAUD} 8N1")
    out.append(f"Modem lines after open: {before}")
    out.append(f"Modem lines at end:     {after}")
    out.append(f"Ended: {end}")
    if written:
        out.append(
            f"Lines written: {len(written)}, the last {written[-1][0]:.3f} s"
            " after the first write began"
        )
    out.append(f"Bytes received: {len(received)} in {len(reads)} reads")
    if received:
        first_t = reads[0][0]
        during = sum(n for t, _, n in reads if written and t <= written[-1][0])
        out.append(f"First byte received {first_t:.3f} s after sending began")
        out.append(f"Received while sending: {during}; after: {len(received) - during}")
        out.append(f"Received (start): {received[:200]!r}")
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("file", type=Path, help="the state to send (.px41 or .dm41)")
    ap.add_argument("--port", help="serial port path (default: find the calculator)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output folder")
    ap.add_argument(
        "--label", default="", help="added to the file names, e.g. baseline"
    )
    ap.add_argument(
        "--line-pause",
        type=float,
        default=0.1,
        help="seconds to wait after each line (default 0.1)",
    )
    ap.add_argument(
        "--byte-pause",
        type=float,
        default=0.0,
        help="seconds to wait after each byte (default 0)",
    )
    ap.add_argument(
        "--listen",
        type=float,
        default=5.0,
        help="seconds to keep listening after the last line (default 5)",
    )
    ap.add_argument("--endings", choices=sorted(ENDINGS), help="line endings to send")
    ap.add_argument("--no-eof", action="store_true", help="leave out the EOF line")
    ap.add_argument(
        "--two-spaces", action="store_true", help="two spaces between registers"
    )
    ap.add_argument(
        "--no-trailing-spaces", action="store_true", help="strip trailing spaces"
    )
    ap.add_argument(
        "--leading-blank", action="store_true", help="start with an empty line"
    )
    ap.add_argument(
        "--wait",
        type=float,
        default=None,
        help="give up if the port has not appeared after this many seconds",
    )
    ap.add_argument(
        "--yes", action="store_true", help="start on Enter, without typing SEND"
    )
    ap.add_argument(
        "--verify",
        action="store_true",
        help="afterwards, capture a DUMP and compare it with what was sent",
    )
    args = ap.parse_args(argv)

    data = args.file.read_bytes()
    if not data.lstrip(b"\r\n").startswith((b"PX41", b"DM41")):
        print("Warning: the file does not start with a PX41 or DM41 line.")
    options = [
        name
        for name, on in (
            (f"--endings {args.endings}", args.endings),
            ("--no-eof", args.no_eof),
            ("--two-spaces", args.two_spaces),
            ("--no-trailing-spaces", args.no_trailing_spaces),
            ("--leading-blank", args.leading_blank),
        )
        if on
    ]
    lines = prepare(
        data,
        endings=args.endings,
        no_eof=args.no_eof,
        two_spaces=args.two_spaces,
        no_trailing_spaces=args.no_trailing_spaces,
        leading_blank=args.leading_blank,
    )
    if not lines:
        print("Nothing to send.", file=sys.stderr)
        return 1
    expected = None
    if args.verify:
        expected = check_dump(b"".join(lines))
        if not expected.ok:
            print("Not sending: the file is not a valid PX-41CX dump.", file=sys.stderr)
            print(expected.summary(), file=sys.stderr)
            return 2
    print(
        f"About to send {args.file}" + (f" ({', '.join(options)})" if options else "")
    )
    print("\n".join(describe(lines, args.line_pause, args.byte_pause)))

    # Ask before opening the port: moving the switch off FLASH takes the
    # calculator off USB for a moment, which would close a port opened
    # earlier (#87).
    print("LOAD replaces the calculator's memory; have a dump to restore from.")
    prompt = "Put the switch on RUN, choose COM, LOAD on the calculator, then "
    try:
        if args.yes:
            input(prompt + "press Enter: ")
        elif input(prompt + "type SEND and press Enter: ").strip().upper() != "SEND":
            print("Not sent.")
            return 1
    except (KeyboardInterrupt, EOFError):
        print("\nNot sent.")
        return 1
    port = wait_for_port(args.port, args.wait)
    if not port:
        print("The port did not appear.", file=sys.stderr)
        return 1
    try:
        ser = open_port(port, dtr=False, rts=False)
    except (OSError, serial.SerialException) as exc:
        print(f"Could not open {port}: {exc}", file=sys.stderr)
        return 1
    before = modem_lines(ser)
    print(f"Port open: {port}.")
    try:
        ser.reset_input_buffer()  # anything from before LOAD is not a reply
    except (OSError, serial.SerialException) as exc:
        print(f"Not sent: lost {port} ({exc}). Run this again.", file=sys.stderr)
        return 1

    stamp = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    written, received, reads, end = send(
        ser, lines, args.line_pause, args.byte_pause, args.listen
    )
    after = modem_lines(ser) if not end.startswith("port lost") else "(port gone)"
    try:
        ser.close()
    except (OSError, serial.SerialException):
        pass

    text = report(
        args.file,
        options,
        lines,
        written,
        received,
        reads,
        end,
        port,
        before,
        after,
        args.line_pause,
        args.byte_pause,
    )
    print("\n".join(text))

    args.out.mkdir(parents=True, exist_ok=True)
    base = stamp + "_send" + (f"_{args.label}" if args.label else "")

    def path(ext):
        return args.out / f"{base}{ext}"

    sent = b"".join(lines[: len(written)])
    path(".sent").write_bytes(sent)
    written_paths = [path(".sent")]
    if received:
        path(".received").write_bytes(received)
        written_paths.append(path(".received"))
    rows = ["event\tseconds\tline_or_offset\tlength"]
    rows += [f"write\t{t:.6f}\t{n}\t{size}" for t, n, size in written]
    rows += [f"read\t{t:.6f}\t{off}\t{size}" for t, off, size in reads]
    path(".timing.tsv").write_text("\n".join(rows) + "\n")
    path(".report.txt").write_text("\n".join(text) + "\n")
    written_paths += [path(".timing.tsv"), path(".report.txt")]
    print("Wrote:")
    for p in written_paths:
        print(f"  {p}")
    if not args.verify:
        print("Now note what the calculator shows, then capture a dump to compare.")
        return 0
    if end.startswith("port lost"):
        print("Cannot verify: the port was lost during the load.", file=sys.stderr)
        return 2
    if received.strip() != b"OK":
        print(f"Warning: the calculator answered {received!r}, not OK.")
    return verify_load(args.port, args.wait, expected, args.out, base)


def verify_load(explicit, wait, expected, out, base):
    """Capture a DUMP and compare it with what was sent; returns the exit status."""
    print()
    port, data, _chunks, end, _before, _after = open_and_capture(
        explicit,
        wait,
        dtr=False,
        rts=False,
        idle_after_eof=3.0,
        max_seconds=None,
        ready="To verify, choose COM, DUMP on the calculator (Ctrl-C to stop).",
    )
    if not port:
        print("Cannot verify: the port is gone.", file=sys.stderr)
        return 2
    print()
    if data:
        out.joinpath(f"{base}.verify.raw").write_bytes(data)
    dump = dump_slice(data)
    if dump is None:
        print(f"NOT VERIFIED: no complete dump arrived ({end}).")
        return 2
    out.joinpath(f"{base}.verify.px41").write_bytes(dump)
    check = check_dump(dump)
    if not check.ok:
        print("NOT VERIFIED: the verifying dump itself is damaged; dump again with")
        print("tools/px41_capture.py --compare <the file you sent>.")
        print(check.summary())
        return 2
    differences = compare_dumps(expected.memory, check.memory)
    lines = describe_differences(differences)
    with out.joinpath(f"{base}.report.txt").open("a") as report_file:
        report_file.write("\nVerification dump:\n" + "\n".join(lines) + "\n")
    if differences:
        print("LOAD FAILED VERIFICATION: the calculator does not hold what was sent.")
        print("\n".join(lines))
        print("Send the file again.")
        return 3
    print(
        f"Load verified: all {check.register_rows} register rows match what was sent."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
