"""the project command and redirect files at boundaries the change's tests miss.

과녁:
1) ``--use-store`` given the path of a redirect file writes a redirect to the store that file reaches (one hop).
2) a hand-written absolute redirect to the same store makes ``--use-store`` a no-op (bytes kept).
3) a worktree whose ``.ln_context`` is a redirect to a store is not asked again on a bare rerun.
4) a redirect that stops: the project command's refusal names the redirect file and the reason (the design «멈추는
   redirect면 지금의 판독 불가 거절이 redirect와 사유를 말한다»), and writes nothing.
5) the shared-record note: silent when the redirect points at the main checkout's store, spoken when it points elsewhere.
6) ``--use-store`` run from a directory reached through a symbolic link writes a redirect that discovery follows.
7) a worktree redirected to the main checkout's own store is not told, on ``--use-main-store``, that it has a store of
   its own.
"""

from __future__ import annotations

import io
import subprocess
from pathlib import Path

import pytest

from lninstaller import cli
from lninstallbase.installer_names import PROJECT_VERB
from lninstallbase.installer_names import USE_MAIN_STORE, USE_STORE
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME, discover_store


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


def _repository_with_worktree(tmp_path: Path, *, main_store: bool) -> tuple:
    main = tmp_path / "repo"
    main.mkdir()
    _git(main, "init", "-q", "-b", "main")
    _git(main, "commit", "-q", "--allow-empty", "-m", "init")
    if main_store:
        code, text = _run(tmp_path, main)
        assert code == 0, text
    side = tmp_path / "side"
    _git(main, "worktree", "add", "-q", "-b", "side", str(side))
    return main, side


def test_use_store_given_a_redirect_file_writes_a_redirect_to_the_store_it_reaches(tmp_path: Path) -> None:
    store = _project_with_store(tmp_path)
    middle = tmp_path / "m"
    middle.mkdir()
    (middle / STORE_DIRECTORY_NAME).write_text("store: ../a/.ln_context\n", encoding="utf-8")
    site = tmp_path / "b"
    site.mkdir()

    code, text = _run(tmp_path, site, USE_STORE, "../m/.ln_context")

    assert code == 0, text
    assert (site / STORE_DIRECTORY_NAME).read_text(encoding="utf-8") == "store: ../a/.ln_context\n"
    assert discover_store(site).directory == str((store / STORE_DIRECTORY_NAME).resolve())


def test_a_hand_written_absolute_redirect_to_the_same_store_is_kept(tmp_path: Path) -> None:
    store = _project_with_store(tmp_path)
    site = tmp_path / "b"
    site.mkdir()
    written = f"store: {(store / STORE_DIRECTORY_NAME).resolve()}\n"
    (site / STORE_DIRECTORY_NAME).write_text(written, encoding="utf-8")

    code, text = _run(tmp_path, site, USE_STORE, "../a")

    assert code == 0, text
    assert (site / STORE_DIRECTORY_NAME).read_text(encoding="utf-8") == written


def test_a_redirected_worktree_is_not_asked_again_on_a_bare_rerun(tmp_path: Path) -> None:
    other = _project_with_store(tmp_path, "other")
    _main, side = _repository_with_worktree(tmp_path, main_store=True)
    assert _run(tmp_path, side, USE_STORE, str(other))[0] == 0

    code, text = _run(tmp_path, side)

    assert code == 0, text


def test_a_stopping_redirect_is_refused_naming_the_file_and_the_reason(tmp_path: Path) -> None:
    site = tmp_path / "b"
    site.mkdir()
    file = site / STORE_DIRECTORY_NAME
    file.write_text("store: ../gone/.ln_context\n", encoding="utf-8")

    code, text = _run(tmp_path, site)

    assert code == 1, text
    assert file.read_text(encoding="utf-8") == "store: ../gone/.ln_context\n"
    refusal = [line for line in text.splitlines() if line.startswith("[failed]")]
    assert refusal, text
    assert str(file) in refusal[0] and "does not exist" in refusal[0], refusal[0]
    assert "exists but" not in refusal[0], refusal[0]


def test_the_shared_record_note_follows_where_the_redirect_points(tmp_path: Path) -> None:
    other = _project_with_store(tmp_path, "other")
    main, side = _repository_with_worktree(tmp_path, main_store=True)

    code, text = _run(tmp_path, side, USE_STORE, str(main))
    assert code == 0, text
    assert "redirects to" not in text

    (side / STORE_DIRECTORY_NAME).unlink()
    code, text = _run(tmp_path, side, USE_STORE, str(other))
    assert code == 0, text
    assert "They are separate records" in text


@pytest.mark.environment("symlink_privilege", reason="the project command run from a directory reached by a link")
def test_use_store_from_a_linked_directory_writes_a_redirect_discovery_follows(tmp_path: Path) -> None:
    store = _project_with_store(tmp_path)
    real = tmp_path / "real" / "x" / "y" / "b"
    real.mkdir(parents=True)
    linked = tmp_path / "linked"
    linked.symlink_to(tmp_path / "real" / "x" / "y")

    code, text = _run(tmp_path, linked / "b", USE_STORE, str(store))

    assert code == 0, text
    assert discover_store(linked / "b").directory == str((store / STORE_DIRECTORY_NAME).resolve())


def test_a_worktree_redirected_to_the_main_store_is_not_said_to_own_a_store(tmp_path: Path) -> None:
    main, side = _repository_with_worktree(tmp_path, main_store=True)
    assert _run(tmp_path, side, USE_STORE, str(main))[0] == 0

    code, text = _run(tmp_path, side, USE_MAIN_STORE)

    assert "a store of its own" not in text, text
    assert code == 0, text
