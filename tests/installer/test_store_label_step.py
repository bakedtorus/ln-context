"""설치기 프로젝트 층의 «store label» 걸음."""

from __future__ import annotations

from pathlib import Path

from lncontext.body.schema import install_schema
from lncontext.body.store_label import read_label, rename_label
from lncontextservice.installer.store_label_step import store_label_step
from lncontext.store.sqlite_database import open_database
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME
from lncontext.store.store_qualification import STORE_FILE_NAME


def _site(root: Path) -> Path:
    site = root / STORE_DIRECTORY_NAME
    site.mkdir(parents=True)
    return site


def _label_of(root: Path) -> str:
    connection = open_database(str(root / STORE_DIRECTORY_NAME / STORE_FILE_NAME))
    try:
        label = read_label(connection)
        assert label is not None
        return label.name
    finally:
        connection.close()


def test_an_empty_store_is_named_after_its_directory(tmp_path: Path) -> None:
    root = tmp_path / "my_project"
    _site(root)

    result = store_label_step(root, clock=lambda: 5.0)

    assert result.acted is True
    assert _label_of(root) == "my_project"


def test_a_named_store_is_not_overwritten_on_the_next_run(tmp_path: Path) -> None:
    root = tmp_path / "my_project"
    _site(root)
    store_label_step(root)
    connection = open_database(str(root / STORE_DIRECTORY_NAME / STORE_FILE_NAME))
    try:
        install_schema(connection)
        connection.execute("BEGIN IMMEDIATE")
        rename_label(connection, "renamed", "console", 6.0)
        connection.commit()
    finally:
        connection.close()

    again = store_label_step(root)

    assert again.acted is False
    assert "renamed" in again.detail
    assert _label_of(root) == "renamed"


def test_separators_in_the_directory_name_become_dashes(tmp_path: Path) -> None:
    root = tmp_path / "a#b"
    _site(root)

    result = store_label_step(root)

    assert result.acted is True
    assert "changed to -" in result.detail
    assert _label_of(root) == "a-b"


def test_a_project_of_another_server_is_not_written(tmp_path: Path) -> None:
    root = tmp_path / "other_server"
    site = _site(root)
    (site / "connection.json").write_text("{}", encoding="utf-8")

    result = store_label_step(root)

    assert result.acted is False
    assert "connection.json" in result.detail
    assert not (site / STORE_FILE_NAME).exists()


def test_a_place_without_a_store_directory_is_not_written(tmp_path: Path) -> None:
    root = tmp_path / "nothing_here"
    root.mkdir()

    result = store_label_step(root)

    assert result.acted is False
