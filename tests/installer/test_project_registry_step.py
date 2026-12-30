"""설치기 프로젝트 층의 «project registry» 걸음."""

from __future__ import annotations

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from lncontextservice.access.project_registry import ProjectRegistry
from lncontext.body.store_identity import StoreIdentity
from lncontext.body.store_label import SET_BY_INSTALLER, StoreLabel, read_label
from lncontextservice.installer.project_registry_step import (project_registry_step)
from lninstallbase.installer_names import AS_NEW_COPY, MOVE_FROM_OLD_PLACE
from lncontextservice.installer.store_label_step import store_label_step
from lncontext.store.sqlite_database import open_database
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME, canonical_path
from lncontext.store.store_qualification import STORE_FILE_NAME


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


def test_a_new_store_is_registered_and_a_rerun_is_the_same(tmp_path: Path) -> None:
    root = _project(tmp_path / "alpha")
    home = tmp_path / "runtime"

    first = project_registry_step(root, home)
    again = project_registry_step(root, home)

    assert first.acted is True and again.acted is False
    (entry,) = ProjectRegistry(home).entries()
    assert entry.store_id == _store_id(root)
    assert entry.store_directory == str(canonical_path(root / STORE_DIRECTORY_NAME)) and entry.name == "alpha"
    assert entry.registered_from == str(canonical_path(root))


def test_a_copied_project_is_a_question_with_two_answers(tmp_path: Path) -> None:
    home = tmp_path / "runtime"
    original = _project(tmp_path / "alpha")
    project_registry_step(original, home)
    copy = tmp_path / "beta"
    shutil.copytree(original, copy)

    asked = project_registry_step(copy, home)

    assert asked.failed is True and asked.differs is True
    assert AS_NEW_COPY in asked.action and MOVE_FROM_OLD_PLACE in asked.action
    assert len(ProjectRegistry(home).entries()) == 1


def test_as_new_copy_gives_the_copy_a_new_store_id(tmp_path: Path) -> None:
    home = tmp_path / "runtime"
    original = _project(tmp_path / "alpha")
    project_registry_step(original, home)
    copy = tmp_path / "beta"
    shutil.copytree(original, copy)

    answered = project_registry_step(copy, home, AS_NEW_COPY)

    assert answered.acted is True
    assert _store_id(copy) != _store_id(original)
    assert {entry.store_id for entry in ProjectRegistry(home).entries()} == {_store_id(copy), _store_id(original)}


def _label(root: Path) -> StoreLabel | None:
    with closing(open_database(str(root / STORE_DIRECTORY_NAME / STORE_FILE_NAME))) as connection:
        return read_label(connection)


def _copied(tmp_path: Path, name: str) -> tuple[Path, Path, Path]:
    """harbour registered, and its whole directory copied to *name*: the registry directory, harbour and the copy."""
    home, original, copy = tmp_path / "runtime", _project(tmp_path / "harbour"), tmp_path / name
    project_registry_step(original, home)
    shutil.copytree(original, copy)
    return home, original, copy


def test_as_new_copy_names_the_copy_after_its_own_directory(tmp_path: Path) -> None:
    """the new store_id comes with the new directory's name, in the store and in its registry line."""
    home, original, copy = _copied(tmp_path, "island")
    before, (kept,) = _label(original), ProjectRegistry(home).entries()
    old_id = _store_id(original)

    answered = project_registry_step(copy, home, AS_NEW_COPY, clock=lambda: 50.0)

    assert answered.acted is True and "'island'" in answered.detail
    assert _store_id(copy) != old_id == _store_id(original)
    assert _label(copy) == StoreLabel("island", 50.0, SET_BY_INSTALLER)
    names = {entry.store_id: entry.name for entry in ProjectRegistry(home).entries()}
    assert names == {old_id: "harbour", _store_id(copy): "island"}
    assert before == _label(original) and kept in ProjectRegistry(home).entries()
    again = project_registry_step(copy, home)
    assert again.acted is False and _label(copy) == StoreLabel("island", 50.0, SET_BY_INSTALLER)


def test_a_copy_s_directory_name_is_made_a_label_by_the_one_rule(tmp_path: Path) -> None:
    home, _, copy = _copied(tmp_path, "island#2")
    project_registry_step(copy, home, AS_NEW_COPY)
    label = _label(copy)
    assert label is not None and label.name == "island-2"
    assert "island-2" in {entry.name for entry in ProjectRegistry(home).entries()}


def test_a_copy_whose_directory_name_gives_no_label_keeps_the_old_one(tmp_path: Path) -> None:
    home, original, copy = _copied(tmp_path, "\u3000")  # an ideographic space: no character of a label is left
    project_registry_step(copy, home, AS_NEW_COPY)
    assert _store_id(copy) != _store_id(original) and _label(copy) == _label(original)
    assert [entry.name for entry in ProjectRegistry(home).entries()] == ["harbour", "harbour"]


def test_a_copy_of_a_store_without_a_label_table_gets_its_new_store_id_alone(tmp_path: Path) -> None:
    home, original, copy = _copied(tmp_path, "island")
    with closing(open_database(str(copy / STORE_DIRECTORY_NAME / STORE_FILE_NAME))) as connection, connection:
        connection.execute("DROP TABLE store_label")
    assert project_registry_step(copy, home, AS_NEW_COPY).acted is True
    assert _store_id(copy) != _store_id(original)
    with closing(open_database(str(copy / STORE_DIRECTORY_NAME / STORE_FILE_NAME))) as connection:
        assert connection.execute("SELECT 1 FROM sqlite_master WHERE name = 'store_label'").fetchone() is None
    assert {entry.name for entry in ProjectRegistry(home).entries()} == {"harbour", "island"}


