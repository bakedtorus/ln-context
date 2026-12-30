"""A store directory another server owns is refused with the cause and the remedy, and nothing in it changes.

``connection.json`` or ``managed_by.json`` in a project's ``.ln_context/`` says the records belong to a server. Each case
puts the file there and goes through one door that would open or write the store.
"""

from __future__ import annotations

import io
import logging
import sqlite3
from pathlib import Path
from typing import Callable, Dict

import pytest

from lncontext.search.embedding_codec import open_cache_connection
from lncontext.store.external_store_marker import EXTERNAL_MARKER_NAMES, ExternalStoreError, external_marker_in
from lncontext.store.sqlite_database import open_database
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME
from lncontext.store.store_qualification import CACHE_FILE_NAME, STORE_FILE_NAME
from lncontextservice.hooks.hook_site import site_from_payload_cwd
from lninstallbase.installer_names import PROJECT_VERB
from lninstaller import cli

MARKERS = pytest.mark.parametrize("marker", EXTERNAL_MARKER_NAMES)


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A project whose ``.ln_context`` holds a real database file."""
    directory = tmp_path / "project" / STORE_DIRECTORY_NAME
    directory.mkdir(parents=True)
    connection = sqlite3.connect(directory / STORE_FILE_NAME)
    connection.execute("CREATE TABLE kept (x)")
    connection.close()
    return directory.parent


def _held(project: Path) -> Dict[str, bytes]:
    return {one.name: one.read_bytes() for one in (project / STORE_DIRECTORY_NAME).iterdir()}


def _says_cause_and_remedy(said: str, marker: str) -> None:
    assert marker in said
    assert "opens local stores only" in said and "nothing was created or changed" in said
    assert "To use a local store here" in said


@MARKERS
@pytest.mark.parametrize("opening", [
    lambda directory: open_database(str(directory / STORE_FILE_NAME)),
    lambda directory: open_cache_connection(str(directory / CACHE_FILE_NAME), ()),
], ids=["store", "embedding-cache"])
def test_no_database_beside_the_marker_is_opened(
    project: Path, marker: str, opening: Callable[[Path], sqlite3.Connection],
) -> None:
    (project / STORE_DIRECTORY_NAME / marker).write_text("{}", encoding="utf-8")
    before = _held(project)
    with pytest.raises(ExternalStoreError) as refused:
        opening(project / STORE_DIRECTORY_NAME)
    _says_cause_and_remedy(str(refused.value), marker)
    assert _held(project) == before


@MARKERS
def test_a_hook_does_not_stand_and_the_log_says_why(
    project: Path, marker: str, caplog: pytest.LogCaptureFixture,
) -> None:
    (project / STORE_DIRECTORY_NAME / marker).write_text("{}", encoding="utf-8")
    before = _held(project)
    with caplog.at_level(logging.WARNING):
        assert site_from_payload_cwd(str(project), "S", namespace="claude", global_reminder_policy=False) is None
    _says_cause_and_remedy(caplog.text, marker)
    assert _held(project) == before


@MARKERS
def test_the_project_command_founds_nothing_and_says_why(project: Path, tmp_path: Path, marker: str) -> None:
    (project / STORE_DIRECTORY_NAME / marker).write_text("{}", encoding="utf-8")
    before = _held(project)
    sink = io.StringIO()
    code = cli.main([PROJECT_VERB], sink=sink, cwd=project, home=tmp_path / "home", run_log_directory=tmp_path / "logs")
    assert code == 1, sink.getvalue()
    _says_cause_and_remedy(" ".join(sink.getvalue().split()), marker)
    assert _held(project) == before
    assert not (project / "CLAUDE.md").exists() and not (project / "AGENTS.md").exists()


def test_a_directory_without_a_marker_opens(project: Path) -> None:
    assert external_marker_in(project / STORE_DIRECTORY_NAME) is None
    open_database(str(project / STORE_DIRECTORY_NAME / STORE_FILE_NAME)).close()
