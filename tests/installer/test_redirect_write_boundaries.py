"""the redirect write and its withdrawal at boundaries the change's tests miss.

과녁):
1) the [failed] line of each withdrawal branch says what the design decided: «was not written — something already stood at»
   with discovery's answer; «written and removed again» with the exception's kind and text; «is still there» with the
   removal's reason and the exception, without raising.
2) a volume without hard links (FAT32 and exFAT answer ``os.link`` with ENOTSUP) — ``--use-store`` still writes the
   redirect that discovery follows, as it did before the exclusive create (the design has no volume condition).
3) the temporary name ``.ln_context.partial`` — a file of that name this run did not write is neither overwritten nor
   removed, and a link of that name is not written through.
"""

from __future__ import annotations

import errno
import io
import os
from pathlib import Path

import pytest

from environment_plugin import skip_unless
from lninstaller import cli
from lncontextservice.installer import project_layer
from lninstallbase.installer_names import PROJECT_VERB
from lninstallbase.installer_names import USE_STORE
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME, canonical_path, discover_store


def _run(tmp_path: Path, cwd: Path, *words: str) -> tuple:
    sink = io.StringIO()
    code = cli.main([PROJECT_VERB, *words], sink=sink, cwd=cwd, run_log_directory=tmp_path / "logs")
    return code, sink.getvalue()


def _project_with_store(tmp_path: Path, name: str) -> Path:
    project = tmp_path / name
    project.mkdir()
    code, text = _run(tmp_path, project)
    assert code == 0, text
    return project


def _failed_check(text: str) -> str:
    return next(line for line in text.splitlines() if line.startswith("[failed] store discovery check"))


def test_a_redirect_this_run_did_not_write_is_reported_as_not_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project_with_store(tmp_path, "a")
    _project_with_store(tmp_path, "other")
    root = tmp_path / "b"
    root.mkdir()
    real_judge = project_layer.judge_use_store

    def judge_then_someone_else_writes(where: Path, given: str) -> object:
        verdict = real_judge(where, given)
        (where / STORE_DIRECTORY_NAME).write_text("store: ../other/.ln_context\n", encoding="utf-8")
        return verdict

    monkeypatch.setattr(project_layer, "judge_use_store", judge_then_someone_else_writes)
    code, text = _run(tmp_path, root, USE_STORE, "../a")

    assert code == 1, text
    failed = _failed_check(text)
    assert "was not written — something already stood at" in failed, failed
    assert str(canonical_path(tmp_path / "other" / STORE_DIRECTORY_NAME)) in failed, failed
    assert "removed" not in failed, failed


def test_discovery_raising_names_the_exception_beside_the_withdrawal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project_with_store(tmp_path, "a")
    root = tmp_path / "b"
    root.mkdir()

    def raising(where: Path) -> object:
        raise OSError("discovery broke")

    monkeypatch.setattr(project_layer, "discover_store", raising)
    code, text = _run(tmp_path, root, USE_STORE, "../a")

    assert code == 1, text
    failed = _failed_check(text)
    assert "written and removed again" in failed and "OSError: discovery broke" in failed, failed
    results = text.split("== Results ==", 1)[1].split("== Manual", 1)[0]
    assert "[created] .ln_context/ — a redirect file" in results, results


def test_discovery_raising_and_the_removal_failing_reports_the_file_as_still_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project_with_store(tmp_path, "a")
    root = tmp_path / "b"
    root.mkdir()
    site = root / STORE_DIRECTORY_NAME

    def raising(where: Path) -> object:
        raise OSError("discovery broke")

    real_unlink = Path.unlink

    def refusing_unlink(self: Path, missing_ok: bool = False) -> None:
        if self == site:
            raise PermissionError("held by another process")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(project_layer, "discover_store", raising)
    monkeypatch.setattr(Path, "unlink", refusing_unlink)
    code, text = _run(tmp_path, root, USE_STORE, "../a")

    assert code == 1, text
    assert site.is_file()
    failed = _failed_check(text)
    assert "is still there" in failed and "held by another process" in failed, failed
    assert "OSError: discovery broke" in failed, failed


def test_use_store_on_a_volume_without_hard_links_writes_the_redirect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _project_with_store(tmp_path, "a")
    root = tmp_path / "b"
    root.mkdir()

    def no_hard_links(source: object, destination: object, **_: object) -> None:
        # What macOS answers on FAT32 and exFAT volumes (measured in): [Errno 45].
        raise OSError(errno.ENOTSUP, os.strerror(errno.ENOTSUP), str(source), None, str(destination))

    # The write no longer names os itself; the volume refuses every hard link.
    monkeypatch.setattr(os, "link", no_hard_links)
    code, text = _run(tmp_path, root, USE_STORE, "../a")

    assert code == 0, text
    resolved = discover_store(root)
    assert resolved.directory is not None
    assert Path(resolved.directory) == canonical_path(store / STORE_DIRECTORY_NAME), resolved.statement()


def test_a_file_named_like_the_partial_is_neither_overwritten_nor_removed(tmp_path: Path) -> None:
    _project_with_store(tmp_path, "a")
    root = tmp_path / "b"
    root.mkdir()
    theirs = root / (STORE_DIRECTORY_NAME + ".partial")
    theirs.write_text("someone's notes\n", encoding="utf-8")

    code, text = _run(tmp_path, root, USE_STORE, "../a")

    assert theirs.is_file(), "a file this run did not write was removed:\n" + text
    assert theirs.read_text(encoding="utf-8") == "someone's notes\n", text


def test_a_link_named_like_the_partial_is_not_written_through(tmp_path: Path) -> None:
    _project_with_store(tmp_path, "a")
    root = tmp_path / "b"
    root.mkdir()
    foreign = tmp_path / "foreign.txt"
    foreign.write_text("not the installer's\n", encoding="utf-8")
    skip_unless("symlink_privilege", reason="a link at the redirect's temporary name")
    (root / (STORE_DIRECTORY_NAME + ".partial")).symlink_to(foreign)

    _run(tmp_path, root, USE_STORE, "../a")

    assert foreign.read_text(encoding="utf-8") == "not the installer's\n"
