"""The index form file — absent is form 1, a known form is read, anything else fails loudly."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from lncontext.search.index_form import (
    INDEX_FORM_FILE,
    LEGACY_FORM,
    ONE_PIECE_FORM,
    INDEX_FORM_STATE_CURRENT,
    INDEX_FORM_STATE_MIGRATION_PENDING,
    IndexFormReader,
    IndexFormUnreadable,
    index_form_state,
    read_index_form,
    write_index_form,
)


def test_an_index_without_the_file_is_form_1(tmp_path: Path) -> None:
    assert read_index_form(tmp_path) == LEGACY_FORM
    assert read_index_form(tmp_path / "not-made-yet") == LEGACY_FORM


def test_a_written_form_is_read_back(tmp_path: Path) -> None:
    path = write_index_form(tmp_path / "index", ONE_PIECE_FORM)
    assert path.name == INDEX_FORM_FILE
    assert read_index_form(tmp_path / "index") == ONE_PIECE_FORM


@pytest.mark.parametrize("text", ['{"form": 3}', '{"form": true}', '{"form": "2"}', '{}', '[2]', 'not json'])
def test_a_form_this_code_does_not_know_fails_with_the_file_and_the_installer(tmp_path: Path, text: str) -> None:
    """Reading it as form 1 would build pieces of the wrong shape into an index that says otherwise."""
    (tmp_path / INDEX_FORM_FILE).write_text(text, encoding="utf-8")
    with pytest.raises(IndexFormUnreadable) as refused:
        read_index_form(tmp_path)
    assert str(tmp_path / INDEX_FORM_FILE) in str(refused.value)
    assert "lninstaller" in str(refused.value)


def test_writing_an_unknown_form_is_refused_and_writes_nothing(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        write_index_form(tmp_path, 7)
    assert not (tmp_path / INDEX_FORM_FILE).exists()


def test_the_reader_follows_a_form_written_while_it_runs(tmp_path: Path) -> None:
    """A running server reads the installer's new form on its next write, without a restart."""
    reader = IndexFormReader(tmp_path)
    assert reader() == LEGACY_FORM
    write_index_form(tmp_path, ONE_PIECE_FORM)
    assert reader() == ONE_PIECE_FORM
    assert reader() == ONE_PIECE_FORM


def test_the_reader_reads_again_when_the_file_changes(tmp_path: Path) -> None:
    write_index_form(tmp_path, ONE_PIECE_FORM)
    reader = IndexFormReader(tmp_path)
    assert reader() == ONE_PIECE_FORM
    write_index_form(tmp_path, LEGACY_FORM)
    path = tmp_path / INDEX_FORM_FILE
    later = os.stat(path).st_mtime_ns + 1_000_000
    os.utime(path, ns=(later, later))
    assert reader() == LEGACY_FORM
    (tmp_path / INDEX_FORM_FILE).write_text('{"form": 9}', encoding="utf-8")
    with pytest.raises(IndexFormUnreadable):
        reader()


def test_the_status_word_says_migration_pending_for_form_1_and_current_for_form_2() -> None:
    """«이행 대기» stands in the status as a word, not only as the number."""
    assert index_form_state(LEGACY_FORM) == INDEX_FORM_STATE_MIGRATION_PENDING == "migration_pending"
    assert index_form_state(ONE_PIECE_FORM) == INDEX_FORM_STATE_CURRENT == "current"
