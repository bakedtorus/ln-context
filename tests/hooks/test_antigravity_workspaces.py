"""The Antigravity hook of a conversation with several folders: the store it stands on and the record it leaves."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

import pytest
from hook_stage import HookStage

from lncontextservice.caller_names import AGY_NAMESPACE
from lncontextservice.hooks import agy_workspace_binding, antigravity, hook_entry
from lncontextservice.hooks.agy_workspace_binding import read_agy_workspace
from lncontextservice.hooks.hook_entry import run_hook
from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.hooks.hook_payload import HookPayload
from lncontextservice.hooks.hook_site import HookSite
from lncontextservice.surface.session_state import SessionKey

CONVERSATION = "6f0c3a52-8f0e-4c1f-9a51-0d2f6a7b8c9d"
CHILD = "0b7d1c9e-2a34-4d56-8e78-9f0a1b2c3d4e"


@pytest.fixture()
def stages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[List[HookStage]]:
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    built = [HookStage(tmp_path / name) for name in ("a", "b")]
    try:
        yield built
    finally:
        for one in built:
            one.close()


@pytest.fixture()
def sites(monkeypatch: pytest.MonkeyPatch) -> List[HookSite]:
    """The stores the hook's body was called on; the body itself is covered elsewhere."""
    met: List[HookSite] = []

    def handle(site: HookSite, payload: HookPayload, journal: HookJournal) -> bool:
        met.append(site)
        print(json.dumps({}))
        return True

    monkeypatch.setattr(antigravity, "handle", handle)
    return met


def _run(monkeypatch: pytest.MonkeyPatch, event: str = "PreToolUse", **fields: Any) -> None:
    monkeypatch.setattr(hook_entry, "reconfigure_stdio_utf8", lambda: None)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"hookEventName": event, **fields})))
    assert antigravity.main() == 0


def _recorded(tmp_path: Path, conversation: str = CONVERSATION) -> Optional[Dict[str, Any]]:
    found = read_agy_workspace(conversation, runtime_root=tmp_path / "runtime-home")
    return None if found is None else {"cwd": found.cwd, "paths": found.workspace_paths,
                                       "root": found.root_conversation_id}


def test_parse_keeps_the_folders_and_the_root_and_drops_what_is_no_path() -> None:
    payload = antigravity.parse(json.dumps({"workspacePaths": ["/a", "", None, 3, " /b ", {}],
                                            "rootConversationId": CONVERSATION}))
    assert payload.workspace_paths() == ("/a", "/b") and payload.root_session() == CONVERSATION
    for value in ("/a", None, 5, {"a": 1}):
        odd = antigravity.parse(json.dumps({"workspacePaths": value, "rootConversationId": value}))
        assert odd.workspace_paths() == ()
    assert antigravity.parse("{}").root_session() == ""


def test_the_one_store_of_the_folders_is_stood_on_and_the_folders_are_recorded(
        tmp_path: Path, stages: List[HookStage], sites: List[HookSite], monkeypatch: pytest.MonkeyPatch) -> None:
    plain = tmp_path / "plain"
    plain.mkdir()
    _run(monkeypatch, conversationId=CONVERSATION, cwd="", workspacePaths=[str(plain), str(stages[0].root)])
    assert [site.database_path() for site in sites] == [stages[0].database_path]
    assert sites[0].session() == SessionKey(AGY_NAMESPACE, CONVERSATION)
    assert _recorded(tmp_path) == {"cwd": "", "paths": (str(plain), str(stages[0].root)), "root": ""}


def test_the_working_directory_comes_first(
        tmp_path: Path, stages: List[HookStage], sites: List[HookSite], monkeypatch: pytest.MonkeyPatch) -> None:
    folders = [str(one.root) for one in stages]
    _run(monkeypatch, conversationId=CONVERSATION, cwd=folders[1], workspacePaths=folders)
    assert [site.database_path() for site in sites] == [stages[1].database_path]


