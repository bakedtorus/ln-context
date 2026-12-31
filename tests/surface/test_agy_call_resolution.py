"""Where one Antigravity tool call goes: its conversation's store, a refusal that names the folder, or no answer here."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import pytest
from git_layouts import repository, stand_store

from lncontextservice.access.direct_owner_client import DynamicRoute
from lncontextservice.hooks import agy_workspace_binding
from lncontextservice.hooks.agy_workspace_binding import binding_path, record_agy_workspace
from lncontextservice.surface import mcp_server

CONVERSATION = "6f0c3a52-8f0e-4c1f-9a51-0d2f6a7b8c9d"
ROOT_CONVERSATION = "0b7d1c9e-2a34-4d56-8e78-9f0a1b2c3d4e"


def _message(conversation: Any = CONVERSATION) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {
        "name": "get_nodes", "arguments": {"node_nos": [1]},
        "_meta": {"antigravity.google/conversation_id": conversation}}}


def _refusal(answer: Any) -> Dict[str, Any]:
    assert isinstance(answer, dict) and answer["id"] == 7 and answer["result"]["isError"] is True
    surface = json.loads(answer["result"]["content"][0]["text"])
    assert surface["ok"] is False
    fault: Dict[str, Any] = surface["rejection"]["faults"][0]
    assert fault["code"] == "NOT_RECOVERABLE" and fault["reason_tag"] == "store_absent"
    return fault


def test_a_recorded_conversation_goes_to_its_store(tmp_path: Path) -> None:
    store = stand_store(tmp_path / "프로젝트 a").resolve()
    record_agy_workspace(CONVERSATION, "", [str(tmp_path / "프로젝트 a")], "", runtime_root=tmp_path)
    assert mcp_server._resolve_agy_call(_message(), tmp_path) == DynamicRoute(
        CONVERSATION, str(store / "store.sqlite3"), str(tmp_path / "프로젝트 a"))


@pytest.mark.parametrize("message", [
    _message("not-a-uuid"), _message(CONVERSATION.upper()), _message(None), _message(3),
    {"id": 7, "method": "tools/call"}, {"id": 7, "method": "tools/call", "params": []},
    {"id": 7, "method": "tools/call", "params": {"_meta": {"claudecode/toolUseId": "t-1"}}},
])
def test_a_call_without_a_canonical_conversation_id_reads_no_record(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, message: Dict[str, Any]) -> None:
    monkeypatch.setattr(mcp_server, "read_agy_workspace", lambda *a, **k: pytest.fail("read a record"))
    assert mcp_server._resolve_agy_call(message, tmp_path) is None


@pytest.mark.parametrize("root", [ROOT_CONVERSATION, CONVERSATION])
def test_a_conversation_with_no_folder_open_is_told_to_open_one_unless_the_server_stands_on_a_store(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, root: str) -> None:
    stand = tmp_path / "stand"
    stand.mkdir()
    monkeypatch.chdir(stand)
    record_agy_workspace(CONVERSATION, "", [], root, runtime_root=tmp_path)
    fault = _refusal(mcp_server._resolve_agy_call(_message(), tmp_path))
    assert fault["absence_tag"] == "no_workspace_folder" and "remedy_command" not in fault
    for part in ("no workspace folder is open", str(stand), "Open the project's folder", "start a conversation"):
        assert part in fault["detail"]
    stand_store(stand)
    assert mcp_server._resolve_agy_call(_message(), tmp_path) is None, "the store here serves it, as before"


@pytest.mark.parametrize("damaged", [False, True])
def test_a_conversation_the_hooks_did_not_record_is_told_so_unless_the_server_stands_on_a_store(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, damaged: bool) -> None:
    stand = tmp_path / "stand"
    stand.mkdir()
    monkeypatch.chdir(stand)
    if damaged:
        record_agy_workspace(CONVERSATION, str(stand), [], "", runtime_root=tmp_path)
        binding_path(CONVERSATION, tmp_path).write_bytes(b"{half")
    fault = _refusal(mcp_server._resolve_agy_call(_message(), tmp_path))
    assert fault["absence_tag"] == "workspace_not_recorded" and "remedy_command" not in fault
    for part in ("hooks", str(stand), "python -m lninstaller", "new conversation", "open one"):
        assert part in fault["detail"]
    stand_store(stand)
    assert mcp_server._resolve_agy_call(_message(), tmp_path) is None, "the store here serves it, as before"


def test_a_child_conversation_goes_where_its_root_does_under_its_own_name(tmp_path: Path) -> None:
    stand_store(tmp_path / "a")
    record_agy_workspace(ROOT_CONVERSATION, str(tmp_path / "a"), [], "", runtime_root=tmp_path)
    record_agy_workspace(CONVERSATION, "", [], ROOT_CONVERSATION, runtime_root=tmp_path)
    route = mcp_server._resolve_agy_call(_message(), tmp_path)
    assert isinstance(route, DynamicRoute) and route.conversation_id == CONVERSATION


def test_several_stores_are_refused_with_the_folders_and_what_to_do(tmp_path: Path) -> None:
    folders = [tmp_path / "a", tmp_path / "b"]
    stores = [stand_store(folder).resolve() for folder in folders]
    record_agy_workspace(CONVERSATION, "", [str(folder) for folder in folders], "", runtime_root=tmp_path)
    fault = _refusal(mcp_server._resolve_agy_call(_message(), tmp_path))
    assert fault["absence_tag"] == "multiple_workspace_stores" and "remedy_command" not in fault
    for part in (*map(str, folders), *map(str, stores), "working directory", "project_text"):
        assert part in fault["detail"]


@pytest.mark.parametrize("in_git", [False, True])
def test_a_project_without_a_store_is_refused_with_its_own_folder_and_command(tmp_path: Path, in_git: bool) -> None:
    folder = tmp_path / "new project"
    if in_git:
        repository(folder)
    else:
        folder.mkdir()
    record_agy_workspace(CONVERSATION, "", [str(folder)], "", runtime_root=tmp_path)
    fault = _refusal(mcp_server._resolve_agy_call(_message(), tmp_path))
    assert fault["absence_tag"].startswith("no_store_here") and str(folder.resolve()) in fault["detail"]
    assert f"'{folder}'" in fault["remedy_command"] and fault["remedy_command"].endswith("project")


def test_a_folder_to_look_at_first_is_refused_with_no_command(tmp_path: Path) -> None:
    broken = tmp_path / "broken" / ".ln_context"
    broken.mkdir(parents=True)
    (broken / "unknown.bin").write_bytes(b"?")
    stand_store(tmp_path / "good")
    record_agy_workspace(CONVERSATION, str(broken.parent), [str(tmp_path / "good")], "", runtime_root=tmp_path)
    fault = _refusal(mcp_server._resolve_agy_call(_message(), tmp_path))
    assert fault["absence_tag"] == "store_directory_unreadable" and str(broken.resolve()) in fault["detail"]
    assert "remedy_command" not in fault


def test_the_choice_is_the_hook_s_own_function() -> None:
    assert mcp_server.resolve_workspace_store is agy_workspace_binding.resolve_workspace_store
