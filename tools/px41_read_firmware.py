"""Read a PX-41CX's firmware back, checked against a second read (#87, 7.5).

prog.py does not verify a read, and reads over this link sometimes lose bytes
without any error (one of three in 7.5, two of three after the 7.6 flash). A
lost byte leaves the image short, so a read with fewer than 128 KB is
rejected at once. Otherwise the script reads again (up to --max-reads, 3 by
default) until two reads agree exactly, and keeps that image.

With --expect FILE (e.g. the image just flashed), one read that matches FILE
exactly is enough. If two reads agree with each other but not with FILE, the
flash really holds something else: the script says so and exits with 3.

EVERY prog.py command resets the calculator: it clears the HP-41 memory and
sets the clock to 2021-03-05 01:00. Dump the memory first
(tools/px41_capture.py), and afterwards send it back with
tools/px41_send.py --verify and set the time and date again. Extra reads
cost nothing more, as the memory is already cleared after the first.

This script only reads: it never writes flash and never passes --fuses
(prog.py would write the fuses on any action given that option).

Put the calculator's switch on FLASH first. It writes into the output folder
(default src/scratch/px41/firmware/readback/, gitignored):

    <stamp>[_label].hex          the checked image (only if verified)
    <stamp>[_label].readN.hex    each read, as prog.py wrote it
    <stamp>[_label].report.txt   the commands, prog.py's output, the result

Usage (from the repository root):

    dm41-venv/bin/python tools/px41_read_firmware.py [--label installed]
        [--expect src/scratch/px41/firmware/edits/info_lines.hex]
        [--max-reads 5] [--read-chunk 64]
"""

import argparse
import datetime
import hashlib
import shutil
import subprocess
import sys
from pathlib import Path

from px41_capture import BAUD, find_port
from px41_verify import compare_images, read_hex

REPO = Path(__file__).resolve().parent.parent
FIRMWARE = REPO / "src" / "scratch" / "px41" / "firmware"
DEFAULT_PROG = FIRMWARE / "dxcore" / "megaavr" / "tools" / "prog.py"
DEFAULT_PYTHON = FIRMWARE / "util-venv" / "bin" / "python"
DEFAULT_OUT = FIRMWARE / "readback"
FLASH_SIZE = 0x20000  # AVR128DA: 128 KB


def read_command(python, prog, port, baud, device, path, read_chunk=0):
    """The prog.py command that reads flash into path. Never with --fuses."""
    command = [str(python), "-I", str(prog), "-t", "uart", "-u", port]
    command += ["-b", str(baud), "-d", device, "-a", "read", "-f", str(path)]
    if read_chunk > 0:
        command += ["-rc", str(read_chunk)]
    assert not any(arg.startswith("--fuses") for arg in command)
    return command


def run_read(command, log):
    """Run one read; returns (ok, output). Output is also printed as it comes."""
    log.append("$ " + " ".join(command))
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        cwd=Path(command[2]).parent,
    )
    output = []
    for line in process.stdout:
        print("  " + line, end="", flush=True)
        output.append(line)
    process.wait()
    log += [line.rstrip("\n") for line in output]
    log.append(f"(exit status {process.returncode})")
    return process.returncode == 0, "".join(output)


def load_read(path, ok, number, log):
    """The image prog.py wrote, or None if the read failed, is invalid or short."""
    if not ok or not path.exists():
        log.append(f"read {number}: FAILED")
        return None
    try:
        image = read_hex(path)
    except ValueError as exc:
        log.append(f"read {number}: INVALID: {exc}")
        return None
    if len(image) != FLASH_SIZE or max(image) != FLASH_SIZE - 1:
        log.append(
            f"read {number}: SHORT: {len(image)} of {FLASH_SIZE} bytes, "
            "so bytes were lost in transfer"
        )
        print(f"Read {number} is short ({len(image)} bytes): bytes were lost.")
        return None
    log.append(f"read {number}: {len(image)} bytes, MD5 {md5(path)}")
    return image


def md5(path):
    return hashlib.md5(Path(path).read_bytes()).hexdigest()


def pick_agreeing(images):
    """Index of an image that another read agrees with exactly, or None."""
    for i, a in enumerate(images):
        for b in images[i + 1 :]:
            if a is not None and b is not None and not compare_images(a, b):
                return i
    return None


