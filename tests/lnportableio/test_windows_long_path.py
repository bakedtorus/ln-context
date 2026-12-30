r"""windows_long_path writes a Windows path so that its length has no limit."""

from __future__ import annotations

from pathlib import Path

import pytest

from lnportableio.windows_long_path import extended_length, extended_length_text


@pytest.mark.parametrize(("path", "written"), [
    (r"C:\a\b", r"\\?\C:\a\b"), ("C:/a/./x/../b", r"\\?\C:\a\b"), (r"\\server\share\a", r"\\?\UNC\server\share\a"),
    (r"\\?\C:\a", r"\\?\C:\a"), (r"a\b", r"a\b"), ("C:a", "C:a")])
def test_a_drive_or_share_path_takes_the_prefix_once_and_others_stay(path: str, written: str) -> None:
    assert extended_length_text(path) == written


@pytest.mark.environment("posix", reason="elsewhere than Windows the path itself is the answer")
def test_a_posix_path_stays_as_it_is(tmp_path: Path) -> None:
    assert extended_length(tmp_path / "a") == tmp_path / "a"


def test_a_file_past_260_characters_is_written_and_read(tmp_path: Path) -> None:
    folder = extended_length(tmp_path / ("k" * 100) / ("m" * 100))
    folder.mkdir(parents=True)
    deep = folder / ("n" * 100)
    assert len(str(deep)) > 300
    deep.write_text("kept", encoding="utf-8")
    assert deep.read_text(encoding="utf-8") == "kept"
