"""The project command's redirect follow-ups (from the) — throwaway directories only.

* a redirect this run wrote is removed again when discovery does not follow it, so the same command can run again
  once the cause is fixed; a redirect that stood before the run is never removed;
* ``--use-store`` naming a local store on WSL's file system writes nothing and gives the WSL way;
* ``--use-main-store`` where the redirect points at another store is a conflict that names the redirect.
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path
from typing import Callable

import pytest

from lncontextservice.installer import use_store
from lninstaller import cli
from lncontextservice.installer import project_layer
from lninstallbase.installer_names import PROJECT_VERB
from lncontextservice.installer.worktree_choice import WSL_FILE_SYSTEM_ACTION
from lninstallbase.installer_names import USE_MAIN_STORE, USE_STORE
from lncontext.store.store_discovery import ABSENT_HERE_AND_MAIN, STORE_DIRECTORY_NAME, StoreResolution


def _git(root: Path, *arguments: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *arguments], cwd=str(root), check=True,
                   capture_output=True, text=True, encoding="utf-8")


def _run(tmp_path: Path, cwd: Path, *words: str) -> tuple:
    sink = io.StringIO()
    code = cli.main([PROJECT_VERB, *words], sink=sink, cwd=cwd, run_log_directory=tmp_path / "logs")
    return code, sink.getvalue()


def _project_with_store(tmp_path: Path, name: str = "a") -> Path:
    project = tmp_path / name
    project.mkdir()
    code, text = _run(tmp_path, project)
    assert code == 0, text
    return project


def _discovery_finds_nothing(root: Path) -> StoreResolution:
    return StoreResolution.absent(str(root), ABSENT_HERE_AND_MAIN)


def _patched(monkeypatch: pytest.MonkeyPatch, discover: Callable[[Path], StoreResolution]) -> None:
    monkeypatch.setattr(project_layer, "discover_store", discover)


def test_a_redirect_discovery_does_not_follow_is_removed_and_the_rerun_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project_with_store(tmp_path)
    site = tmp_path / "b"
    site.mkdir()
    real_discover = project_layer.discover_store
    _patched(monkeypatch, _discovery_finds_nothing)

    code, text = _run(tmp_path, site, USE_STORE, "../a")

    assert code == 1, text
    assert not (site / STORE_DIRECTORY_NAME).exists()
    assert "removed again" in text
    _patched(monkeypatch, real_discover)
    code, text = _run(tmp_path, site, USE_STORE, "../a")
    assert code == 0, text
    assert (site / STORE_DIRECTORY_NAME).is_file()


def test_a_redirect_that_stood_before_the_run_is_never_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project_with_store(tmp_path)
    site = tmp_path / "b"
    site.mkdir()
    (site / STORE_DIRECTORY_NAME).write_text("store: ../a/.ln_context\n", encoding="utf-8")
    _patched(monkeypatch, _discovery_finds_nothing)

    code, text = _run(tmp_path, site, USE_STORE, "../a")

    assert code == 1, text
    assert (site / STORE_DIRECTORY_NAME).read_text(encoding="utf-8") == "store: ../a/.ln_context\n"
    assert "removed again" not in text


def test_a_local_store_on_wsl_file_system_is_refused_before_writing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = _project_with_store(tmp_path)
    shared = str((store / STORE_DIRECTORY_NAME).resolve())
    monkeypatch.setattr(use_store, "wsl_share_of", lambda path: ("Ubuntu", "") if path == shared else None)
    site = tmp_path / "b"
    site.mkdir()

    code, text = _run(tmp_path, site, USE_STORE, "../a")

    assert code == 1, text
    assert not (site / STORE_DIRECTORY_NAME).exists()
    assert WSL_FILE_SYSTEM_ACTION in " ".join(text.split())


def test_use_main_store_over_a_redirect_to_another_store_names_the_redirect(tmp_path: Path) -> None:
    other = _project_with_store(tmp_path, "other")
    main = tmp_path / "repo"
    main.mkdir()
    _git(main, "init", "-q", "-b", "main")
    _git(main, "commit", "-q", "--allow-empty", "-m", "init")
    assert _run(tmp_path, main)[0] == 0
    side = tmp_path / "side"
    _git(main, "worktree", "add", "-q", "-b", "side", str(side))
    assert _run(tmp_path, side, USE_STORE, str(other))[0] == 0

    code, text = _run(tmp_path, side, USE_MAIN_STORE)

    assert code == 1, text
    refusal = next(line for line in text.splitlines() if line.startswith("[failed]"))
    assert "is a redirect file" in refusal and "a store of its own" not in refusal, refusal
