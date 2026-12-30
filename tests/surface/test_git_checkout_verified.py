"""Actual Git regressions for main worktree identity."""
from pathlib import Path

import pytest

from environment_plugin import skip_unless
from git_layouts import git, repository, stand_store, worktree_of

from lncontextservice.hooks.hook_site import HookSite
from lninstaller.cli import main as installer_main
from lnportableio.git_checkout import main_checkout_of
from lncontext.store.store_discovery import ABSENT_GIT_UNASKED, discover_store


def separate(tmp_path: Path, name: str = "project") -> tuple[Path, Path]:
    project = repository(tmp_path / name)
    metadata = tmp_path / "metadata" / "git-data"
    metadata.parent.mkdir()
    git(project, "init", "--separate-git-dir", str(metadata))
    return project, metadata


# Names with a newline or a trailing space exist only where the file system can hold them.
_POSIX_NAMES = pytest.mark.environment("posix", reason="Windows file names cannot hold a newline or a trailing space")


@pytest.mark.parametrize("name", ["project", pytest.param("공백 project ", marks=_POSIX_NAMES),
                                  pytest.param("line\nbreak\n", marks=_POSIX_NAMES)])
@pytest.mark.parametrize("declared", [False, True])
@pytest.mark.parametrize("place", ["deep", "alias"])
def test_separate_git_directory_never_selects_metadata_parent(
    tmp_path: Path, name: str, declared: bool, place: str,
) -> None:
    project, metadata = separate(tmp_path, name)
    if declared:
        git(project, "config", "core.worktree", str(project))
    store = stand_store(project)
    competitor = stand_store(metadata.parent)
    before = sorted(competitor.iterdir())
    cwd = deep = project / "src"
    deep.mkdir()
    if place == "alias":
        # Only the alias needs a link; the plain place is judged on every platform.
        skip_unless("symlink_privilege", reason="plants a symbolic link")
        cwd = tmp_path / "alias"
        cwd.symlink_to(deep, target_is_directory=True)
    resolution = discover_store(cwd)
    assert resolution.directory == str(store.resolve())
    assert main_checkout_of(cwd).main_checkout == project.resolve()
    hook = HookSite.beneath(str(cwd))
    assert hook is not None and Path(hook.database_path()).parent == store.resolve()
    assert sorted(competitor.iterdir()) == before


@pytest.mark.environment("posix", reason="Windows file names cannot hold a newline or a trailing space")
@pytest.mark.parametrize("declared", [False, True])
def test_separate_linked_worktree_requires_verifiable_main(
    tmp_path: Path, declared: bool,
) -> None:
    project, metadata = separate(tmp_path, "공백\nproject\n")
    if declared:
        # Relative core.worktree is relative to the Git directory itself.
        git(project, "config", "core.worktree", "../../" + project.name)
    side = worktree_of(project, tmp_path / "side\nworktree")
    stand_store(project)
    competitor = stand_store(metadata.parent)
    result = main_checkout_of(side)
    if declared:
        assert result.main_checkout == project.resolve()
        assert discover_store(side).main_checkout == str(project.resolve())
    else:
        assert result.unasked() and result.detail
        assert discover_store(side).absence_reason == ABSENT_GIT_UNASKED
        assert HookSite.beneath(str(side)) is None
        assert installer_main(["project"], cwd=side, home=tmp_path / "home") == 1
        assert not (side / ".ln_context").exists()
    assert sorted(path.name for path in competitor.iterdir()) == ["store.sqlite3"]


@pytest.mark.environment("posix", reason="Windows file names cannot hold a newline or a trailing space")
def test_normal_linked_worktree_preserves_newline_main_path(tmp_path: Path) -> None:
    project = repository(tmp_path / "main\n")
    side = worktree_of(project, tmp_path / "side")
    assert main_checkout_of(side).main_checkout == project.resolve()


def test_broken_git_pointer_is_unasked_not_initializable(tmp_path: Path) -> None:
    project, metadata = separate(tmp_path)
    metadata.rename(metadata.with_name("missing"))
    assert main_checkout_of(project).unasked()
    assert installer_main(["project"], cwd=project, home=tmp_path / "home") == 1
    assert not (project / ".ln_context").exists()


def test_bare_repository_is_not_a_main_checkout(tmp_path: Path) -> None:
    bare = tmp_path / "bare"
    bare.mkdir()
    git(bare, "init", "--bare")
    assert main_checkout_of(bare).unasked()


def test_replaced_main_git_pointer_does_not_select_competing_store(tmp_path: Path) -> None:
    project, metadata = separate(tmp_path)
    git(project, "config", "core.worktree", str(project))
    side = worktree_of(project, tmp_path / "side")
    other = repository(tmp_path / "other")
    stand_store(project)
    # Git for Windows hides this pointer and Windows will not overwrite a hidden file in place; the product reads
    # its content only, so the pointer is removed and written anew on every platform.
    (project / ".git").unlink()
    (project / ".git").write_text("gitdir: " + str(other / ".git") + "\n", encoding="utf-8")
    assert main_checkout_of(side).unasked()
    assert discover_store(side).absence_reason == ABSENT_GIT_UNASKED
    assert metadata.exists()


def test_timeout_never_becomes_outside_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess

    from lnportableio import git_checkout

    def timeout(*args: object, **kwargs: object) -> None:
        raise subprocess.TimeoutExpired("git", 5)

    monkeypatch.setattr(git_checkout.subprocess, "run", timeout)
    result = main_checkout_of(tmp_path)
    assert result.unasked()
    assert "did not answer" in result.detail
