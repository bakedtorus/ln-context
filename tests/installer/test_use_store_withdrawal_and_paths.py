"""The redirect's write and withdrawal, and the paths the installer prints.

* the write is an exclusive create: a file that stands at the site is never overwritten, and the step did not act;
* a redirect whose removal fails is reported as still there, with the reason, and nothing raises;
* the installer's texts name a redirect's store by its canonical path — no ``..`` in it.
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

import pytest

from lninstaller import cli
from lncontextservice.installer import project_layer
from lninstallbase.installer_names import PROJECT_VERB
from lncontextservice.installer.project_wiring import _write_redirect
from lninstallbase.installer_names import USE_MAIN_STORE, USE_STORE
from lncontext.store.store_discovery import ABSENT_HERE_AND_MAIN, STORE_DIRECTORY_NAME, StoreResolution


def _git(root: Path, *arguments: str) -> None:
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *arguments], cwd=str(root), check=True,
                   capture_output=True, text=True, encoding="utf-8")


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


def _worktree(tmp_path: Path) -> Path:
    main = tmp_path / "repo"
    main.mkdir()
    _git(main, "init", "-q", "-b", "main")
    _git(main, "commit", "-q", "--allow-empty", "-m", "init")
    assert _run(tmp_path, main)[0] == 0
    side = tmp_path / "side"
    _git(main, "worktree", "add", "-q", "-b", "side", str(side))
    return side


def test_the_write_never_overwrites_a_file_that_stands_there(tmp_path: Path) -> None:
    target = _project_with_store(tmp_path, "a") / STORE_DIRECTORY_NAME
    site = tmp_path / "b" / STORE_DIRECTORY_NAME
    site.parent.mkdir()
    site.write_text("store: ../other/.ln_context\n", encoding="utf-8")

    step = _write_redirect(site, target)

    assert not step.acted
    assert site.read_text(encoding="utf-8") == "store: ../other/.ln_context\n"
    assert not site.with_name(site.name + ".partial").exists()


def test_a_redirect_that_cannot_be_removed_is_reported_as_still_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project_with_store(tmp_path, "a")
    root = tmp_path / "b"
    root.mkdir()
    site = root / STORE_DIRECTORY_NAME
    monkeypatch.setattr(project_layer, "discover_store", lambda where: StoreResolution.absent(str(where), ABSENT_HERE_AND_MAIN))
    real_unlink = Path.unlink

    def refusing_unlink(self: Path, missing_ok: bool = False) -> None:
        if self == site:
            raise PermissionError("held by another process")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", refusing_unlink)
    code, text = _run(tmp_path, root, USE_STORE, "../a")

    assert code == 1, text
    assert site.is_file()
    failed = next(line for line in text.splitlines() if line.startswith("[failed] store discovery check"))
    assert "is still there" in failed and "held by another process" in failed, failed


def test_the_installer_names_a_redirects_store_by_its_canonical_path(tmp_path: Path) -> None:
    other = _project_with_store(tmp_path, "other")
    side = _worktree(tmp_path)

    code, first = _run(tmp_path, side, USE_STORE, "../other")
    assert code == 0, first
    code, rerun = _run(tmp_path, side)
    assert code == 0, rerun
    code, conflict = _run(tmp_path, side, USE_MAIN_STORE)
    assert code == 1, conflict

    canonical = str((other / STORE_DIRECTORY_NAME).resolve())
    note = next(line for line in first.splitlines() if "redirects to" in line)
    step = next(line for line in rerun.splitlines() if "a redirect file — to" in line)
    refusal = next(line for line in conflict.splitlines() if line.startswith("[failed]"))
    for text in (note, step, refusal):
        assert canonical in text and "/../" not in text, text


def test_an_unfollowable_redirect_names_its_target_by_the_canonical_path(tmp_path: Path) -> None:
    site = tmp_path / "deep" / "b"
    site.mkdir(parents=True)
    (site / STORE_DIRECTORY_NAME).write_text("store: ../../gone/.ln_context\n", encoding="utf-8")

    code, text = _run(tmp_path, site)

    assert code == 1, text
    refusal = next(line for line in text.splitlines() if line.startswith("[failed]"))
    assert str((tmp_path / "gone" / STORE_DIRECTORY_NAME).resolve()) in refusal and "/../" not in refusal, refusal
