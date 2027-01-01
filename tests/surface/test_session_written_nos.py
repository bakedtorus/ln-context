"""세션의 쓴 번호 — direct 의 세션 운용 파일과 그 위의 지도·재공급.

과녁: 쓰기 순서·이동·상한 64 · epoch 변경 뒤의 유지 · 결속 전 쓰기의 합류 · 표면의
``get_unresolved_leaves`` 가 부른 세션의 목록을 쓰는가 · 세션 쓰기 ⊥ 저장소 쓰기의
갈림 · 기점 인자의 기존 동작 유지 · 훅 공급의 첫 공급 ⊥ compaction 뒤 재공급 ·
운용 파일을 못 읽으면 저장소 전체로 가고 사유를 남긴다.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict

import pytest
from concept_sentence import concept_verb_parts
from surface_stage import SurfaceStage

from lncontextservice.hooks import post_tool_dispatch
from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.hooks.hook_site import HookSite
from lncontextservice.surface.mcp_server import McpServer, build_conversation_server
from lncontextservice.surface.session_state import SessionKey, SessionStateFile
from lncontextservice.surface.session_writes import FileSessionWrites, MemorySessionWrites
from lncontextservice.surface.written_nos import SESSION_WRITTEN_NOS_MAX, joined, with_written

CONCEPT = "concept"


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / ".ln_context").mkdir(parents=True)
    return root


@pytest.fixture()
def database(project: Path) -> str:
    return str(project / ".ln_context" / "store.sqlite3")


@pytest.fixture()
def stage(database: str) -> Any:
    built = SurfaceStage(database)
    try:
        yield built
    finally:
        built.close()


def _call(server: McpServer, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    answered = server.handle(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
         "params": {"name": name, "arguments": arguments}}
    )
    assert answered is not None
    return answered


def _surface(answered: Dict[str, Any]) -> Dict[str, Any]:
    return json.loads(answered["result"]["content"][0]["text"])


def _commit(server: McpServer, stage: SurfaceStage, summary: str) -> Dict[str, Any]:
    """초안 → 그대로 확정 — 둘 다 그 연결 문맥의 문으로 지난다. 확정 봉투를 돌려준다."""
    parent = stage.generation()
    declared = _surface(_call(server, "declare_roles", {"role_names": ["designer"]}))
    assert declared["ok"], declared
    # concept 의 초안은 그 전용 문으로 연다.
    drafted = _surface(_call(server, "create_concept_draft", {
        "subject_noun_nos": [stage.subject_noun()], **concept_verb_parts(summary),
        "source_text": "시험 결정", "reason_text": f"{summary}의 본문",
        "parent_no": parent, "author_text": "시험",
    }))
    assert drafted["ok"], drafted
    answered = _call(server, "commit_draft", {
        "draft_no": drafted["result"]["draft_no"], "parent_no": parent,
        "author_text": "시험",
    })
    assert _surface(answered)["ok"], _surface(answered)
    return answered


def _node_no(answered: Dict[str, Any]) -> int:
    number = _surface(answered)["result"]["node_no"]
    assert isinstance(number, int)
    return number


def _hook_bind(project: Path, session_id: str, answered: Dict[str, Any]) -> None:
    """PostToolUse 훅 하나 — 도구 응답의 연결 문맥을 이 세션에 결속한다."""
    code = post_tool_dispatch.dispatch("claude", json.dumps({
        "hook_event_name": "PostToolUse", "cwd": str(project), "session_id": session_id,
        "tool_name": "mcp__ln-context__commit_draft", "tool_input": {},
        "tool_response": answered["result"], "tool_use_id": f"call-{session_id}",
    }))
    assert code == 0


def _unresolved(server: McpServer, **arguments: Any) -> Dict[str, Any]:
    answer = _surface(_call(server, "get_unresolved_leaves", arguments))
    assert answer["ok"], answer
    result = answer["result"]
    assert isinstance(result, dict)
    return result


def _rows(result: Dict[str, Any]) -> list:
    return [row["node_no"] for row in result["entries"]]


# ------------------------------------------------------------ 목록의 규칙


def test_written_order_moves_a_repeat_to_the_end_and_keeps_the_last_64() -> None:
    nos: tuple = ()
    for one in (5, 7, 9):
        nos = with_written(nos, one)
    assert nos == (5, 7, 9)
    assert with_written(nos, 5) == (7, 9, 5)
    for one in range(100, 100 + SESSION_WRITTEN_NOS_MAX + 6):
        nos = with_written(nos, one)
    assert SESSION_WRITTEN_NOS_MAX == 64
    assert len(nos) == 64
    assert nos[0] == 106 and nos[-1] == 100 + 69
    # 결속 전 목록은 같은 규칙으로 뒤에 붙는다 — 이미 있던 번호는 맨 뒤로 옮긴다.
    assert joined((1, 2, 3), (2, 4)) == (1, 3, 2, 4)


def test_a_memory_list_follows_the_same_rule() -> None:
    writes = MemorySessionWrites()
    for one in (3, 4, 3):
        writes.note_written(one)
    assert writes.written_nos() == (4, 3)


# ------------------------------------------------------------ 운용 파일


def test_the_state_file_lists_writes_and_only_clear_empties_them(tmp_path: Path) -> None:
    state = SessionStateFile(tmp_path / "session_state.json")
    key = SessionKey("claude", "s1")
    assert state.bind(key, "ctx-1").kind == "bound"
    for one in (11, 12, 11):
        assert state.note_written("ctx-1", one) is True
    assert state.written_nos(key) == (12, 11)
    state.note_written_for("claude:s1/agent:ag-1", 21)
    state.note_written_for("claude:s12", 31)
    state.announce_epoch(key, "compact")
    # compaction 과 startup 은 비우지 않는다.
    state.announce_epoch(key, "startup")
    assert state.written_nos(key) == (12, 11)
    assert state.written_nos_of_context("ctx-1") == (12, 11)
    assert state.written_nos_for("claude:s1/agent:ag-1") == (21,)
    # /clear 는 그 세션과 딸린 서브에이전트의 목록을 비운다 — 다른 세션은 그대로다.
    state.announce_epoch(key, "clear", event_id="clear-1")
    assert state.written_nos(key) == () and state.written_nos_of_context("ctx-1") == ()
    assert state.written_nos_for("claude:s1/agent:ag-1") == ()
    assert state.written_nos_for("claude:s12") == (31,)
    # 같은 사건의 반복은 접혀, clear 뒤에 쓴 것을 지우지 않는다.
    assert state.note_written("ctx-1", 41) is True
    state.announce_epoch(key, "clear", event_id="clear-1")
    assert state.written_nos(key) == (41,)


def test_writes_before_binding_join_the_session_list_at_binding(tmp_path: Path) -> None:
    state = SessionStateFile(tmp_path / "session_state.json")
    key = SessionKey("claude", "s1")
    assert state.bind(key, "ctx-old").kind == "bound"
    state.note_written("ctx-old", 1)
    # 새 연결은 결속 전이다 — 그 쓰기는 연결 단위로 모인다.
    assert state.note_written("ctx-new", 2) is False
    assert state.note_written("ctx-new", 1) is False
    assert state.pending_written_nos("ctx-new") == (2, 1)
    assert state.written_nos_of_context("ctx-new") is None
    assert state.written_nos(key) == (1,)

    state.bind(key, "ctx-new")
    assert state.written_nos(key) == (2, 1)
    assert state.pending_written_nos("ctx-new") == ()


def test_a_released_unbound_connection_drops_its_pending_writes(tmp_path: Path) -> None:
    state = SessionStateFile(tmp_path / "session_state.json")
    state.note_written("ctx-gone", 9)
    state.release("ctx-gone")
    assert state.pending_written_nos("ctx-gone") == ()


# ------------------------------------------------------------ direct 표면


def test_direct_surface_writes_go_to_the_session_and_the_map_reads_them(
    project: Path, database: str, stage: SurfaceStage,
) -> None:
    other = stage.number_of("남이 쓴 컨셉", CONCEPT)  # 세션 밖의 쓰기
    server = build_conversation_server(stage.assembly, "ctx-a")
    first = _commit(server, stage, "첫 컨셉")
    state = SessionStateFile.beside(database)
    assert state is not None
    # 결속 전 — 연결 단위로 모인다.
    assert state.pending_written_nos("ctx-a") == (_node_no(first),)
    before = _unresolved(server)
    assert before["map_basis"] == "store_writes"

    _hook_bind(project, "sess-a", first)
    key = SessionKey("claude", "sess-a")
    assert state.written_nos(key) == (_node_no(first),)
    second = _commit(server, stage, "둘째 컨셉")
    assert state.written_nos(key) == (_node_no(first), _node_no(second))

    mine = _unresolved(server)
    assert mine["map_basis"] == "session_writes"
    assert _rows(mine) == [_node_no(second), _node_no(first)]
    assert other not in _rows(mine)
    assert mine["routes_not_shown"] == 0

    # 기점 인자가 있으면 지금과 같이 그 아래의 열린 잎이다.
    given = _unresolved(server, subtree_root_no=stage.generation())
    assert given["map_basis"] == "given_origin"
    assert given["origin_no"] == stage.generation()
    assert set(_rows(given)) == {other, _node_no(first), _node_no(second)}

    # 다른 세션의 연결은 제 목록이 비어 저장소 쓰기로 선다.
    elsewhere = build_conversation_server(stage.assembly, "ctx-b")
    probe = _call(elsewhere, "get_subtree", {})
    _hook_bind(project, "sess-b", probe)
    theirs = _unresolved(elsewhere)
    assert theirs["map_basis"] == "store_writes"
    assert _rows(theirs)[0] == _node_no(second)


def test_the_file_seam_names_an_unreadable_state_and_falls_back(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    path = tmp_path / "session_state.json"
    path.write_text("{broken", encoding="utf-8")
    writes = FileSessionWrites(SessionStateFile(path), "ctx-x")
    with caplog.at_level(logging.ERROR):
        assert writes.written_nos() is None
        writes.note_written(3)
    assert "unreadable" in caplog.text
    assert "could not be noted" in caplog.text


# ------------------------------------------------------------ 훅 공급


def test_the_resupply_reads_the_revision_column_not_the_session_file(
    project: Path, database: str, stage: SurfaceStage,
) -> None:
    """compaction 뒤 재공급은 세션 운용 파일의 목록이 아니라 판 열에서 세션이 쓴 node 를 읽는다.
    이 무대의 쓰기는 호출자가 귀속되지 않아 판에 세션 key 가 없으므로, 운용 파일에 목록이 있어도 재공급은
    저장소 전체로 간다(귀속된 쓰기의 재공급: tests/hooks/test_warm_supply_main_chain.py)."""
    server = build_conversation_server(stage.assembly, "ctx-a")
    mine = _commit(server, stage, "내 컨셉")
    _hook_bind(project, "sess-a", mine)
    later = stage.number_of("나중의 남 컨셉", CONCEPT)

    site = HookSite(database, SessionKey("claude", "sess-a"))
    journal = site.journal("supply_test")
    first = site.supply(journal, site.supply_request("startup"))
    assert "the store's writes" in first.boundary
    assert first.open_work.splitlines()[1].lstrip().startswith(f"[{later}]")

    site.mark_context_epoch(0.0, "compact")
    resupplied = site.supply(journal, site.supply_request("compact"))
    assert "the store's writes" in resupplied.boundary
    assert f"[{later}]" in resupplied.open_work
    log = journal.log()
    assert log is not None
    assert any("this session has no writes in the store" in line for line in log.lines())


def test_an_unreadable_session_state_resupplies_from_the_store_and_says_why(
    project: Path, database: str, stage: SurfaceStage,
) -> None:
    stage.number_of("컨셉", CONCEPT)
    state = SessionStateFile.beside(database)
    assert state is not None
    state.path.write_text("{broken", encoding="utf-8")

    site = HookSite(database, SessionKey("claude", "sess-a"))
    journal = HookJournal.beside(database, "supply_test")
    material = site.supply(journal, site.supply_request("compact"))
    assert "the store's writes" in material.boundary
    log = journal.log()
    assert log is not None
    assert any("could not be read" in line for line in log.lines())
