"""A person's file, kept as it is.

Rewriting a file a person owns (a host's config) must not turn their CRLF into LF or the other way round. These read
the bytes as UTF-8 without line-ending translation and write the text back the same way, so what was not changed
keeps its bytes. When this code edits a person's file as LF text (an appended block, a rewritten config),
:func:`read_normalised` answers the text with LF and the file's own line ending, and :func:`write_in_line_ending` writes
the edited text back in that ending. A file of mixed endings is written in the one it has more of.
"""

from __future__ import annotations

import os

ENCODING = "utf-8"
LF = "\n"
CRLF = "\r\n"


def decode_exact(data: bytes) -> str:
    """*data* as UTF-8 strict, line endings untouched; UnicodeDecodeError when it is not UTF-8."""
    return data.decode(ENCODING)


def read_exact(path: str | os.PathLike[str]) -> str:
    """The whole file as UTF-8 strict, line endings untouched."""
    with open(path, "rb") as source:
        return decode_exact(source.read())


def write_exact(path: str | os.PathLike[str], text: str) -> None:
    """The whole file as UTF-8, line endings written exactly as *text* has them."""
    with open(path, "wb") as sink:
        sink.write(text.encode(ENCODING))


def line_ending_of(data: bytes) -> str:
    """CRLF when the bytes break more lines with CRLF than with a lone LF, else LF."""
    crlf = data.count(b"\r\n")
    return CRLF if crlf > data.count(b"\n") - crlf else LF


def line_ending_of_file(path: str | os.PathLike[str]) -> str:
    """The line ending of the file at *path* (:func:`line_ending_of`); LF when there is no file yet."""
    try:
        with open(path, "rb") as source:
            return line_ending_of(source.read())
    except FileNotFoundError:
        return LF


def read_normalised(path: str | os.PathLike[str]) -> tuple[str, str]:
    """``(text with LF, the file's line ending)``; UnicodeDecodeError when it is not UTF-8."""
    with open(path, "rb") as source:
        data = source.read()
    text = decode_exact(data).replace("\r\n", "\n")
    return text, line_ending_of(data)


def encode_in_line_ending(text: str, line_ending: str) -> bytes:
    """*text* (lines ended with LF) as UTF-8 bytes with each LF as *line_ending* — what :func:`write_in_line_ending`
    writes, for a caller that replaces the file whole (:mod:`lnportableio.replacing_file`)."""
    if line_ending not in (LF, CRLF):
        raise ValueError(f"a line ending is LF or CRLF, not {line_ending!r}")
    return (text if line_ending == LF else text.replace("\n", CRLF)).encode(ENCODING)


def write_in_line_ending(path: str | os.PathLike[str], text: str, line_ending: str) -> None:
    """*text* (lines ended with LF) written as UTF-8 with each LF as *line_ending*."""
    data = encode_in_line_ending(text, line_ending)
    with open(path, "wb") as sink:
        sink.write(data)


__all__ = ["CRLF", "LF", "decode_exact", "encode_in_line_ending", "line_ending_of", "line_ending_of_file", "read_exact", "read_normalised", "write_exact",
           "write_in_line_ending"]
