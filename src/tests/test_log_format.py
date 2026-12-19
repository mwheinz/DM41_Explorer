"""Tests for the log file's line format (gui/common/log_format.py, #114):
control characters a library logs, like the NUL that ends pymcuprog's SIB
string, are escaped so the log stays a text file."""

import logging
import sys

from gui.common.log_format import LogFormatter, escape_controls


def _record(msg, *args, exc_info=None):
    return logging.LogRecord(
        "pymcuprog.serialupdi.application",
        logging.INFO,
        __file__,
        1,
        msg,
        args,
        exc_info,
    )


def test_escape_controls_escapes_nul_and_other_controls():
    assert escape_controls("SIB: 'AVR\x00'") == "SIB: 'AVR\\x00'"
    assert escape_controls("a\x01b\x1bc\x7fd\re") == "a\\x01b\\x1bc\\x7fd\\x0de"


def test_escape_controls_keeps_tab_newline_and_non_ascii():
    text = "one\ttwo\nthree — 0.960 \u2191"
    assert escape_controls(text) == text


def test_formatter_escapes_a_nul_in_the_arguments():
    line = LogFormatter().format(_record("SIB: %r", "    AVR P:2D:1-3M2\x00"))
    assert "\x00" not in line
    # %r already wrote the NUL as \x00; a str argument shows it the same.
    assert line.endswith("SIB: '    AVR P:2D:1-3M2\\x00'")
    line = LogFormatter().format(_record("SIB: %s", "AVR\x00"))
    assert line.endswith("SIB: AVR\\x00")


def test_formatter_keeps_traceback_lines_but_escapes_their_controls():
    try:
        raise ValueError("bad\x00byte")
    except ValueError:
        exc_info = sys.exc_info()
    line = LogFormatter().format(_record("failed", exc_info=exc_info))
    assert "\x00" not in line
    assert "\nTraceback (most recent call last):\n" in line
    assert line.endswith("ValueError: bad\\x00byte")


def test_formatter_has_the_log_files_layout():
    line = LogFormatter().format(_record("hello"))
    assert line.endswith(" [INFO] pymcuprog.serialupdi.application: hello")


def test_a_file_handler_with_it_writes_no_nul(tmp_path):
    path = tmp_path / "px41_explorer.log"
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(LogFormatter())
    log = logging.getLogger("tests.log_format")
    log.propagate = False
    log.addHandler(handler)
    try:
        log.warning("Extra info: '(A8.KV001.0)\x00'")
    finally:
        log.removeHandler(handler)
        handler.close()
    data = path.read_bytes()
    assert b"\x00" not in data
    assert b"Extra info: '(A8.KV001.0)\\x00'" in data
