"""The conftest write guard names only parents below the repository root.

A checkout under ``…/.claude/worktrees/…`` must still write inside itself (``test_runs``); the repository's own
``.claude`` and ``.codex`` directories stay guarded, wherever the checkout stands. A relative name with a ``dir_fd``
is judged under the directory that descriptor holds, not under the working directory.
"""

from __future__ import annotations

import contextlib
import os
import shutil
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest


@pytest.fixture
def conftest(request: pytest.FixtureRequest) -> ModuleType:
    """``tests/conftest.py`` as pytest loaded it.

    The top-level name ``conftest`` holds whichever directory's conftest was collected last, so ``import conftest``
    answers another file in a run that collects the subdirectories first. The plugin manager keeps each by its file.
    """
    wanted = Path(__file__).with_name("conftest.py").resolve()
    for plugin in request.config.pluginmanager.get_plugins():
        loaded = getattr(plugin, "__file__", None)
        if isinstance(plugin, ModuleType) and loaded is not None and Path(loaded).resolve() == wanted:
            return plugin
    raise AssertionError(f"{wanted} is not among pytest's plugins")


def test_a_checkout_under_a_claude_directory_writes_inside_itself_and_still_guards_its_own(
        conftest: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "home" / ".claude" / "worktrees" / "agent-x"
    monkeypatch.setattr(conftest, "_REPOSITORY_ROOT", root)
    assert conftest._protected_by(root / "test_runs" / "x") is None
    assert conftest._protected_by(root / ".claude" / "settings.json") == root / ".claude"
    assert conftest._protected_by(root / ".codex" / "x") == root / ".codex"
    assert conftest._protected_by(root / ".claude.json") == root / ".claude.json"


@contextlib.contextmanager
def _opened(directory: Path) -> Iterator[int]:
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        yield descriptor
    finally:
        os.close(descriptor)


@pytest.mark.environment("posix", reason="os functions take a dir_fd")
def test_a_guarded_name_under_a_temporary_directory_s_dir_fd_is_free(
        conftest: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(conftest._REPOSITORY_ROOT)        # the working directory the guard once judged from
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    (home / ".claude" / "settings.json").write_text("{}", encoding="utf-8")
    (home / ".claude.json").write_text("{}", encoding="utf-8")
    with _opened(home) as descriptor:
        os.replace(".claude.json", ".codex", src_dir_fd=descriptor, dst_dir_fd=descriptor)
        os.unlink(".codex", dir_fd=descriptor)
    assert not (home / ".claude.json").exists() and not (home / ".codex").exists()
    (home / ".claude.json").write_text("{}", encoding="utf-8")
    shutil.rmtree(home)
    assert not home.exists()


@pytest.mark.environment("posix", reason="os functions take a dir_fd")
def test_a_guarded_place_reached_through_a_dir_fd_is_still_refused(
        conftest: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _opened(conftest._REPOSITORY_ROOT) as descriptor:      # judged only: nothing is written at the real root
        monkeypatch.chdir(tmp_path)
        with pytest.raises(AssertionError, match="real config"):
            conftest._refuse(".claude.json", dir_fd=descriptor)

    # the operations themselves, on a stand-in repository and a stand-in home reached through a symbolic link
    root, real_home, linked_home = tmp_path / "repository", tmp_path / "real-home", tmp_path / "home"
    root.mkdir()
    (root / "plain").write_text("kept", encoding="utf-8")
    (real_home / ".claude").mkdir(parents=True)
    (real_home / ".claude" / "settings.json").write_text("kept", encoding="utf-8")
    linked_home.symlink_to(real_home, target_is_directory=True)
    monkeypatch.setattr(conftest, "_REPOSITORY_ROOT", root)
    monkeypatch.setattr(conftest, "_PROTECTED", (linked_home / ".claude",))
    with _opened(root) as at_root, _opened(linked_home / ".claude") as at_claude, _opened(tmp_path) as at_free:
        for write in (lambda: os.mkdir(".claude.json", dir_fd=at_root),
                      lambda: os.replace("plain", ".claude.json", src_dir_fd=at_root, dst_dir_fd=at_root),
                      lambda: os.rename("settings.json", "taken", src_dir_fd=at_claude, dst_dir_fd=at_free),
                      lambda: os.unlink("settings.json", dir_fd=at_claude)):
            with pytest.raises(AssertionError, match="real config"):
                write()
    assert [one.name for one in root.iterdir()] == ["plain"]
    assert (real_home / ".claude" / "settings.json").read_text(encoding="utf-8") == "kept"


def test_a_dir_fd_whose_directory_the_system_does_not_tell_is_judged_from_the_working_directory(
        conftest: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert conftest._directory_of(-1) is None
    monkeypatch.setattr(conftest, "_REPOSITORY_ROOT", tmp_path)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(AssertionError, match="real config"):
        conftest._refuse(".claude.json", dir_fd=-1)
