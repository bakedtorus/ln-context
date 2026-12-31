"""The store choice of an Antigravity conversation with several folders, and the record the MCP server reads it from."""

from __future__ import annotations

import json
import logging
import os
import stat
import subprocess
from pathlib import Path

import pytest

from lncontext.store import store_discovery
from lncontext.store.store_discovery import (
    ABSENT_HERE_AND_MAIN,
    ABSENT_MULTIPLE_WORKSPACE_STORES,
    ABSENT_OUTSIDE_GIT,
    ABSENT_STORE_UNREADABLE,
    STORE_DIRECTORY_NAME,
    STORE_FILE_NAME,
    StoreResolution,
    discover_store,
    founding_refused,
)
from lncontextservice.hooks import agy_workspace_binding as binding_module
from lncontextservice.hooks.agy_workspace_binding import (
    BINDING_STALE_SECONDS,
    CHOICE_ABSENT,
    CHOICE_AMBIGUOUS,
    CHOICE_FOUND,
    CHOICE_NO_WORKSPACE,
    binding_path,
    prune_stale_workspaces,
    read_agy_workspace,
    record_agy_workspace,
    resolve_workspace_store,
)

CONVERSATION = "6f0c3a52-8f0e-4c1f-9a51-0d2f6a7b8c9d"
ROOT_CONVERSATION = "0b7d1c9e-2a34-4d56-8e78-9f0a1b2c3d4e"


