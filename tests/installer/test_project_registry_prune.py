"""설치기 등록부 가드 — 임시 경로 공용 등록 차단과 낡은 direct 줄 정리."""

from __future__ import annotations

import io
import os
import shutil
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from lncontext.body.store_identity import StoreIdentity
from lncontext.store.sqlite_database import open_database
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME, canonical_path
from lncontext.store.store_qualification import STORE_FILE_NAME
from lncontextservice.access.project_registry import MODE_DIRECT, ProjectRegistry, RegistryEntry
from lncontextservice.installer import global_steps as service_steps
from lncontextservice.installer import project_registry_prune as prune
from lncontextservice.installer.project_registry_step import project_registry_step, prune_registry
from lncontextservice.installer.store_label_step import store_label_step
from lninstallbase.install_outcome import InstallOutcome
from lninstallbase.installer_names import PROJECT_VERB
from lninstaller import cli
from lnportableio.local_paths import runtime_area


def _project(path: Path) -> Path:
    (path / STORE_DIRECTORY_NAME).mkdir(parents=True)
    store_label_step(path)
    return path


def _store_id(root: Path) -> str:
    connection = open_database(str(root / STORE_DIRECTORY_NAME / STORE_FILE_NAME))
    try:
        return StoreIdentity.read(connection).store_id
    finally:
        connection.close()


def _direct_row(store_id: str, store_directory: Path, name: str) -> RegistryEntry:
    return RegistryEntry(store_id=store_id, mode=MODE_DIRECT, name=name, registered_at=1.0,
                         registered_from=str(store_directory.parent), store_directory=str(store_directory))


def _stale_registry(home: Path, tmp_path: Path) -> dict[str, str]:
    """살아 있는 줄 하나, 사라진 줄 하나, store_id 가 다른 줄 하나를 둔 등록부."""
    live = _project(tmp_path / "live")
    other = _project(tmp_path / "other")
    gone = _project(tmp_path / "gone")
    gone_id = _store_id(gone)
    shutil.rmtree(gone)
    ids = {"live": _store_id(live), "gone": gone_id, "mismatch": "ab" * 16}
    ProjectRegistry(home).replace_entries([
        _direct_row(ids["live"], live / STORE_DIRECTORY_NAME, "live"),
        _direct_row(ids["gone"], gone / STORE_DIRECTORY_NAME, "gone"),
        _direct_row(ids["mismatch"], other / STORE_DIRECTORY_NAME, "mismatch"),
    ])
    return ids


# --------------------------------------------------------------------- 임시 경로 판정


def test_temp_root_is_judged_by_path_parts_not_by_string_prefix(tmp_path: Path) -> None:
    roots = [tmp_path / "tmp"]
    assert prune.is_under_temp_root(tmp_path / "tmp" / "a" / "b", roots)
    assert prune.is_under_temp_root(tmp_path / "tmp", roots)
    assert not prune.is_under_temp_root(tmp_path / "tmpfoo" / "a", roots)
    assert not prune.is_under_temp_root(tmp_path / "home", roots)


