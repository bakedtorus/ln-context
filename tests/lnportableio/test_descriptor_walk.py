"""The descriptor walk of :mod:`lnportableio.binary_file` — opening a name under an open directory.

``open_binary_descriptor`` and ``open_directory_descriptor`` take ``dir_fd`` as ``os.open`` does, and
``open_directory_descriptor(follow_symlinks=False)`` refuses a link in that place. A walk reads an object
this way so that a name swapped between its check and its open is refused.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from lnportableio.binary_file import open_binary_descriptor, open_directory_descriptor

pytestmark = pytest.mark.environment("posix", reason="dir_fd and O_NOFOLLOW are POSIX opens")


def _spool(tmp_path: Path) -> Path:
    fan = tmp_path / "spool" / "ab"
    fan.mkdir(parents=True)
    (fan / "cdef").write_bytes(b"object\r\nbytes\x1a")
    return tmp_path / "spool"


def test_a_name_opens_under_its_directory_descriptor_and_reads_its_bytes(tmp_path: Path) -> None:
    root = open_directory_descriptor(_spool(tmp_path))
    try:
        fan = open_directory_descriptor("ab", dir_fd=root, follow_symlinks=False)
    finally:
        os.close(root)
    try:
        descriptor = open_binary_descriptor("cdef", os.O_RDONLY, dir_fd=fan)
    finally:
        os.close(fan)
    with os.fdopen(descriptor, "rb") as source:
        assert source.read() == b"object\r\nbytes\x1a"


def test_a_link_in_the_directory_place_is_refused_without_following(tmp_path: Path) -> None:
    spool = _spool(tmp_path)
    (spool / "linked").symlink_to(spool / "ab", target_is_directory=True)
    root = open_directory_descriptor(spool)
    try:
        with pytest.raises(OSError):
            open_directory_descriptor("linked", dir_fd=root, follow_symlinks=False)
        followed = open_directory_descriptor("linked", dir_fd=root)
        os.close(followed)
    finally:
        os.close(root)


def test_a_file_in_the_directory_place_is_refused(tmp_path: Path) -> None:
    spool = _spool(tmp_path)
    with pytest.raises(OSError):
        open_directory_descriptor(spool / "ab" / "cdef")
