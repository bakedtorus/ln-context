"""The redirect is created in place, exclusively, with no temporary file and no hard link.

* a dangling link standing at the site stops the create: nothing is written through it and the step did not act;
* a target that cannot be written as UTF-8 fails before the create;
* a write that fails after the create removes the file this run made and raises, leaving nothing half-written.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from environment_plugin import skip_unless
from lncontextservice.installer.project_wiring import _write_redirect
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME
from lnportableio import exclusive_file


def test_a_dangling_link_at_the_site_is_neither_followed_nor_replaced(tmp_path: Path) -> None:
    target = tmp_path / "a" / STORE_DIRECTORY_NAME
    target.mkdir(parents=True)
    site = tmp_path / "b" / STORE_DIRECTORY_NAME
    site.parent.mkdir()
    elsewhere = tmp_path / "elsewhere.txt"
    skip_unless("symlink_privilege", reason="plants a dangling link at the redirect site")
    site.symlink_to(elsewhere)

    step = _write_redirect(site, target)

    assert not step.acted
    assert site.is_symlink() and not elsewhere.exists()
    assert sorted(path.name for path in site.parent.iterdir()) == [STORE_DIRECTORY_NAME]


def test_a_target_that_cannot_be_written_as_utf8_fails_before_anything_is_created(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = tmp_path / "b" / STORE_DIRECTORY_NAME
    site.parent.mkdir()
    target = Path(str(tmp_path) + "/x\udcff") / STORE_DIRECTORY_NAME  # a lone surrogate (POSIX surrogateescape)
    opened: list = []
    real_open = exclusive_file.open_binary_descriptor

    def recording_open(path: Path, flags: int, mode: int = 0o600) -> int:
        opened.append(path)
        return real_open(path, flags, mode)

    monkeypatch.setattr(exclusive_file, "open_binary_descriptor", recording_open)

    with pytest.raises(UnicodeEncodeError):
        _write_redirect(site, target)

    assert opened == [] and not site.exists()


def test_a_write_that_fails_after_the_create_leaves_no_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "a" / STORE_DIRECTORY_NAME
    target.mkdir(parents=True)
    site = tmp_path / "b" / STORE_DIRECTORY_NAME
    site.parent.mkdir()
    def broken(descriptor: int, data: bytes) -> None:
        raise OSError("disk full")  # the exclusive create happened; the write fails

    monkeypatch.setattr(exclusive_file, "_write_all", broken)

    with pytest.raises(OSError, match="disk full"):
        _write_redirect(site, target)

    assert not site.exists()
