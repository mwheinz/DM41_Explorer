"""
The log file's line format (GitHub issue #114). No Tk, so it can be tested
without a display.

Some libraries log text holding control characters: pymcuprog's UPDI log
lines, for one, end the chip's SIB string with a NUL byte. Written as they
are, they make the log a binary file to `grep` and to some editors. So
every control character but tab and newline (which tracebacks and
multi-line messages need) is written as an escape such as `\\x00`.
"""

import logging
import re

LOG_FORMAT = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"

# C0 controls and DEL, less tab (\x09) and newline (\x0a).
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def escape_controls(text: str) -> str:
    """`text` with each control character but tab and newline written as
    `\\xNN`."""
    return _CONTROL.sub(lambda m: f"\\x{ord(m.group()):02x}", text)


class LogFormatter(logging.Formatter):
    """A Formatter that escapes control characters in the whole line: the
    message, its arguments and any traceback."""

    def __init__(self, fmt: str = LOG_FORMAT, *args, **kwargs):
        super().__init__(fmt, *args, **kwargs)

    def format(self, record: logging.LogRecord) -> str:
        return escape_controls(super().format(record))
