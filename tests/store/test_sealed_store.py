"""A store whose revision text another edition sealed is refused before it is opened, and nothing beside it changes.

The seal is the table ``item_revision_text`` in the store file. Each case makes such a file and goes through one door
that would open or write the store; the directory's names and bytes are compared before and after.
"""

from __future__ import annotations

import io
import logging
import sqlite3
from pathlib import Path
from typing import Dict

import pytest

from lncontext.store.sealed_store import REVISION_TEXT_TABLE_NAME, sealed_store_file
from lncontext.store.store_discovery import ABSENT_EXTERNAL_STORE, STORE_DIRECTORY_NAME, discover_store
from lncontext.store.store_qualification import (
    LOCAL_STORE_MARKER_NAME,
    QUALIFICATION_EXTERNAL,
    QUALIFICATION_LOCAL,
    STORE_FILE_NAME,
    external_store_refusal,
    marker_document_text,
    qualify_store_directory,
)
from lncontextservice.hooks.hook_site import site_from_payload_cwd
from lncontextservice.installer.index_form_step import HeldStore, index_form_outcomes
from lncontextservice.installer.stage_definition_step import stage_definition_outcome
from lncontextservice.installer.store_label_step import store_label_step
from lninstallbase.install_outcome import STATE_SKIPPED
from lninstallbase.installer_names import PROJECT_VERB
from lninstaller import cli


def _project(root: Path, table: str = REVISION_TEXT_TABLE_NAME, journal: str = "WAL") -> Path:
    site = root / "project" / STORE_DIRECTORY_NAME
    site.mkdir(parents=True)
    (site / LOCAL_STORE_MARKER_NAME).write_text(marker_document_text(), encoding="utf-8")
    connection = sqlite3.connect(site / STORE_FILE_NAME)
    connection.execute(f"PRAGMA journal_mode = {journal}")
    connection.execute(f"CREATE TABLE {table} (row_no INTEGER PRIMARY KEY, sealed BLOB)")
    connection.commit()
    connection.close()
    return site.parent


def _held(project: Path) -> Dict[str, bytes]:
    return {one.name: one.read_bytes() for one in (project / STORE_DIRECTORY_NAME).iterdir()}


def _says_cause_and_remedy(said: str) -> None:
    assert "keeps its revision text sealed" in said and "nothing was created or changed" in said
    assert "work with the ln-context edition that sealed it" in said and "To use a plain-text store here" in said


@pytest.mark.parametrize("journal", ["WAL", "DELETE"])
def test_discovery_stops_at_a_sealed_store_and_leaves_the_directory_as_it_is(tmp_path: Path, journal: str) -> None:
    project = _project(tmp_path, journal=journal)
    before = _held(project)
    qualification = qualify_store_directory(project / STORE_DIRECTORY_NAME)
    assert qualification.kind == QUALIFICATION_EXTERNAL and qualification.halting()
    resolution = discover_store(project)
    assert not resolution.found() and resolution.absence_reason == ABSENT_EXTERNAL_STORE and resolution.repair_first()
    _says_cause_and_remedy(resolution.statement())
    assert _held(project) == before


def test_a_seal_still_in_the_wal_is_seen_and_the_database_and_wal_do_not_change(tmp_path: Path) -> None:
    project = _project(tmp_path, table="kept")
    site = project / STORE_DIRECTORY_NAME
    owner = sqlite3.connect(site / STORE_FILE_NAME)
    try:
        owner.execute("PRAGMA wal_autocheckpoint = 0")
        owner.execute(f"CREATE TABLE {REVISION_TEXT_TABLE_NAME} (row_no INTEGER PRIMARY KEY)")
        owner.commit()
        before = {name: held for name, held in _held(project).items() if not name.endswith("-shm")}
        assert f"{STORE_FILE_NAME}-wal" in before
        assert sealed_store_file(site / STORE_FILE_NAME)
        assert {name: held for name, held in _held(project).items() if not name.endswith("-shm")} == before
    finally:
        owner.close()


def test_a_plain_an_empty_and_an_unreadable_file_are_not_called_sealed(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    plain = _project(tmp_path, table="kept") / STORE_DIRECTORY_NAME
    assert qualify_store_directory(plain).kind == QUALIFICATION_LOCAL and external_store_refusal(plain) is None
    empty = tmp_path / "empty.sqlite3"
    empty.touch()
    assert not sealed_store_file(empty) and not sealed_store_file(tmp_path / "missing.sqlite3")
    junk = tmp_path / "junk.sqlite3"
    junk.write_bytes(b"not a database, " * 64)
    with caplog.at_level(logging.WARNING):
        assert not sealed_store_file(junk)
    assert "seal_unread" in caplog.text


def test_a_hook_does_not_stand_and_the_log_says_why(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    project = _project(tmp_path)
    before = _held(project)
    with caplog.at_level(logging.WARNING):
        assert site_from_payload_cwd(str(project), "S", namespace="claude", global_reminder_policy=False) is None
    _says_cause_and_remedy(caplog.text)
    assert _held(project) == before


def test_the_project_command_is_refused_with_exit_1_and_writes_nothing(tmp_path: Path) -> None:
    project = _project(tmp_path)
    before = _held(project)
    sink = io.StringIO()
    code = cli.main([PROJECT_VERB], sink=sink, cwd=project, home=tmp_path / "home", run_log_directory=tmp_path / "logs")
    assert code == 1, sink.getvalue()
    _says_cause_and_remedy(" ".join(sink.getvalue().split()))
    assert _held(project) == before
    assert [one.name for one in project.iterdir()] == [STORE_DIRECTORY_NAME]


def test_the_steps_that_visit_registered_stores_skip_a_sealed_one_and_say_why(tmp_path: Path) -> None:
    project = _project(tmp_path)
    site = project / STORE_DIRECTORY_NAME
    before = _held(project)

    def never_opened(store: HeldStore):  # type: ignore[no-untyped-def]
        raise AssertionError(f"{store.directory} was opened")

    stages = stage_definition_outcome(site)
    (index,) = index_form_outcomes([HeldStore(site, "http://127.0.0.1:9", "registry one")], never_opened)
    label = store_label_step(project)
    assert stages.state == STATE_SKIPPED and index.state == STATE_SKIPPED and not label.acted
    for said in (stages.why, index.why, label.detail):
        _says_cause_and_remedy(said)
    assert _held(project) == before
