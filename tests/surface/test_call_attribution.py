"""호출 귀속 — 훅이 tool_use_id 마다 호출자를 적고 서버가 ``_meta`` 의 toolUseId 로 찾는다.

과녁:

- 순수 규칙 — 호출자 key 의 철자(설계 같음)·메인 세션·귀속 사유 셋·기록의
  상한과 만료.
- direct — PreToolUse 훅이 세션 운용 파일에 적고, 서버가 그 호출의 호출자로 쓴다:
  서브에이전트의 쓰기는 그 에이전트 칸의 ``written_nos`` 에 들고 부모 칸에 안 든다.
  ``/clear`` 뒤의 새 session_id 는 빈 칸으로 시작한다. SubagentStop 이 그 칸을 지운다.
- 귀속 미확인 — 결속된 세션이 Claude 의 것이면 ``caller_unattributed`` 고지(사유
  태그 셋). Codex 의 갈래는 ``test_codex_call_attribution`` 이 진다.
- 열람 장부 — 호출자마다 따로 서고, 메인 세션의 epoch 가 그 세션과 딸린 에이전트
  칸의 장부를 함께 비운다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterator, Optional

import pytest
from concept_sentence import concept_verb_parts
from surface_stage import SurfaceStage

from lncontextservice.hooks import post_tool_dispatch, reminder_hook
from lncontext.interface_text import (
    NOTICE_CALLER_UNATTRIBUTED,
    REASON_ATTRIBUTION_UNREADABLE,
    REASON_NO_ATTRIBUTION_RECORD,
    REASON_NO_CODEX_THREAD_META,
    REASON_NO_TOOL_USE_ID,
)
from lncontextservice.hooks.reminder_attribution import agent_row_key
from lncontextservice.surface.call_attribution import (
    ATTRIBUTION_TTL_SECONDS,
    MAX_ATTRIBUTIONS,
    TOOL_USE_META_KEY,
    AttributionUnreadable,
    active_caller,
    attributed_as,
    bounded_records,
    caller_key,
    main_session_of,
    resolve_caller,
    CallerResolution,
)
from lncontextservice.surface.caller_ledgers import CallerEpochs, CallerScopedBodies
from lncontextservice.surface.mcp_server import McpServer, build_conversation_server, direct_attribution
from lncontextservice.surface.session_state import SessionKey, SessionStateFile

CONCEPT = "concept"


# ------------------------------------------------------------ 순수 규칙


def test_the_caller_key_spells_like_the_agent_rows() -> None:
    assert caller_key("claude:s1") == "claude:s1"
    assert caller_key("claude:s1", "a7") == agent_row_key("claude:s1", "a7")
    assert caller_key("claude:s1", "a7") == "claude:s1/agent:a7"
    assert main_session_of("claude:s1/agent:a7") == "claude:s1"
    assert main_session_of("claude:s1") == "claude:s1"


def test_the_resolution_names_why_it_could_not_attribute() -> None:
    def broken(_: str) -> Optional[str]:
        raise AttributionUnreadable("broken")

    assert resolve_caller(None, lambda _: "x") == CallerResolution(
        reason_tag=REASON_NO_TOOL_USE_ID
    )
    assert resolve_caller({TOOL_USE_META_KEY: "t1"}, lambda _: None) == CallerResolution(
        reason_tag=REASON_NO_ATTRIBUTION_RECORD
    )
    assert resolve_caller({TOOL_USE_META_KEY: "t1"}, broken) == CallerResolution(
        reason_tag=REASON_ATTRIBUTION_UNREADABLE
    )
    hit = resolve_caller({TOOL_USE_META_KEY: "t1"}, {"t1": "claude:s"}.get)
    assert hit.attributed() and hit.caller_key == "claude:s"
    assert active_caller() == ""
    with attributed_as(hit):
        assert active_caller() == "claude:s"
    assert active_caller() == ""


def test_records_are_bounded_by_cap_and_expiry() -> None:
    records: Dict[str, Any] = {
        f"t{index}": {"caller": "claude:s", "recorded_at": float(index)}
        for index in range(MAX_ATTRIBUTIONS + 5)
    }
    records["stale"] = {"caller": "claude:s", "recorded_at": -ATTRIBUTION_TTL_SECONDS - 10}
    kept = bounded_records(records, float(MAX_ATTRIBUTIONS))
    assert len(kept) == MAX_ATTRIBUTIONS
    assert "stale" not in kept and "t0" not in kept
    assert f"t{MAX_ATTRIBUTIONS + 4}" in kept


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


def _server(stage: SurfaceStage, context: str = "ctx-a") -> McpServer:
    return build_conversation_server(
        stage.assembly, context, attribution=direct_attribution(stage.assembly, context),
    )


def _call(
    server: McpServer, name: str, arguments: Dict[str, Any], tool_use: str = "",
) -> Dict[str, Any]:
    params: Dict[str, Any] = {"name": name, "arguments": arguments}
    if tool_use:
        params["_meta"] = {TOOL_USE_META_KEY: tool_use}
    answered = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})
    assert answered is not None
    return answered


def _surface(answered: Dict[str, Any]) -> Dict[str, Any]:
    return json.loads(answered["result"]["content"][0]["text"])


def _pre_tool_use(
    project: Path, session: str, tool_use: str, agent: str = "", host: str = "claude",
) -> None:
    payload: Dict[str, Any] = {
        "hook_event_name": "PreToolUse", "cwd": str(project), "session_id": session,
        "tool_name": "mcp__ln-context__commit_draft", "tool_input": {"draft_no": 1},
        "tool_use_id": tool_use,
    }
    if agent:
        payload["agent_id"] = agent
    assert reminder_hook.main(host, json.dumps(payload)) == 0


def _bind(project: Path, session: str, answered: Dict[str, Any], host: str = "claude") -> None:
    code = post_tool_dispatch.dispatch(host, json.dumps({
        "hook_event_name": "PostToolUse", "cwd": str(project), "session_id": session,
        "tool_name": "mcp__ln-context__get_subtree", "tool_input": {},
        "tool_response": answered["result"], "tool_use_id": f"bind-{session}",
    }))
    assert code == 0


def _commit(
    project: Path, server: McpServer, stage: SurfaceStage, summary: str,
    session: str = "", agent: str = "",
) -> int:
    """초안 → 확정. *session* 이 있으면 두 호출 다 훅이 먼저 호출자를 적는다."""
    # 귀속을 재는 node 는 지도에 서는 concept 이고, concept 의 초안은 그 전용 문으로 연다.
    parent = stage.generation()
    subject = stage.subject_noun()
    draft_use = f"draft-{summary}" if session else ""
    commit_use = f"commit-{summary}" if session else ""
    if session:
        _pre_tool_use(project, session, f"declare-{summary}", agent)
    declared = _surface(_call(
        server, "declare_roles", {"role_names": ["designer"]}, f"declare-{summary}" if session else "",
    ))
    assert declared["ok"], declared
    if session:
        _pre_tool_use(project, session, draft_use, agent)
    drafted = _surface(_call(server, "create_concept_draft", {
        "subject_noun_nos": [subject], **concept_verb_parts(summary),
        "source_text": "시험 결정", "reason_text": f"{summary}의 본문",
        "parent_no": parent,
    }, draft_use))
    assert drafted["ok"], drafted
    if session:
        _pre_tool_use(project, session, commit_use, agent)
    committed = _surface(_call(server, "commit_draft", {
        "draft_no": drafted["result"]["draft_no"], "parent_no": parent,
    }, commit_use))
    assert committed["ok"], committed
    number = committed["result"]["node_no"]
    assert isinstance(number, int)
    return number


def _notices(answered: Dict[str, Any]) -> list:
    return [one for one in _surface(answered).get("notices", ())
            if one["kind_tag"] == NOTICE_CALLER_UNATTRIBUTED]


def test_a_subagent_write_lands_in_its_own_row_not_the_parents(
    project: Path, database: str, stage: SurfaceStage,
) -> None:
    server = _server(stage)
    _bind(project, "sess-a", _call(server, "get_subtree", {}))
    state = SessionStateFile.beside(database)
    assert state is not None

    parents = _commit(project, server, stage, "부모의 컨셉", "sess-a")
    childs = _commit(project, server, stage, "자식의 컨셉", "sess-a", agent="ag-1")

    assert state.written_nos(SessionKey("claude", "sess-a")) == (parents,)
    assert state.written_nos_for("claude:sess-a/agent:ag-1") == (childs,)
    # 기록은 호출자 정체만 싣는다 — 도구 입력은 없다.
    raw = state.path.read_text(encoding="utf-8")
    assert "draft_no" not in raw


def test_the_subagent_map_reads_its_own_writes(
    project: Path, stage: SurfaceStage,
) -> None:
    server = _server(stage)
    _bind(project, "sess-a", _call(server, "get_subtree", {}))
    _commit(project, server, stage, "부모의 컨셉", "sess-a")
    childs = _commit(project, server, stage, "자식의 컨셉", "sess-a", agent="ag-1")

    _pre_tool_use(project, "sess-a", "map-child", "ag-1")
    mine = _surface(_call(server, "get_unresolved_leaves", {}, "map-child"))["result"]
    assert mine["map_basis"] == "session_writes"
    assert [row["node_no"] for row in mine["entries"]] == [childs]

    # 새 서브에이전트는 빈 칸으로 시작한다 — 부모의 목록을 물려받지 않는다.
    _pre_tool_use(project, "sess-a", "map-fresh", "ag-2")
    fresh = _surface(_call(server, "get_unresolved_leaves", {}, "map-fresh"))["result"]
    assert fresh["map_basis"] == "store_writes"


def test_a_session_after_clear_is_a_new_caller(
    project: Path, database: str, stage: SurfaceStage,
) -> None:
    """/clear 는 새 session_id 다 — 같은 연결이어도 새 호출자 key 로 빈 칸에서 시작한다."""
    server = _server(stage)
    _bind(project, "sess-old", _call(server, "get_subtree", {}))
    old = _commit(project, server, stage, "clear 전", "sess-old")
    new = _commit(project, server, stage, "clear 뒤", "sess-new")

    state = SessionStateFile.beside(database)
    assert state is not None
    assert state.written_nos(SessionKey("claude", "sess-old")) == (old,)
    assert state.written_nos(SessionKey("claude", "sess-new")) == (new,)


def test_subagent_stop_forgets_the_agent_row(
    project: Path, database: str, stage: SurfaceStage,
) -> None:
    server = _server(stage)
    _bind(project, "sess-a", _call(server, "get_subtree", {}))
    _commit(project, server, stage, "자식의 컨셉", "sess-a", agent="ag-1")
    _pre_tool_use(project, "sess-a", "pending-use", "ag-1")
    state = SessionStateFile.beside(database)
    assert state is not None
    assert state.attributed_caller("pending-use") == "claude:sess-a/agent:ag-1"

    assert reminder_hook.main("claude", json.dumps({
        "hook_event_name": "SubagentStop", "cwd": str(project), "session_id": "sess-a",
        "agent_id": "ag-1",
    })) == 0

    assert state.written_nos_for("claude:sess-a/agent:ag-1") == ()
    assert state.attributed_caller("pending-use") is None


def test_an_unattributed_claude_call_says_so_with_its_reason(
    project: Path, database: str, stage: SurfaceStage,
) -> None:
    server = _server(stage)
    first = _call(server, "get_subtree", {})
    # 결속 전 — 어느 호스트인지 모르면 고지하지 않는다.
    assert _notices(first) == []
    _bind(project, "sess-a", first)

    plain = _call(server, "get_subtree", {})
    assert _notices(plain) == [{"kind_tag": NOTICE_CALLER_UNATTRIBUTED,
                                "reason_tag": REASON_NO_TOOL_USE_ID}]
    missing = _call(server, "get_subtree", {}, "never-recorded")
    assert _notices(missing)[0]["reason_tag"] == REASON_NO_ATTRIBUTION_RECORD

    _pre_tool_use(project, "sess-a", "recorded")
    assert _notices(_call(server, "get_subtree", {}, "recorded")) == []

    state = SessionStateFile.beside(database)
    assert state is not None
    state.path.write_text("{broken", encoding="utf-8")
    broken = _call(server, "get_subtree", {}, "recorded")
    assert _notices(broken)[0]["reason_tag"] == REASON_ATTRIBUTION_UNREADABLE


def test_a_codex_connection_without_thread_meta_says_so(
    project: Path, stage: SurfaceStage,
) -> None:
    """Codex 의 미귀속도 조용히 연결의 세션으로 떨어지지 않는다."""
    server = _server(stage)
    _bind(project, "codex-sess", _call(server, "get_subtree", {}), host="codex")
    assert _notices(_call(server, "get_subtree", {})) == [
        {"kind_tag": NOTICE_CALLER_UNATTRIBUTED, "reason_tag": REASON_NO_CODEX_THREAD_META}
    ]


def test_a_server_without_attribution_is_unchanged(stage: SurfaceStage) -> None:
    server = build_conversation_server(stage.assembly, "ctx-plain")
    assert _notices(_call(server, "get_subtree", {}, "anything")) == []


# ------------------------------------------------------------ 열람 장부


def test_ledgers_are_per_caller_and_the_main_epoch_clears_its_agents(tmp_path: Path) -> None:
    state = SessionStateFile(tmp_path / "session_state.json")
    main = SessionKey("claude", "s1")
    state.announce_epoch(main, "startup")

    def epochs(caller: str) -> CallerEpochs:
        session = main_session_of(caller)
        return CallerEpochs(lambda: state.session_epoch_token(session), caller)

    ledger = CallerScopedBodies(None, epochs)
    parent = CallerResolution(caller_key="claude:s1")
    child = CallerResolution(caller_key="claude:s1/agent:a1")
    with attributed_as(parent):
        ledger.refreshed()
        ledger.record(7, 1)
        assert ledger.remembers(7, 1)
    with attributed_as(child):
        ledger.refreshed()
        assert not ledger.remembers(7, 1)
        ledger.record(8, 1)
    # 귀속 없는 호출은 연결의 장부 그대로다.
    assert not ledger.remembers(7, 1) and not ledger.remembers(8, 1)

    state.announce_epoch(main, "compact")
    with attributed_as(parent):
        ledger.refreshed()
        assert not ledger.remembers(7, 1)
    with attributed_as(child):
        ledger.refreshed()
        assert not ledger.remembers(8, 1)

    assert ledger.forget_caller("claude:s1/agent:a1") is True
    assert ledger.caller_keys() == ("claude:s1",)
