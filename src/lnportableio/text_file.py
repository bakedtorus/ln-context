"""The text files ln-context writes: UTF-8 and LF on every platform.

Mac and Windows share one checkout, so a file this code writes has the same bytes whichever machine wrote it: ``\\n``
is one LF byte. Reading takes CRLF, CR and LF alike and answers LF. Text that does not decode as UTF-8 raises
:class:`UnicodeDecodeError` — nothing is replaced silently. A file a Windows tool reads (a ``.cmd``) is written with
:func:`write_text_for_windows_tool`, which names that it writes CRLF.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal, TextIO

ENCODING = "utf-8"
LF = "\n"
CRLF = "\r\n"

TextWriteMode = Literal["w", "a", "x"]
TextMode = Literal["r", "w", "a", "x"]


def read_text(path: str | os.PathLike[str]) -> str:
    """The whole file, UTF-8 strict, with CRLF and CR read as LF."""
    with open(path, encoding=ENCODING, newline=None) as source:
        return source.read()


def read_text_keeping_newlines(path: str | os.PathLike[str]) -> str:
    """The whole file, UTF-8 strict, every byte as written — CR, CRLF and LF are not changed.

    For a format whose own parser decides what ends a line (a JSON Lines file splits at LF only, so a lone CR inside it
    is a fault to refuse, not a line end to accept)."""
    return Path(path).read_bytes().decode(ENCODING)


def decode_text(data: bytes) -> str:
    """The bytes of a text file read by other means (a package resource), with :func:`read_text`'s rules."""
    return data.decode(ENCODING).replace(CRLF, LF).replace("\r", LF)


def read_text_replacing_undecodable(path: str | os.PathLike[str]) -> str:
    """The whole file as UTF-8 with each undecodable byte read as U+FFFD, and CRLF and CR read as LF.

    Only for files the caller already reads that way on purpose — logs and markers it shows rather than parses.

    """
    with open(path, encoding=ENCODING, errors="replace", newline=None) as source:
        return source.read()


def write_text(path: str | os.PathLike[str], text: str) -> None:
    """The whole file as UTF-8, ``\\n`` written as LF."""
    with open(path, "w", encoding=ENCODING, newline=LF) as sink:
        sink.write(text)


def open_text(path: str | os.PathLike[str], mode: TextMode = "r") -> TextIO:
    """A text stream on *path*: reading takes every line ending as LF, writing writes LF."""
    if mode == "r":
        return open(path, encoding=ENCODING, newline=None)
    return open(path, mode, encoding=ENCODING, newline=LF)


def text_stream_on_descriptor(descriptor: int, mode: TextMode = "w") -> TextIO:
    """A text stream on an open *descriptor* (it takes the descriptor's ownership), with the same line rules."""
    if mode == "r":
        return os.fdopen(descriptor, "r", encoding=ENCODING, newline=None)
    return os.fdopen(descriptor, mode, encoding=ENCODING, newline=LF)


def write_text_for_windows_tool(path: str | os.PathLike[str], text: str) -> None:
    """The whole file as UTF-8 with ``\\n`` written as CRLF — for a file a Windows tool reads (``cmd.exe``)."""
    with open(Path(path), "w", encoding=ENCODING, newline=CRLF) as sink:
        sink.write(text)


__all__ = ["CRLF", "ENCODING", "LF", "TextMode", "TextWriteMode", "decode_text", "open_text", "read_text", "read_text_keeping_newlines",
           "read_text_replacing_undecodable", "text_stream_on_descriptor", "write_text", "write_text_for_windows_tool"]
