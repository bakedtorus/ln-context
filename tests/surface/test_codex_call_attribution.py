"""Codex 호출 귀속 — 서버가 요청 ``_meta`` 의 sessionId·threadId 로 호출자 key 를 세운다.

과녁(재료는 설계 실 ``_meta`` — :mod:`codex_meta_material`):

- 순수 규칙 — 부모(threadId == sessionId)는 ``codex:<sessionId>``, 자식은
  ``codex:<sessionId>/agent:<threadId>``. 칸이 없거나 꼴이 틀리면 key 가 없다.
- 연결 판정 — Codex 에 결속된 연결이거나 결속 전 연결이 Codex 의 칸을 실었을 때만
  Codex 규칙이 답한다. 다른 호스트에 결속된 연결은 그 호스트의 규칙 그대로.
- direct — 부모 호출과 자식 호출의 ``written_nos``·쓰기 집합이 제 칸에 갈리고, 자식
  연결이 부모 세션에 결속돼 있어도 자식 호출은 자식 key 다. 칸이 빠진 요청은
  ``caller_unattributed``(``no_codex_thread_meta``)와 함께 연결의 세션으로 간다.
  직접 모드 SubagentStop 이 Codex 에이전트 칸을 지운다.
- 열람 장부 — Codex 세션의 epoch 가 그 세션과 딸린 에이전트 칸의 장부를 함께 비운다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterator, Optional

import pytest
from codex_meta_material import CodexMeta, recorded_codex_meta
from concept_sentence import concept_verb_parts
from surface_stage import SurfaceStage

from lncontext.body import product_stage_ids as ids
from lncontextservice.hooks import post_tool_dispatch, reminder_hook
from lncontext.interface_text import (
    NOTICE_CALLER_UNATTRIBUTED,
    REASON_NO_CODEX_THREAD_META,
    REASON_NO_TOOL_USE_ID,
)
from lncontextservice.surface.call_attribution import (
    TOOL_USE_META_KEY,
    CallerResolution,
    attributed_as,
    main_session_of,
)
from lncontextservice.surface.caller_ledgers import CallerEpochs, CallerScopedBodies
from lncontextservice.surface.codex_call_attribution import (
    codex_caller_key,
    resolve_codex_caller,
)
from lncontextservice.surface.mcp_server import McpServer, build_conversation_server, direct_attribution
from lncontextservice.surface.session_state import SessionKey, SessionStateFile

CONCEPT = "concept"


@pytest.fixture(scope="module")
def meta() -> CodexMeta:
    return recorded_codex_meta()


# ------------------------------------------------------------ 순수 규칙


def test_the_real_meta_spells_parent_and_child_keys(meta: CodexMeta) -> None:
    assert codex_caller_key(meta.parent_meta()) == meta.parent_key()
    assert codex_caller_key(meta.child_meta()) == meta.child_key()
    assert main_session_of(meta.child_key()) == meta.parent_key()


@pytest.mark.parametrize("broken", [
    {"sessionId": None},
    {"threadId": None},
    {"sessionId": ""},
    {"threadId": "   "},
    {"sessionId": 7},
    {"threadId": ["t"]},
    {"threadId": "x/agent:y"},
])
def test_a_missing_or_malformed_key_gives_no_caller(
    meta: CodexMeta, broken: Dict[str, Any],
) -> None:
    shaped = meta.child_meta()
    for name, value in broken.items():
        if value is None:
            shaped.pop(name)
        else:
            shaped[name] = value
    assert codex_caller_key(shaped) == ""
    assert codex_caller_key(None) == ""
    assert codex_caller_key("not a mapping") == ""


def test_only_a_codex_connection_takes_the_codex_rule(meta: CodexMeta) -> None:
    child = meta.child_meta()
    # 결속 전 — Codex 의 칸이 있으면 Codex 호출이다.
    assert resolve_codex_caller(child, lambda: "") == CallerResolution(
        caller_key=meta.child_key()
    )
    # 자식 연결이 부모 세션에 결속돼 있어도 요청이 이긴다.
    assert resolve_codex_caller(child, lambda: meta.parent_key()) == CallerResolution(
        caller_key=meta.child_key()
    )
    # 다른 호스트에 결속된 연결은 그 호스트의 규칙이 답한다.
    assert resolve_codex_caller(child, lambda: "claude:s") is None
    assert resolve_codex_caller(child, lambda: "hermes:h") is None
    # 결속 전이고 Codex 의 칸도 없으면 어느 호스트인지 모른다.
    assert resolve_codex_caller({"progressToken": 1}, lambda: "") is None
    assert resolve_codex_caller(None, lambda: "") is None
    # Codex 의 연결인데 칸이 없다 — 사유를 단다.
    missing = CallerResolution(reason_tag=REASON_NO_CODEX_THREAD_META)
    assert resolve_codex_caller(None, lambda: meta.parent_key()) == missing
    assert resolve_codex_caller({"callId": "call_x"}, lambda: "") == missing


# ------------------------------------------------------------ direct


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / ".ln_context").mkdir(parents=True)
    return root


@pytest.fixture()
def database(project: Path) -> str:
    return str(project / ".ln_context" / "store.sqlite3")


@pytest.fixture()
def stage(database: str) -> Iterator[SurfaceStage]:
    built = SurfaceStage(database)
    try:
        yield built
    finally:
        built.close()


@pytest.fixture()
def state(database: str, stage: SurfaceStage) -> SessionStateFile:
    found = SessionStateFile.beside(database)
    assert found is not None
    return found


def _server(stage: SurfaceStage, context: str) -> McpServer:
    return build_conversation_server(
        stage.assembly, context, attribution=direct_attribution(stage.assembly, context),
    )


def _call(
    server: McpServer, name: str, arguments: Dict[str, Any],
    meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    params: Dict[str, Any] = {"name": name, "arguments": arguments}
    if meta is not None:
        params["_meta"] = meta
    answered = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})
    assert answered is not None
    return answered


def _surface(answered: Dict[str, Any]) -> Dict[str, Any]:
    return json.loads(answered["result"]["content"][0]["text"])


def _notices(answered: Dict[str, Any]) -> list:
    return [one for one in _surface(answered).get("notices", ())
            if one["kind_tag"] == NOTICE_CALLER_UNATTRIBUTED]


def _bind(
    project: Path, session: str, answered: Dict[str, Any], agent: str = "",
) -> None:
    """Codex 의 PostToolUse — 자식의 것도 부모의 session_id 를 싣는다."""
    payload: Dict[str, Any] = {
        "hook_event_name": "PostToolUse", "cwd": str(project), "session_id": session,
        "tool_name": "mcp__ln_context__get_subtree", "tool_input": {},
        "tool_response": answered["result"], "tool_use_id": f"bind-{session}-{agent}",
    }
    if agent:
        payload["agent_id"] = agent
    assert post_tool_dispatch.dispatch("codex", json.dumps(payload)) == 0


def _commit(
    server: McpServer, stage: SurfaceStage, summary: str, meta: Optional[Dict[str, Any]],
) -> int:
    # 귀속을 재는 node 는 지도에 서는 concept 이고, concept 의 초안은 그 전용 문으로 연다.
    parent = stage.generation()
    subject = stage.subject_noun()
    declared = _surface(_call(server, "declare_roles", {"role_names": ["designer"]}, meta))
    assert declared["ok"], declared
    drafted = _surface(_call(server, "create_concept_draft", {
        "subject_noun_nos": [subject], **concept_verb_parts(summary),
        "source_text": "시험 결정", "reason_text": f"{summary}의 본문",
        "parent_no": parent,
    }, meta))
    assert drafted["ok"], drafted
    committed_answer = _call(server, "commit_draft", {
        "draft_no": drafted["result"]["draft_no"], "parent_no": parent,
    }, meta)
    committed = _surface(committed_answer)
    assert committed["ok"], committed
    number = committed["result"]["node_no"]
    assert isinstance(number, int)
    return number


@pytest.fixture()
def bound_pair(
    project: Path, stage: SurfaceStage, meta: CodexMeta,
) -> Iterator[tuple]:
    """부모 연결과 자식 연결 — 둘 다 훅이 부모 세션에 결속한다(Codex 의 실제 결속)."""
    parent = _server(stage, "ctx-parent")
    child = _server(stage, "ctx-child")
    first_parent = _call(parent, "get_subtree", {}, meta.parent_meta())
    first_child = _call(child, "get_subtree", {}, meta.child_meta())
    # 결속 전 첫 호출도 요청의 칸으로 귀속된다 — 고지가 없다.
    assert _notices(first_parent) == [] and _notices(first_child) == []
    _bind(project, meta.session, first_parent)
    _bind(project, meta.session, first_child, agent=meta.child_thread)
    yield parent, child


def test_parent_and_child_calls_land_in_their_own_rows(
    stage: SurfaceStage, state: SessionStateFile, meta: CodexMeta, bound_pair: tuple,
) -> None:
    parent, child = bound_pair
    # 자식 연결은 부모 세션에 결속돼 있다 — 그래도 자식 호출은 자식 key 다.
    assert state.bound_session_of("ctx-child") == meta.parent_key()

    parents = _commit(parent, stage, "부모의 컨셉", meta.parent_meta())
    childs = _commit(child, stage, "자식의 컨셉", meta.child_meta())

    assert state.written_nos(SessionKey("codex", meta.session)) == (parents,)
    assert state.written_nos_for(meta.child_key()) == (childs,)

    mine = _surface(_call(child, "get_unresolved_leaves", {}, meta.child_meta()))["result"]
    assert [row["node_no"] for row in mine["entries"]] == [childs]
    theirs = _surface(_call(parent, "get_unresolved_leaves", {}, meta.parent_meta()))["result"]
    assert [row["node_no"] for row in theirs["entries"]] == [parents]


def test_the_childs_role_is_its_own(
    state: SessionStateFile, meta: CodexMeta, bound_pair: tuple,
) -> None:
    parent, child = bound_pair
    answered = _call(child, "declare_roles", {"role_names": ["designer"]}, meta.child_meta())
    assert _surface(answered)["ok"], _surface(answered)
    assert state.role_ids_for(meta.child_key()) == (ids.DESIGNER_ID,)
    assert state.role_ids_for(meta.parent_key()) == ()

    _call(parent, "declare_roles", {"role_names": ["implementer"]}, meta.parent_meta())
    assert state.role_ids_for(meta.parent_key()) == (ids.IMPLEMENTER_ID,)
    assert state.role_ids_for(meta.child_key()) == (ids.DESIGNER_ID,)


def test_a_codex_call_without_thread_meta_says_so_and_uses_the_connection(
    stage: SurfaceStage, state: SessionStateFile, meta: CodexMeta, bound_pair: tuple,
) -> None:
    _, child = bound_pair
    stripped = {key: value for key, value in meta.child_meta().items()
                if key not in ("sessionId", "threadId")}
    expected = [{"kind_tag": NOTICE_CALLER_UNATTRIBUTED,
                 "reason_tag": REASON_NO_CODEX_THREAD_META}]
    assert _notices(_call(child, "get_subtree", {}, stripped)) == expected
    assert _notices(_call(child, "get_subtree", {})) == expected

    # 그 호출의 쓰기는 연결이 결속한 세션(부모)의 칸에 든다 — 지금의 동작 그대로.
    landed = _commit(child, stage, "칸 없는 쓰기", stripped)
    assert state.written_nos(SessionKey("codex", meta.session)) == (landed,)
    assert state.written_nos_for(meta.child_key()) == ()


def test_an_unbound_connection_with_partial_codex_meta_says_so(
    stage: SurfaceStage, meta: CodexMeta,
) -> None:
    server = _server(stage, "ctx-fresh")
    partial = {"callId": meta.child["callId"], "threadId": meta.child_thread}
    assert _notices(_call(server, "get_subtree", {}, partial)) == [
        {"kind_tag": NOTICE_CALLER_UNATTRIBUTED, "reason_tag": REASON_NO_CODEX_THREAD_META}
    ]


def test_a_claude_connection_keeps_its_own_rule(
    project: Path, stage: SurfaceStage, meta: CodexMeta,
) -> None:
    """Claude 에 결속된 연결의 toolUseId 없는 요청은 Codex 칸이 있어도 Claude 규칙이 답한다."""
    server = _server(stage, "ctx-claude")
    first = _call(server, "get_subtree", {})
    code = post_tool_dispatch.dispatch("claude", json.dumps({
        "hook_event_name": "PostToolUse", "cwd": str(project), "session_id": "sess-c",
        "tool_name": "mcp__ln-context__get_subtree", "tool_input": {},
        "tool_response": first["result"], "tool_use_id": "bind-claude",
    }))
    assert code == 0
    assert _notices(_call(server, "get_subtree", {}, meta.child_meta())) == [
        {"kind_tag": NOTICE_CALLER_UNATTRIBUTED, "reason_tag": REASON_NO_TOOL_USE_ID}
    ]


def test_a_toolUseId_still_goes_through_the_record(
    project: Path, stage: SurfaceStage, state: SessionStateFile, meta: CodexMeta,
) -> None:
    """toolUseId 를 실은 요청은 Claude 의 기록 경로다 — Codex 칸이 섞여 있어도."""
    server = _server(stage, "ctx-mixed")
    state.record_attribution("tu-1", "claude:sess-m")
    mixed = {**meta.child_meta(), TOOL_USE_META_KEY: "tu-1"}
    number = _commit(server, stage, "기록 경로", mixed)
    assert state.written_nos_for("claude:sess-m") == (number,)
    assert state.written_nos_for(meta.child_key()) == ()


def test_codex_pre_tool_use_records_nothing(
    project: Path, state: SessionStateFile, meta: CodexMeta,
) -> None:
    assert reminder_hook.main("codex", json.dumps({
        "hook_event_name": "PreToolUse", "cwd": str(project), "session_id": meta.session,
        "agent_id": meta.child_thread,
        "tool_name": "mcp__ln_context__commit_draft", "tool_input": {"draft_no": 1},
        "tool_use_id": meta.child["callId"],
    })) == 0
    assert state.attributed_caller(str(meta.child["callId"])) is None


def test_direct_subagent_stop_forgets_the_codex_agent_row(
    project: Path, stage: SurfaceStage, state: SessionStateFile, meta: CodexMeta,
    bound_pair: tuple,
) -> None:
    parent, child = bound_pair
    parents = _commit(parent, stage, "부모의 컨셉", meta.parent_meta())
    childs = _commit(child, stage, "자식의 컨셉", meta.child_meta())
    _call(child, "declare_roles", {"role_names": ["designer"]}, meta.child_meta())
    assert state.written_nos_for(meta.child_key()) == (childs,)
    assert state.role_ids_for(meta.child_key()) == (ids.DESIGNER_ID,)

    assert reminder_hook.main("codex", json.dumps({
        "hook_event_name": "SubagentStop", "cwd": str(project), "session_id": meta.session,
        "agent_id": meta.child_thread, "agent_type": "default",
    })) == 0

    assert state.written_nos_for(meta.child_key()) == ()
    assert state.role_ids_for(meta.child_key()) == ()
    # 부모의 칸은 그대로다.
    assert state.written_nos(SessionKey("codex", meta.session)) == (parents,)


# ------------------------------------------------------------ 열람 장부


def test_the_codex_epoch_clears_the_session_and_its_agent_ledgers(
    tmp_path: Path, meta: CodexMeta,
) -> None:
    state = SessionStateFile(tmp_path / "session_state.json")
    main = SessionKey("codex", meta.session)
    state.announce_epoch(main, "startup")

    def epochs(caller: str) -> CallerEpochs:
        session = main_session_of(caller)
        return CallerEpochs(lambda: state.session_epoch_token(session), caller)

    ledger = CallerScopedBodies(None, epochs)
    parent = CallerResolution(caller_key=codex_caller_key(meta.parent_meta()))
    child = CallerResolution(caller_key=codex_caller_key(meta.child_meta()))
    with attributed_as(parent):
        ledger.refreshed()
        ledger.record(7, 1)
    with attributed_as(child):
        ledger.refreshed()
        assert not ledger.remembers(7, 1)
        ledger.record(8, 1)
        assert ledger.remembers(8, 1)

    for source in ("compact", "clear"):
        state.announce_epoch(main, source)
        with attributed_as(parent):
            ledger.refreshed()
            assert not ledger.remembers(7, 1)
            ledger.record(7, 1)
        with attributed_as(child):
            ledger.refreshed()
            assert not ledger.remembers(8, 1)
            ledger.record(8, 1)