def test_a_move_keeps_the_store_s_label(tmp_path: Path) -> None:
    """The label is the store's, so a moved store takes it along."""
    home, original, moved = _copied(tmp_path, "island")
    before = _label(original)
    assert project_registry_step(moved, home, MOVE_FROM_OLD_PLACE).acted is True
    assert _label(moved) == before and before is not None and before.name == "harbour"
    (entry,) = ProjectRegistry(home).entries()
    assert entry.name == "harbour"


def test_move_from_old_place_sets_the_old_store_aside(tmp_path: Path) -> None:
    home = tmp_path / "runtime"
    original = _project(tmp_path / "alpha")
    project_registry_step(original, home)
    moved = tmp_path / "beta"
    shutil.copytree(original, moved)

    answered = project_registry_step(moved, home, MOVE_FROM_OLD_PLACE)

    assert answered.acted is True
    assert not (original / STORE_DIRECTORY_NAME).exists()
    (entry,) = ProjectRegistry(home).entries()
    assert entry.store_directory == str(canonical_path(moved / STORE_DIRECTORY_NAME))
    assert entry.registered_from == str(canonical_path(moved))


def test_move_is_refused_while_the_old_place_is_being_written(tmp_path: Path) -> None:
    home = tmp_path / "runtime"
    original = _project(tmp_path / "alpha")
    project_registry_step(original, home)
    moved = tmp_path / "beta"
    shutil.copytree(original, moved)
    writer = sqlite3.connect(str(original / STORE_DIRECTORY_NAME / STORE_FILE_NAME), isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")
    try:
        refused = project_registry_step(moved, home, MOVE_FROM_OLD_PLACE)
    finally:
        writer.rollback()
        writer.close()

    assert refused.failed is True and refused.differs is False
    assert (original / STORE_DIRECTORY_NAME).exists()


@pytest.mark.environment("windows", reason="Windows refuses to rename a directory holding a file another handle "
                                           "has open; POSIX renames under a reader")
def test_move_is_refused_while_a_process_holds_the_old_store_open(tmp_path: Path) -> None:
    """No writer holds the lock, but a reader has the old store open: the rename is refused on Windows, the step
    ends [failed] naming the place in use, and neither the old place nor the registry changed."""
    home = tmp_path / "runtime"
    original = _project(tmp_path / "alpha")
    project_registry_step(original, home)
    before = ProjectRegistry(home).entries()
    moved = tmp_path / "beta"
    shutil.copytree(original, moved)
    reader = sqlite3.connect(str(original / STORE_DIRECTORY_NAME / STORE_FILE_NAME))
    try:
        reader.execute("SELECT count(*) FROM sqlite_master").fetchone()
        refused = project_registry_step(moved, home, MOVE_FROM_OLD_PLACE)
    finally:
        reader.close()

    assert refused.failed is True and refused.differs is False
    assert "in use" in refused.detail and MOVE_FROM_OLD_PLACE in refused.action
    assert (original / STORE_DIRECTORY_NAME).exists()
    assert ProjectRegistry(home).entries() == before
    # The refusal is a controlled end: the same move goes through once the reader let go.
    assert project_registry_step(moved, home, MOVE_FROM_OLD_PLACE).acted is True
    assert not (original / STORE_DIRECTORY_NAME).exists()


def test_a_store_whose_old_place_is_gone_is_moved_without_a_question(tmp_path: Path) -> None:
    home = tmp_path / "runtime"
    original = _project(tmp_path / "alpha")
    project_registry_step(original, home)
    moved = tmp_path / "beta"
    shutil.move(str(original), str(moved))

    result = project_registry_step(moved, home)

    assert result.acted is True and "no store is left there" in result.detail
    (entry,) = ProjectRegistry(home).entries()
    assert entry.store_directory == str(canonical_path(moved / STORE_DIRECTORY_NAME))
    assert entry.registered_from == str(canonical_path(moved))


def test_an_answer_without_two_live_copies_is_ignored_and_said(tmp_path: Path) -> None:
    root = _project(tmp_path / "alpha")

    result = project_registry_step(root, tmp_path / "runtime", AS_NEW_COPY)

    assert result.acted is True and "ignored" in result.detail


def test_the_two_answers_together_are_a_usage_error(tmp_path: Path) -> None:
    import io

    from lninstaller.cli import main
    from lninstallbase.installer_names import PROJECT_VERB

    root = tmp_path / "alpha"
    root.mkdir()
    sink = io.StringIO()

    assert main([PROJECT_VERB, AS_NEW_COPY, MOVE_FROM_OLD_PLACE], sink, cwd=root) == 2
    assert main([AS_NEW_COPY], io.StringIO(), cwd=root) == 2
    assert not (root / STORE_DIRECTORY_NAME).exists()


def _listing(root: Path) -> list:
    return sorted(path.name for path in (root / STORE_DIRECTORY_NAME).iterdir())


def test_registering_a_closed_store_makes_no_file_beside_it_here_or_at_the_old_place(tmp_path: Path) -> None:
    """the step reads its own store and an old place's store by the one read-only rule."""
    home = tmp_path / "runtime"
    original = _project(tmp_path / "alpha")
    assert "store.sqlite3-wal" not in _listing(original)
    before = _listing(original)

    project_registry_step(original, home)
    copy = tmp_path / "beta"
    shutil.copytree(original, copy)
    asked = project_registry_step(copy, home)

    assert asked.failed is True and asked.differs is True
    assert _listing(original) == before
    assert _listing(copy) == before
