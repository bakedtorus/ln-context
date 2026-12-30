"""lnportableio's rules, checked on the bytes (the design and second end conditions).

Each test reads back what was written as bytes, so the same test says the same thing on Windows, where the C
runtime's text mode would otherwise translate.
"""

from __future__ import annotations

import ast
import os
import sys
from pathlib import Path

import pytest

from lnportableio.binary_file import open_append_descriptor, open_binary_descriptor, open_directory_descriptor
from lnportableio import child_output
from lnportableio.child_output import decode_child_output, decode_platform_tool_output, platform_tool_encoding
from lnportableio.preserved_text import (
    CRLF,
    LF,
    decode_exact,
    line_ending_of,
    read_exact,
    read_normalised,
    write_exact,
    write_in_line_ending,
)
from lnportableio.text_file import (
    decode_text,
    open_text,
    read_text,
    read_text_replacing_undecodable,
    text_stream_on_descriptor,
    write_text,
    write_text_for_windows_tool,
)

PACKAGE = Path(__file__).resolve().parents[2] / "src" / "lnportableio"
AWKWARD = b"head\n\x1a\r\nmid\x00\xff\ntail"


def test_a_binary_descriptor_gives_back_lf_0x1a_and_every_byte(tmp_path: Path) -> None:
    path = tmp_path / "ring"
    descriptor = open_binary_descriptor(path, os.O_RDWR | os.O_CREAT)
    try:
        assert os.write(descriptor, AWKWARD) == len(AWKWARD)
        os.lseek(descriptor, 0, os.SEEK_SET)
        assert os.read(descriptor, 1024) == AWKWARD
    finally:
        os.close(descriptor)
    assert path.read_bytes() == AWKWARD


def test_appenders_that_found_the_same_end_both_keep_their_lines(tmp_path: Path) -> None:
    """The C runtime's emulated append is «move to the end, then write»; forced here, no line is lost."""
    path = tmp_path / "hooks.log.0"
    path.write_bytes(b"head\n")
    first, second = open_append_descriptor(path), open_append_descriptor(path)
    try:
        for descriptor in (first, second):
            os.lseek(descriptor, 0, os.SEEK_END)
        os.write(first, b"one\n")
        os.write(second, b"two\n")
    finally:
        os.close(first)
        os.close(second)
    assert path.read_bytes() == b"head\none\ntwo\n"


def test_an_append_descriptor_makes_a_file_only_when_asked(tmp_path: Path) -> None:
    missing = tmp_path / "absent.log"
    with pytest.raises(FileNotFoundError):
        open_append_descriptor(missing)
    assert not missing.exists()
    descriptor = open_append_descriptor(missing, create=True)
    try:
        os.write(descriptor, b"line\n")
    finally:
        os.close(descriptor)
    assert missing.read_bytes() == b"line\n"


@pytest.mark.environment("windows", reason="the append-only handle is the Windows branch")
def test_the_windows_append_descriptor_holds_no_write_data_right(tmp_path: Path) -> None:
    """Without FILE_WRITE_DATA the handle cannot truncate — the condition for the system's own append."""
    path = tmp_path / "hooks.log.0"
    path.write_bytes(b"kept\n")
    descriptor = open_append_descriptor(path)
    try:
        with pytest.raises(PermissionError):
            os.ftruncate(descriptor, 0)
    finally:
        os.close(descriptor)
    assert path.read_bytes() == b"kept\n"


