"""A child process's output bytes.

Tools on Windows end lines with CRLF; this code reads lines with LF. Two kinds of child decode differently:

* a child that promises UTF-8 (git, our Python programs, the claude and codex CLIs): :func:`decode_child_output`
  decodes UTF-8 strictly;
* the operating system's own tools (ps, sysctl, launchctl, security, tasklist, schtasks, powershell): they write in
  the platform's output encoding, :func:`platform_tool_encoding`, and :func:`decode_platform_tool_output` decodes it
  strictly.

Both normalise CRLF and CR to LF. Bytes that do not decode raise :class:`UnicodeDecodeError`, for the caller to answer
as its own failure — nothing is replaced silently.
"""

from __future__ import annotations

import codecs
import locale
import logging
import sys

logger = logging.getLogger(__name__)

ENCODING = "utf-8"
# How many bytes either side of an undecodable byte a decoding failure shows, so the reader sees where it broke.
UNDECODABLE_CONTEXT_BYTES = 16


def decode_child_output(data: bytes) -> str:
    """*data* as UTF-8 strict with CRLF and CR read as LF."""
    return normalise_line_endings(data.decode(ENCODING))


def platform_tool_encoding() -> str:
    """The encoding the operating system's own tools write.

    On Windows the console output code page, when this process has a console and Python knows that code page;
    otherwise, and on other platforms, the locale's preferred encoding.
    """
    if sys.platform == "win32":
        import ctypes

        page = ctypes.windll.kernel32.GetConsoleOutputCP()
        if page:
            name = f"cp{page}"
            try:
                codecs.lookup(name)
            except LookupError:
                logger.debug("console output code page unknown to Python — code_page=%s why=locale_encoding", page)
            else:
                return name
    return locale.getpreferredencoding(False)


def decode_platform_tool_output(data: bytes) -> str:
    """*data* in :func:`platform_tool_encoding`, strict, with CRLF and CR read as LF."""
    return normalise_line_endings(data.decode(platform_tool_encoding()))


def normalise_line_endings(text: str) -> str:
    """CRLF and lone CR as LF."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


__all__ = ["UNDECODABLE_CONTEXT_BYTES", "decode_child_output", "decode_platform_tool_output", "normalise_line_endings", "platform_tool_encoding"]