@pytest.mark.parametrize("event, answer", [
    ("PreToolUse", {"decision": "allow"}), ("Stop", {"decision": "allow"}), ("PreInvocation", {})])
def test_several_stores_stop_no_turn_and_touch_no_store(
        tmp_path: Path, stages: List[HookStage], sites: List[HookSite], monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str], event: str, answer: Dict[str, Any]) -> None:
    before = [sorted(entry.name for entry in one.store_dir.iterdir()) for one in stages]
    _run(monkeypatch, event, conversationId=CONVERSATION, cwd="", workspacePaths=[str(one.root) for one in stages])
    said = capsys.readouterr()
    assert json.loads(said.out) == answer and sites == []
    assert "multiple_workspace_stores" in said.err and str(stages[1].root) in said.err
    assert [sorted(entry.name for entry in one.store_dir.iterdir()) for one in stages] == before
    assert _recorded(tmp_path) is not None, "the server refuses the same conversation from this record"


def test_a_store_to_look_at_first_is_said_and_answered(
        tmp_path: Path, sites: List[HookSite], monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    broken = tmp_path / "broken"
    (broken / ".ln_context").mkdir(parents=True)
    (broken / ".ln_context" / "unknown.bin").write_bytes(b"?")
    _run(monkeypatch, conversationId=CONVERSATION, cwd=str(broken))
    said = capsys.readouterr()
    assert json.loads(said.out) == {"decision": "allow"} and "store_directory_unreadable" in said.err and sites == []


def test_a_conversation_without_folders_looks_nothing_up_and_records_nothing(
        tmp_path: Path, sites: List[HookSite], monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(agy_workspace_binding, "discover_store", lambda place: pytest.fail(f"looked up {place}"))
    _run(monkeypatch, conversationId=CONVERSATION, cwd="", workspacePaths=[""])
    assert json.loads(capsys.readouterr().out) == {"decision": "allow"} and sites == []
    assert _recorded(tmp_path) is None


def test_a_child_conversation_without_folders_stands_where_its_root_does(
        tmp_path: Path, stages: List[HookStage], sites: List[HookSite], monkeypatch: pytest.MonkeyPatch) -> None:
    _run(monkeypatch, conversationId=CONVERSATION, cwd=str(stages[0].root), rootConversationId=CONVERSATION)
    _run(monkeypatch, conversationId=CHILD, cwd="", workspacePaths=[], rootConversationId=CONVERSATION)
    assert [site.database_path() for site in sites] == [stages[0].database_path] * 2
    assert sites[1].session() == SessionKey(AGY_NAMESPACE, CHILD), "the child stays a session of its own"
    assert _recorded(tmp_path, CHILD) == {"cwd": str(stages[0].root), "paths": (), "root": CONVERSATION}


def test_a_record_that_cannot_be_written_does_not_take_the_hook_its_store(
        tmp_path: Path, stages: List[HookStage], sites: List[HookSite], monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "runtime-home").write_text("a file where the directory should be", encoding="utf-8")
    _run(monkeypatch, conversationId=CONVERSATION, cwd=str(stages[0].root))
    assert [site.database_path() for site in sites] == [stages[0].database_path]
    assert "could not be recorded" in capsys.readouterr().err


def test_an_entry_that_gives_no_resolver_keeps_its_way_and_a_failing_resolver_exits_0(
        stages: List[HookStage], capsys: pytest.CaptureFixture[str]) -> None:
    met: List[str] = []

    def handle(site: HookSite, payload: HookPayload, journal: HookJournal) -> bool:
        met.append(site.database_path())
        return True

    def broken(payload: HookPayload, journal: HookJournal) -> Optional[HookSite]:
        raise RuntimeError("resolver broke")

    raw = stages[0].payload(session_id="s-1")
    assert run_hook("probe", handle, raw=raw, namespace="claude") == 0 and met == [stages[0].database_path]
    assert run_hook("probe", handle, raw=raw, resolve_site=broken) == 0 and len(met) == 1
    assert "resolver broke" in capsys.readouterr().err