def describe_mismatch(a, b):
    differ = compare_images(a, b)
    first, last = differ[0], differ[-1]
    return f"{len(differ)} bytes differ, from {first:#07x} to {last:#07x}"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", help="serial port path (default: find the calculator)")
    ap.add_argument(
        "--device", default="avr128da32", help="prog.py -d (default %(default)s)"
    )
    ap.add_argument("--baud", type=int, default=BAUD, help="UPDI baud rate")
    ap.add_argument("--prog", type=Path, default=DEFAULT_PROG, help="DxCore's prog.py")
    ap.add_argument(
        "--python",
        type=Path,
        default=DEFAULT_PYTHON if DEFAULT_PYTHON.exists() else Path(sys.executable),
        help="the Python to run prog.py with",
    )
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output folder")
    ap.add_argument("--label", default="", help="added to the file names")
    ap.add_argument(
        "--yes", action="store_true", help="start on Enter, without typing READ"
    )
    ap.add_argument(
        "--expect",
        type=Path,
        help="the image the flash should hold; one exact match verifies it",
    )
    ap.add_argument(
        "--max-reads", type=int, default=3, help="give up after this many reads"
    )
    ap.add_argument(
        "--read-chunk",
        type=int,
        default=0,
        help="prog.py -rc: bytes per read request (slower; may help a bad link)",
    )
    args = ap.parse_args(argv)

    # Absolute, as prog.py runs from its own folder. Not resolve(): a venv's
    # python is a symlink, and following it would leave the venv.
    args.python, args.prog = args.python.absolute(), args.prog.absolute()
    if not args.python.exists():
        print(f"Python not found: {args.python}", file=sys.stderr)
        return 1
    if not args.prog.exists():
        print(f"prog.py not found: {args.prog}", file=sys.stderr)
        return 1
    expected = None
    if args.expect:
        try:
            expected = read_hex(args.expect)
        except (OSError, ValueError) as exc:
            print(f"Cannot use --expect: {exc}", file=sys.stderr)
            return 1
    port = find_port(args.port)
    if not port:
        print("The calculator's port is not there. Plug it in.", file=sys.stderr)
        return 1

    print(f"About to read the firmware of the {args.device} on {port}.")
    print("THIS CLEARS THE CALCULATOR'S MEMORY AND RESETS ITS CLOCK.")
    print("Dump the memory first with tools/px41_capture.py if you want it back.")
    prompt = "Put the switch on FLASH, then "
    try:
        if args.yes:
            input(prompt + "press Enter: ")
        elif input(prompt + "type READ and press Enter: ").strip().upper() != "READ":
            print("Not read.")
            return 1
    except (KeyboardInterrupt, EOFError):
        print("\nNot read.")
        return 1

    args.out.mkdir(parents=True, exist_ok=True)
    base = datetime.datetime.now().strftime("%Y-%m-%d_%H%M%S")
    base += f"_{args.label}" if args.label else ""
    log = [f"Firmware read of {args.device} on {port} at {args.baud} baud", ""]
    paths, images = [], []
    status, result = 2, []
    for number in range(1, args.max_reads + 1):
        path = args.out / f"{base}.read{number}.hex"
        print(f"Read {number} (of at most {args.max_reads}):", flush=True)
        command = read_command(
            args.python, args.prog, port, args.baud, args.device, path, args.read_chunk
        )
        ok, _ = run_read(command, log)
        image = load_read(path, ok, number, log)
        paths.append(path)
        images.append(image)
        if not ok and number == 1:
            result = ["The first read failed; not trying again."]
            break
        if image is None:
            continue
        keep = args.out / f"{base}.hex"
        if expected is not None and not compare_images(expected, image, FLASH_SIZE):
            shutil.copyfile(path, keep)
            result = [
                f"VERIFIED: read {number} matches {args.expect} exactly.",
                f"Kept {keep}",
                f"MD5 {md5(keep)}",
            ]
            status = 0
            break
        agreed = pick_agreeing(images)
        if agreed is None:
            continue
        shutil.copyfile(paths[agreed], keep)
        if expected is None:
            result = [f"VERIFIED: two reads agree. Kept {keep}", f"MD5 {md5(keep)}"]
            status = 0
        else:
            result = [
                f"THE FLASH DOES NOT HOLD {args.expect}: two reads agree with each",
                "other but not with it: " + describe_mismatch(expected, images[agreed]),
                f"Kept what it holds: {keep}",
            ]
            status = 3
        break
    else:
        result = [f"NOT VERIFIED after {args.max_reads} reads; no image kept."]
        result.append("Try again, perhaps with --read-chunk 64 or --max-reads 5.")

    result += [
        "",
        "The calculator's memory is now cleared and its clock reset:",
        "put the switch on RUN, send the dump back with px41_send.py --verify,",
        "and set the time and date (SETIME, SETDATE).",
    ]
    report = args.out / f"{base}.report.txt"
    report.write_text("\n".join(log + [""] + result) + "\n")
    print()
    print("\n".join(result))
    print(f"Report: {report}")
    return status


if __name__ == "__main__":
    sys.exit(main())