@pytest.mark.environment("posix", reason="Windows does not open directories with os.open")
def test_a_directory_descriptor_can_be_synced(tmp_path: Path) -> None:
    descriptor = open_directory_descriptor(tmp_path)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def test_our_text_is_written_with_lf_and_read_with_any_line_ending(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    write_text(path, "{\n  \"a\": \"한글\"\n}\n")
    assert path.read_bytes() == "{\n  \"a\": \"한글\"\n}\n".encode("utf-8")
    path.write_bytes(b"one\r\ntwo\rthree\n")
    assert read_text(path) == "one\ntwo\nthree\n"
    with open_text(path, "a") as sink:
        sink.write("four\n")
    assert path.read_bytes().endswith(b"three\nfour\n")
    fresh = tmp_path / "fresh.log"
    with open_text(fresh, "x") as sink:
        sink.write("line\n")
    assert fresh.read_bytes() == b"line\n"
    with pytest.raises(FileExistsError):
        open_text(fresh, "x")


def test_a_text_stream_on_a_descriptor_writes_lf(tmp_path: Path) -> None:
    path = tmp_path / "token"
    descriptor = open_binary_descriptor(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    with text_stream_on_descriptor(descriptor, "w") as sink:
        sink.write("value\n")
    assert path.read_bytes() == b"value\n"


def test_a_windows_tool_file_is_written_with_crlf_by_name(tmp_path: Path) -> None:
    path = tmp_path / "tool.cmd"
    write_text_for_windows_tool(path, "@echo off\nexit /b 0\n")
    assert path.read_bytes() == b"@echo off\r\nexit /b 0\r\n"


def test_a_persons_crlf_file_keeps_its_bytes(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_bytes(b"[a]\r\nx = 1\r\n")
    text = read_exact(path)
    assert text == "[a]\r\nx = 1\r\n"
    write_exact(path, text.replace("x = 1", "x = 2"))
    assert path.read_bytes() == b"[a]\r\nx = 2\r\n"
    assert decode_exact(b"a\r\nb") == "a\r\nb"


def test_a_persons_file_edited_as_lf_text_is_written_back_in_its_own_ending(tmp_path: Path) -> None:
    path = tmp_path / "CLAUDE.md"
    path.write_bytes(b"# Notes\r\nmine\r\n")
    text, ending = read_normalised(path)
    assert (text, ending) == ("# Notes\nmine\n", CRLF)
    write_in_line_ending(path, text + "\nblock\n", ending)
    assert path.read_bytes() == b"# Notes\r\nmine\r\n\r\nblock\r\n"
    lf = tmp_path / "lf.md"
    lf.write_bytes(b"a\nb\n")
    text, ending = read_normalised(lf)
    write_in_line_ending(lf, text + "c\n", ending)
    assert (ending, lf.read_bytes()) == (LF, b"a\nb\nc\n")
    assert line_ending_of(b"a\r\nb\r\nc\n") == CRLF and line_ending_of(b"a\r\nb\nc\n") == LF
    assert line_ending_of(b"no line break") == LF
    with pytest.raises(ValueError):
        write_in_line_ending(lf, "x", "\r")


def test_text_that_is_not_utf8_is_refused_not_replaced(tmp_path: Path) -> None:
    path = tmp_path / "latin1"
    path.write_bytes(b"caf\xe9\n")
    with pytest.raises(UnicodeDecodeError):
        read_text(path)
    with pytest.raises(UnicodeDecodeError):
        read_exact(path)
    with pytest.raises(UnicodeDecodeError):
        decode_child_output(b"caf\xe9")


def test_child_output_is_decoded_with_lf(tmp_path: Path) -> None:
    assert decode_child_output(b"/repo/main\r\nsecond\rthird\n") == "/repo/main\nsecond\nthird\n"
    assert decode_child_output("경로\r\n".encode("utf-8")) == "경로\n"


def test_a_file_read_replacing_undecodable_bytes_marks_them_and_reads_lf(tmp_path: Path) -> None:
    path = tmp_path / "hooks.log.0"
    path.write_bytes(b"caf\xff\r\nnext\r")
    assert read_text_replacing_undecodable(path) == "caf\ufffd\nnext\n"
    assert decode_text("한글\r\nok\r".encode("utf-8")) == "한글\nok\n"
    with pytest.raises(UnicodeDecodeError):
        decode_text(b"\xff")


def test_platform_tool_output_is_decoded_in_the_platform_encoding_with_lf(monkeypatch: pytest.MonkeyPatch) -> None:
    assert platform_tool_encoding()  # a codec Python knows, on this platform
    monkeypatch.setattr(child_output, "platform_tool_encoding", lambda: "cp949")
    assert decode_platform_tool_output("작업\r\n".encode("cp949")) == "작업\n"
    monkeypatch.setattr(child_output, "platform_tool_encoding", lambda: "ascii")
    with pytest.raises(UnicodeDecodeError):
        decode_platform_tool_output(b"caf\xe9")


def test_the_package_imports_the_standard_library_only() -> None:
    # Its own modules aside: the exclusive create builds on the descriptor and text modules.
    for path in sorted(PACKAGE.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
        names |= {str(node.module) for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.level == 0}
        foreign = {name for name in names if name.split(".")[0] not in sys.stdlib_module_names
                   and name != "__future__" and name.split(".")[0] != PACKAGE.name}
        assert foreign == set(), path.name


def test_read_text_keeping_newlines_keeps_every_newline_byte_and_refuses_bad_utf8(tmp_path: Path) -> None:
    """a lone CR, CRLF and LF come back as written (read_text would answer LF for all three), and bytes
    that are not UTF-8 raise rather than being replaced."""
    from lnportableio.text_file import read_text, read_text_keeping_newlines

    path = tmp_path / "lines.jsonl"
    path.write_bytes("a\rb\r\nc\nd e".encode("utf-8"))
    assert read_text_keeping_newlines(path) == "a\rb\r\nc\nd e"
    assert read_text(path) == "a\nb\nc\nd e"
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(UnicodeDecodeError):
        read_text_keeping_newlines(path)