def test_temp_roots_carry_the_environment_variables(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    named = tmp_path / "named-temp"
    named.mkdir()
    monkeypatch.setenv("TMPDIR", str(named))
    roots = prune.temp_roots(os.environ)
    assert canonical_path(named) in roots
    assert {canonical_path(Path(fixed)) for fixed in prune.FIXED_TEMP_ROOTS} <= set(roots)
    assert prune.is_under_temp_root(named / "x", roots)


def test_a_temporary_project_is_not_written_to_a_real_registry(tmp_path: Path) -> None:
    roots = [tmp_path / "tmp"]
    root = _project(tmp_path / "tmp" / "scratch")
    home = tmp_path / "home" / "runtime"

    result = project_registry_step(root, home, temp_roots=roots)

    assert result.acted is False and result.failed is False
    assert result.detail.startswith(f"skipped temporary path {canonical_path(root)}"), result
    assert ProjectRegistry(home).entries() == ()


def test_a_temporary_project_with_a_temporary_registry_is_registered(tmp_path: Path) -> None:
    roots = [tmp_path / "tmp"]
    root = _project(tmp_path / "tmp" / "scratch")
    home = tmp_path / "tmp" / "runtime"

    result = project_registry_step(root, home, temp_roots=roots)

    assert result.acted is True, result
    (entry,) = ProjectRegistry(home).entries()
    assert entry.store_id == _store_id(root)


def test_a_skipped_temporary_project_still_prunes_stale_rows(tmp_path: Path) -> None:
    roots = [tmp_path / "tmp"]
    home = tmp_path / "home" / "runtime"
    ids = _stale_registry(home, tmp_path / "places")
    root = _project(tmp_path / "tmp" / "scratch")

    result = project_registry_step(root, home, temp_roots=roots)

    assert result.acted is True and "skipped temporary path" in result.detail, result
    assert "pruned 2 stale direct rows" in result.detail
    assert {entry.store_id for entry in ProjectRegistry(home).entries()} == {ids["live"]}


# --------------------------------------------------------------------- 낡은 direct 줄


def test_the_project_step_prunes_gone_and_mismatched_direct_rows_and_keeps_the_rest(tmp_path: Path) -> None:
    home = tmp_path / "runtime"
    ids = _stale_registry(home, tmp_path / "places")
    root = _project(tmp_path / "alpha")

    result = project_registry_step(root, home)

    assert result.acted is True and result.failed is False, result
    assert "pruned 2 stale direct rows: " in result.detail
    assert "gone at " in result.detail and "(store directory is gone)" in result.detail
    assert "mismatch at " in result.detail and "(the store there is now store " in result.detail
    assert {entry.store_id for entry in ProjectRegistry(home).entries()} == {
        ids["live"], _store_id(root)}


def test_a_direct_row_whose_store_file_is_gone_is_pruned(tmp_path: Path) -> None:
    home = tmp_path / "runtime"
    emptied = _project(tmp_path / "emptied")
    store_id = _store_id(emptied)
    (emptied / STORE_DIRECTORY_NAME / STORE_FILE_NAME).unlink()
    ProjectRegistry(home).replace_entries([_direct_row(store_id, emptied / STORE_DIRECTORY_NAME, "emptied")])

    result = prune_registry(home)

    assert result is not None and "(store file is gone)" in result.detail, result
    assert ProjectRegistry(home).entries() == ()


def test_a_direct_row_that_cannot_be_read_now_is_kept(tmp_path: Path) -> None:
    home = tmp_path / "runtime"
    busy = _project(tmp_path / "busy")
    ProjectRegistry(home).replace_entries([_direct_row(_store_id(busy), busy / STORE_DIRECTORY_NAME, "busy")])

    def locked(database: Path) -> str:
        raise sqlite3.OperationalError("database is locked")

    def denied(database: Path) -> str:
        raise PermissionError(13, "Permission denied", str(database))

    registry = ProjectRegistry(home)
    with registry.locked():
        assert prune.prune_stale_direct_locked(registry, locked) == ""
        assert prune.prune_stale_direct_locked(registry, denied) == ""
    (entry,) = registry.entries()
    assert entry.name == "busy"


def test_a_direct_row_whose_directory_cannot_be_stat_is_kept(tmp_path: Path,
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    row = _direct_row("cd" * 16, tmp_path / "hidden" / STORE_DIRECTORY_NAME, "hidden")
    real_stat = prune.os.stat

    def stat(path: Any, *args: Any, **kwargs: Any) -> Any:
        if "hidden" in str(path):
            raise PermissionError(13, "Permission denied", str(path))
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(prune.os, "stat", stat)
    assert prune.stale_reason(row, lambda database: "never read") is None


def test_the_project_command_reports_pruned_rows(tmp_path: Path) -> None:
    directory = runtime_area({}, tmp_path / "home").root
    ids = _stale_registry(directory, tmp_path / "places")
    root = _project(tmp_path / "alpha")

    sink = io.StringIO()
    code = cli.main([PROJECT_VERB], sink=sink, cwd=root, home=tmp_path / "home", run_log_directory=tmp_path / "logs")

    report = sink.getvalue()
    assert "pruned 2 stale direct rows" in report, (code, report)
    assert {entry.store_id for entry in ProjectRegistry(directory).entries()} == {
        ids["live"], _store_id(root)}


def test_the_global_layer_prunes_and_reports_stale_direct_rows(tmp_path: Path,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    directory = runtime_area({}, tmp_path / "home").root
    ids = _stale_registry(directory, tmp_path / "places")

    def quiet(where: str) -> Any:
        return lambda *a, **k: InstallOutcome.unchanged(where, "stubbed")

    monkeypatch.setattr(service_steps, "install_codex_hooks", quiet("Codex hooks"))
    monkeypatch.setattr(service_steps, "install_claude", quiet("Claude Code"))
    monkeypatch.setattr(service_steps, "install_codex", quiet("Codex"))
    sink = io.StringIO()

    cli.main([], sink, home=tmp_path / "home", scripts=tmp_path / "scripts", run_log_directory=tmp_path / "logs")

    report = sink.getvalue()
    assert "[wrote] project registry" in report and "pruned 2 stale direct rows" in report, report
    assert {entry.store_id for entry in ProjectRegistry(directory).entries()} == {ids["live"]}