def _folder(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    return path


def _project(path: Path) -> Path:
    store = _folder(path / STORE_DIRECTORY_NAME)
    (store / STORE_FILE_NAME).touch()
    return path


def _broken(path: Path) -> Path:
    """A store directory that holds only a file nobody knows: a person has to look at it first."""
    (_folder(path / STORE_DIRECTORY_NAME) / "unknown.bin").write_bytes(b"?")
    return path


def _database(project: Path) -> str:
    return str((project / STORE_DIRECTORY_NAME / STORE_FILE_NAME).resolve())


# ---------------------------------------------------------------- the choice


def test_the_store_of_the_working_directory_wins_over_the_workspace_folders(tmp_path: Path) -> None:
    first, second = _project(tmp_path / "a"), _project(tmp_path / "b")
    choice = resolve_workspace_store(str(first), [str(second)])
    assert (choice.kind, choice.database_path, choice.workspace_cwd) == (CHOICE_FOUND, _database(first), str(first))


def test_a_working_directory_a_person_has_to_look_at_is_not_passed_over(tmp_path: Path) -> None:
    broken, good = _broken(tmp_path / "broken"), _project(tmp_path / "good")
    choice = resolve_workspace_store(str(broken), [str(good)])
    assert choice.kind == CHOICE_ABSENT and choice.database_path is None
    assert choice.resolution is not None and choice.resolution.absence_reason == ABSENT_STORE_UNREADABLE
    assert choice.workspace_cwd == str(broken)


@pytest.mark.parametrize("cwd", ["", "   ", "plain"])
def test_one_store_among_the_folders_is_taken(tmp_path: Path, cwd: str) -> None:
    plain, good = _folder(tmp_path / "plain"), _project(tmp_path / "good")
    choice = resolve_workspace_store(str(plain) if cwd == "plain" else cwd, [str(plain), "", str(good)])
    assert (choice.kind, choice.database_path, choice.workspace_cwd) == (CHOICE_FOUND, _database(good), str(good))


def test_one_store_is_taken_past_a_broken_folder_with_a_warning(
        tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    broken, good = _broken(tmp_path / "broken"), _project(tmp_path / "good")
    with caplog.at_level(logging.WARNING, logger=binding_module.__name__):
        choice = resolve_workspace_store("", [str(broken), str(good)])
    assert choice.found() and choice.database_path == _database(good)
    assert any(str(broken) in record.getMessage() for record in caplog.records)


def test_a_worktree_and_a_redirect_of_one_store_count_once(tmp_path: Path) -> None:
    main = _project(tmp_path / "main")
    quiet = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}
    identity = ("-c", "user.name=test", "-c", "user.email=test@example.invalid")
    for command in (("init", "-q", "-b", "main"), (*identity, "commit", "-q", "--allow-empty", "-m", "init"),
                    ("worktree", "add", "-q", str(tmp_path / "side"), "-b", "side")):
        subprocess.run(("git", *command), cwd=main, env=quiet, check=True, capture_output=True)
    linked = _folder(tmp_path / "linked")
    (linked / STORE_DIRECTORY_NAME).write_text(f"{store_discovery.REDIRECT_PREFIX}{main / STORE_DIRECTORY_NAME}\n",
                                               encoding="utf-8")
    choice = resolve_workspace_store("", [str(tmp_path / "side"), str(main), str(linked)])
    assert (choice.kind, choice.database_path) == (CHOICE_FOUND, _database(main))
    assert choice.workspace_cwd == str(tmp_path / "side"), "the first folder that led to the store"


def test_one_folder_spelled_in_two_cases_is_one_store(tmp_path: Path) -> None:
    good = _project(tmp_path / "Proj")
    other = tmp_path / "proj"
    if not other.exists():
        pytest.skip("this file system tells the two spellings apart")
    choice = resolve_workspace_store("", [str(good), str(other)])
    assert (choice.kind, choice.workspace_cwd, len(choice.candidates)) == (CHOICE_FOUND, str(good), 1)


def _seen_as(monkeypatch: pytest.MonkeyPatch, stores: dict[str, str]) -> None:
    """Discovery answers each folder with the store path given, as a file system that keeps each spelling does."""
    def discover(place: Path) -> StoreResolution:
        return StoreResolution("here", stores[str(place)], "cache", searched_from=str(place))

    monkeypatch.setattr(binding_module, "discover_store", discover)


def test_two_paths_of_one_file_are_one_store_and_two_files_stay_two(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    first, linked, second = tmp_path / "first", tmp_path / "linked", tmp_path / "second"
    first.touch()
    second.touch()
    os.link(first, linked)
    _seen_as(monkeypatch, {"/a": str(first), "/b": str(linked), "/c": str(second)})
    one = resolve_workspace_store("", ["/a", "/b"])
    assert (one.kind, one.database_path, one.workspace_cwd) == (CHOICE_FOUND, str(first), "/a")
    both = resolve_workspace_store("", ["/a", "/b", "/c"])
    assert both.kind == CHOICE_AMBIGUOUS and [each.folder for each in both.candidates] == ["/a", "/c"]


def test_paths_that_cannot_be_compared_as_files_are_compared_by_their_normal_case(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _seen_as(monkeypatch, {"/a": str(tmp_path / "Gone"), "/b": str(tmp_path / "gone")})
    monkeypatch.setattr(os.path, "normcase", str.lower)
    assert resolve_workspace_store("", ["/a", "/b"]).kind == CHOICE_FOUND
    monkeypatch.setattr(os.path, "normcase", str)
    assert resolve_workspace_store("", ["/a", "/b"]).kind == CHOICE_AMBIGUOUS


def test_several_stores_are_ambiguous_and_the_statement_names_each_and_what_to_do(tmp_path: Path) -> None:
    first, second, plain = _project(tmp_path / "a"), _project(tmp_path / "b"), _folder(tmp_path / "plain")
    choice = resolve_workspace_store(str(plain), [str(first), str(second)])
    assert choice.kind == CHOICE_AMBIGUOUS and choice.database_path is None
    assert [(one.folder, one.database_path) for one in choice.candidates] == [
        (str(first), _database(first)), (str(second), _database(second))]
    resolution = choice.resolution
    assert resolution is not None and resolution.absence_reason == ABSENT_MULTIPLE_WORKSPACE_STORES
    assert not resolution.found() and resolution.repair_first() and founding_refused(resolution.absence_reason)
    said = resolution.statement()
    for part in (str(first), str(second), _database(first), _database(second), "working directory", "project_text"):
        assert part in said
    assert "install command" not in said


def test_no_store_answers_the_broken_folder_first_then_the_working_directory_then_the_first_folder(
        tmp_path: Path) -> None:
    plain, other, broken = _folder(tmp_path / "plain"), _folder(tmp_path / "other"), _broken(tmp_path / "broken")
    halted = resolve_workspace_store(str(plain), [str(other), str(broken)])
    assert halted.kind == CHOICE_ABSENT and halted.workspace_cwd == str(broken)
    assert halted.resolution is not None and halted.resolution.absence_reason == ABSENT_STORE_UNREADABLE
    from_cwd = resolve_workspace_store(str(plain), [str(other)])
    assert from_cwd.workspace_cwd == str(plain) and from_cwd.resolution == discover_store(plain)
    from_folder = resolve_workspace_store("", [str(other), str(plain)])
    assert from_folder.workspace_cwd == str(other) and from_folder.resolution is not None
    assert from_folder.resolution.absence_reason in (ABSENT_OUTSIDE_GIT, ABSENT_HERE_AND_MAIN)


def test_a_conversation_without_folders_looks_nothing_up(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(binding_module, "discover_store", lambda place: pytest.fail(f"looked up {place}"))
    choice = resolve_workspace_store(" ", ["", "  "])
    assert choice.kind == CHOICE_NO_WORKSPACE and choice.resolution is None


# ---------------------------------------------------------------- the record


def test_a_record_is_read_back_and_replaced_whole(tmp_path: Path) -> None:
    record_agy_workspace(CONVERSATION, "/work/가", ["/work/나", "/work/b"], ROOT_CONVERSATION, runtime_root=tmp_path)
    kept = record_agy_workspace(CONVERSATION, "", ["/work/c"], ROOT_CONVERSATION, runtime_root=tmp_path, now=None)
    assert read_agy_workspace(CONVERSATION, runtime_root=tmp_path) == kept
    path = binding_path(CONVERSATION, tmp_path)
    assert [entry.name for entry in path.parent.iterdir()] == [f"{CONVERSATION}.json"], "no temporary file is left"
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_two_conversations_have_two_files_and_an_unsafe_id_stays_inside_the_directory(tmp_path: Path) -> None:
    record_agy_workspace(CONVERSATION, "/work/a", [], "", runtime_root=tmp_path)
    record_agy_workspace("../../escape", "/work/b", [], "", runtime_root=tmp_path)
    directory = binding_path(CONVERSATION, tmp_path).parent
    assert len(list(directory.iterdir())) == 2 and binding_path("../../escape", tmp_path).parent == directory
    escaped = read_agy_workspace("../../escape", runtime_root=tmp_path)
    assert escaped is not None and escaped.cwd == "/work/b"
    with pytest.raises(ValueError):
        record_agy_workspace("  ", "/work/a", [], "", runtime_root=tmp_path)


def test_a_conversation_without_folders_reads_its_root_one_step_up(tmp_path: Path) -> None:
    top = "3c2b1a09-1111-4222-8333-444455556666"
    record_agy_workspace(CONVERSATION, "", [], ROOT_CONVERSATION, runtime_root=tmp_path)
    alone = read_agy_workspace(CONVERSATION, runtime_root=tmp_path)
    assert alone is not None and not alone.names_a_folder(), "the root has no record yet"
    record_agy_workspace(ROOT_CONVERSATION, "", [], top, runtime_root=tmp_path)
    record_agy_workspace(top, "/work/top", [], "", runtime_root=tmp_path)
    one_step = read_agy_workspace(CONVERSATION, runtime_root=tmp_path)
    assert one_step is not None and not one_step.names_a_folder(), "the root's root is not read"
    record_agy_workspace(ROOT_CONVERSATION, "/work/root", ["/work/x"], top, runtime_root=tmp_path)
    found = read_agy_workspace(CONVERSATION, runtime_root=tmp_path)
    assert found is not None
    assert (found.conversation_id, found.cwd, found.workspace_paths) == (CONVERSATION, "/work/root", ("/work/x",))


def test_a_conversation_that_is_its_own_root_is_read_once(tmp_path: Path) -> None:
    record_agy_workspace(CONVERSATION, "", [], CONVERSATION, runtime_root=tmp_path)
    found = read_agy_workspace(CONVERSATION, runtime_root=tmp_path)
    assert found is not None and not found.names_a_folder()


GOOD = {"version": 1, "conversation_id": CONVERSATION, "cwd": "/work", "workspace_paths": [],
        "root_conversation_id": "", "updated_at": 1.0}


@pytest.mark.parametrize("content", [
    b"", b"{half", b"\xff\xfe", b"[]",
    json.dumps({**GOOD, "version": 2}).encode(),
    json.dumps({**GOOD, "conversation_id": ROOT_CONVERSATION}).encode(),
    json.dumps({**GOOD, "cwd": None}).encode(),
    json.dumps({**GOOD, "workspace_paths": "/work"}).encode(),
    json.dumps({**GOOD, "workspace_paths": [1]}).encode(),
    json.dumps({**GOOD, "updated_at": True}).encode(),
])
def test_a_damaged_record_is_no_record_and_is_said(
        tmp_path: Path, caplog: pytest.LogCaptureFixture, content: bytes) -> None:
    path = binding_path(CONVERSATION, tmp_path)
    path.parent.mkdir(parents=True)
    path.write_bytes(content)
    with caplog.at_level(logging.WARNING, logger=binding_module.__name__):
        assert read_agy_workspace(CONVERSATION, runtime_root=tmp_path) is None
    assert any(str(path) in record.getMessage() for record in caplog.records)
    assert path.read_bytes() == content, "reading changes nothing"
    record_agy_workspace(CONVERSATION, "/work", [], "", runtime_root=tmp_path)
    assert read_agy_workspace(CONVERSATION, runtime_root=tmp_path) is not None, "the next hook writes it anew"


def test_a_missing_record_is_none_without_a_warning(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING):
        assert read_agy_workspace(CONVERSATION, runtime_root=tmp_path) is None
    assert not caplog.records


def test_records_not_renewed_for_a_day_are_removed_when_another_is_written(tmp_path: Path) -> None:
    now = 2_000_000_000.0
    directory = _folder(binding_path(CONVERSATION, tmp_path).parent)
    ages = {"old.json": BINDING_STALE_SECONDS + 1, ".old.json.ab12.tmp": BINDING_STALE_SECONDS + 1,
            "fresh.json": BINDING_STALE_SECONDS - 1, "notes.txt": BINDING_STALE_SECONDS + 1}
    for name, age in ages.items():
        (directory / name).touch()
        os.utime(directory / name, (now - age, now - age))
    assert prune_stale_workspaces(tmp_path, now=now) == 2
    assert sorted(entry.name for entry in directory.iterdir()) == ["fresh.json", "notes.txt"]
    os.utime(directory / "fresh.json", (1.0, 1.0))
    record_agy_workspace(CONVERSATION, "/work", [], "", runtime_root=tmp_path)
    assert sorted(entry.name for entry in directory.iterdir()) == [f"{CONVERSATION}.json", "notes.txt"]
    assert prune_stale_workspaces(tmp_path / "nowhere") == 0
