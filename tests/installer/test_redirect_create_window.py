"""the window between the exclusive create and the finished write.

과녁):
1) the cost the design accepts — a reader that meets the site while it is still empty — halts discovery as «not a redirect
   file» and opens no other store, the main checkout's included; a rerun of ``--use-store`` over such a file refuses
   and names the file instead of writing over it.
2) the same empty file left behind by a failure that is not an ``OSError`` after the create: the design removes the file
   only on ``OSError``, so a ``UnicodeEncodeError`` (a target path that is not UTF-8, possible on Linux file systems)
   or an interrupt leaves the run's own empty file at the site.
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

import pytest

from lninstaller import cli
from lninstallbase.installer_names import PROJECT_VERB
from lncontextservice.installer.project_wiring import _write_redirect
from lninstallbase.installer_names import USE_STORE
from lncontext.store.store_discovery import (
    ABSENT_REDIRECT_UNRESOLVED,
    STORE_DIRECTORY_NAME,
    STORE_FILE_NAME,
    discover_store,
)
from lnportableio import exclusive_file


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


# ------------------------------------------------------------------ 1) the accepted cost


def test_an_empty_redirect_in_a_worktree_halts_and_does_not_open_the_main_store(tmp_path: Path) -> None:
    main = tmp_path / "repo"
    main.mkdir()
    _git(main, "init", "-q", "-b", "main")
    _git(main, "commit", "-q", "--allow-empty", "-m", "init")
    (main / STORE_DIRECTORY_NAME).mkdir()
    (main / STORE_DIRECTORY_NAME / STORE_FILE_NAME).write_text("", encoding="utf-8")
    side = tmp_path / "side"
    _git(main, "worktree", "add", "-q", "-b", "side", str(side))
    assert discover_store(main).found()
    (side / STORE_DIRECTORY_NAME).write_bytes(b"")  # what a reader meets between the create and the write

    resolution = discover_store(side)

    assert not resolution.found(), resolution.statement()
    assert resolution.absence_reason == ABSENT_REDIRECT_UNRESOLVED, resolution.statement()
    assert "not a redirect file" in resolution.statement(), resolution.statement()


def test_use_store_over_an_empty_redirect_refuses_and_names_it(tmp_path: Path) -> None:
    _project_with_store(tmp_path, "a")
    root = tmp_path / "b"
    root.mkdir()
    site = root / STORE_DIRECTORY_NAME
    site.write_bytes(b"")

    code, text = _run(tmp_path, root, USE_STORE, "../a")

    assert code == 1, text
    assert site.read_bytes() == b"", text
    failed = next(line for line in text.splitlines() if line.startswith("[failed]"))
    assert str(site) in failed or "redirect file" in failed, failed


# ------------------------------------------------------------------ 2) a failure after the create that is not OSError


def test_a_target_path_that_is_not_utf8_leaves_no_file_at_the_site(tmp_path: Path) -> None:
    site = tmp_path / "b" / STORE_DIRECTORY_NAME
    site.parent.mkdir()
    # A directory name with an undecodable byte reaches Python as a lone surrogate (POSIX, surrogateescape).
    target = Path(str(tmp_path) + "/x\udcff") / STORE_DIRECTORY_NAME

    with pytest.raises(UnicodeEncodeError):
        _write_redirect(site, target)

    assert not site.exists(), f"the run's own file is left at the site: {site.read_bytes()!r}"


def test_an_interrupt_after_the_create_leaves_no_file_at_the_site(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "a" / STORE_DIRECTORY_NAME
    target.mkdir(parents=True)
    site = tmp_path / "b" / STORE_DIRECTORY_NAME
    site.parent.mkdir()
    def interrupted(descriptor: int, data: bytes) -> None:
        raise KeyboardInterrupt  # the exclusive create happened; the write is cut

    # The seam moved from project_wiring.open_text to the write inside the exclusive create.
    monkeypatch.setattr(exclusive_file, "_write_all", interrupted)

    with pytest.raises(KeyboardInterrupt):
        _write_redirect(site, target)

    assert not site.exists(), f"the run's own file is left at the site: {site.read_bytes()!r}"
