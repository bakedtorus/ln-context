"""redirect-file boundaries the change's own tests do not reach.

과녁:
1) a ``.ln_context`` symlink that points at a redirect file elsewhere: the relative path is read from the directory the
   name stands in (as git reads a ``.git`` gitfile path), and discovery opens the target.
2) a redirect that names itself (``store: .ln_context``) halts as "followed once", never loops.
3) discovery's error line names the redirect file, the target and the reason together.
4) a local target on a WSL file system is still refused as ``store_on_wsl_file_system`` when reached through a redirect.
5) the writer falls back to an absolute path when no relative path exists (Windows, different drives).
6) the hook site (``site_from_payload_cwd``) opens the target store's database through a redirect.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest

from lncontextservice.hooks.hook_site import site_from_payload_cwd
from lncontext.store import store_discovery
from lncontext.store.store_discovery import (
    ABSENT_ON_WSL_FILE_SYSTEM,
    STORE_DIRECTORY_NAME,
    STORE_FILE_NAME,
    discover_store,
)
from lncontext.store.store_qualification import QUALIFICATION_UNREADABLE, qualify_store_directory
from lncontext.store.store_redirect import redirect_path_text


def _store(project: Path) -> Path:
    site = project / STORE_DIRECTORY_NAME
    site.mkdir(parents=True)
    (site / STORE_FILE_NAME).write_text("", encoding="utf-8")
    return site


def _redirect(project: Path, line: str) -> Path:
    project.mkdir(parents=True, exist_ok=True)
    file = project / STORE_DIRECTORY_NAME
    file.write_text(line, encoding="utf-8")
    return file


@pytest.mark.environment("symlink_privilege", reason="a .ln_context symlink to a redirect file")
def test_a_symlink_to_a_redirect_file_reads_the_path_from_where_the_name_stands(tmp_path: Path) -> None:
    target = _store(tmp_path / "a")
    elsewhere = tmp_path / "keep" / "deep"
    elsewhere.mkdir(parents=True)
    kept = elsewhere / "redirect"
    kept.write_text("store: ../a/.ln_context\n", encoding="utf-8")
    project = tmp_path / "b"
    project.mkdir()
    (project / STORE_DIRECTORY_NAME).symlink_to(kept)

    resolution = discover_store(project)

    assert resolution.found(), resolution.statement()
    assert resolution.directory == str(target.resolve())


def test_a_redirect_naming_itself_halts_without_looping(tmp_path: Path) -> None:
    file = _redirect(tmp_path / "b", "store: .ln_context\n")
    reached = qualify_store_directory(file)
    assert reached.kind == QUALIFICATION_UNREADABLE
    assert "followed once" in reached.detail


def test_the_discovery_error_line_names_file_target_and_reason(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    file = _redirect(tmp_path / "b", "store: ../gone/.ln_context\n")
    with caplog.at_level(logging.ERROR, logger="lncontext.store.store_discovery"):
        discover_store(tmp_path / "b")
    lines = [record.getMessage() for record in caplog.records if record.levelno >= logging.ERROR]
    assert any(
        str(file.resolve()) in line and "gone" in line and "does not exist" in line for line in lines
    ), lines


def test_a_local_target_on_a_wsl_file_system_is_refused_through_a_redirect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = _store(tmp_path / "a")
    _redirect(tmp_path / "b", "store: ../a/.ln_context\n")
    real = str(target.resolve())
    monkeypatch.setattr(
        store_discovery, "wsl_share_of",
        lambda path: "Ubuntu" if str(Path(path).resolve()) == real else None,
    )

    resolution = discover_store(tmp_path / "b")

    assert not resolution.found()
    assert resolution.absence_reason == ABSENT_ON_WSL_FILE_SYSTEM


def test_the_writer_falls_back_to_an_absolute_path_when_no_relative_one_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_relative(path: object, start: object = None) -> str:
        raise ValueError("path is on mount 'D:', start on mount 'C:'")

    monkeypatch.setattr(os.path, "relpath", no_relative)
    target = tmp_path / "a" / STORE_DIRECTORY_NAME
    assert redirect_path_text(tmp_path / "b", target) == str(target)


def test_the_hook_site_opens_the_target_database_through_a_redirect(tmp_path: Path) -> None:
    target = _store(tmp_path / "a")
    _redirect(tmp_path / "b", "store: ../a/.ln_context\n")

    site = site_from_payload_cwd(str(tmp_path / "b"), global_reminder_policy=False)

    assert site is not None
    assert site.database_path() == str(target.resolve() / STORE_FILE_NAME)
