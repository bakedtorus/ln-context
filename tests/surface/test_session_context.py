"""직접 stdio 의 연결 문맥 — 응답의 식별자·훅의 결속·세션별 장부.

무대는 실 조립 하나 위에 문맥 둘이다: 호스트 세션 A 와 B 가 같은 저장소의 서버를
각각 스폰한 꼴. 한쪽의 compact 가 다른 쪽의 장부를 비우지 않고, 같은 조립의 잠금이
둘을 직렬화하며, 부재로 선 서버가 저장소를 만나도 제 문맥을 잃지 않는다.
"""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any, Dict, List

import pytest
from concept_sentence import concept_verb_parts
from surface_stage import SurfaceStage, index_nos, notices_of, stage_settings

from lncontextservice.access.request_wire import CLIENT_CONTEXT_KEY
from lncontextservice.hooks import post_tool_dispatch, session_start
from lncontextservice.hooks.hook_journal import JOURNAL_FILE_NAME, HookJournal
from lncontextservice.hooks.hook_site import HookSite
from lninstallbase.locations import InstallerLocations
from lncontextservice.installer.project_wiring import install_project
from lncontext.interface_text import (
    NOTICE_CONTEXT_EPOCH_CLEARED,
    NOTICE_BODIES_SENT_IN_FULL,
    NOTICE_SESSION_UNBOUND,
    text,
)
from lncontextservice.surface.context_stamp import client_context_of
from lncontextservice.surface.delivered_bodies import (
    PROJECT_INSTALL_LINE,
    SUSPENDED_LEGACY_MARK_ONLY,
    SUSPENDED_NOT_BOUND,
)
from lncontextservice.surface.compaction_mark import CompactionMark
from lncontextservice.surface.mcp_server import McpServer, build_conversation_server
from lncontextservice.surface.session_state import (
    BIND_BOUND,
    BIND_CONFLICT,
    BIND_IDEMPOTENT,
    SessionKey,
    SessionStateFile,
)
from lncontext.store.store_discovery import discover_store
from lncontextservice.surface.store_opening import PendingStore
from lncontextservice.surface.tool_catalog import default_catalog

CONCEPT = "concept"


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / ".ln_context").mkdir(parents=True)
    return root


@pytest.fixture()
def stage(project: Path) -> Any:
    built = SurfaceStage(str(project / ".ln_context" / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _call(server: McpServer, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """도구 하나의 JSON-RPC 왕복 — 봉투째 돌려준다(식별자는 봉투의 문면에 있다)."""
    answered = server.handle(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
         "params": {"name": name, "arguments": arguments}}
    )
    assert answered is not None
    return answered


def _surface(answered: Dict[str, Any]) -> Dict[str, Any]:
    return json.loads(answered["result"]["content"][0]["text"])


def _draft(server: McpServer, stage: SurfaceStage, summary: str) -> Dict[str, Any]:
    assert _surface(_call(server, "declare_roles", {"role_names": ["designer"]}))["ok"]
    # concept 의 초안은 그 전용 문으로 연다.
    return _surface(_call(server, "create_concept_draft", {
        "subject_noun_nos": [stage.subject_noun()], **concept_verb_parts(summary),
        "source_text": "시험 결정", "reason_text": f"{summary}의 본문",
        "parent_no": stage.other_generation(), "author_text": "시험",
    }))


def _already(answer: Dict[str, Any]) -> List[int]:
    assert answer["ok"], answer
    return index_nos(answer["result"]["similarity_report"].get("already_shown_nos", []))


def _hook_bind(project: Path, session_id: str, answered: Dict[str, Any], host: str = "claude") -> None:
    """PostToolUse 훅 하나 — 호스트가 넘기는 대로 도구 응답을 payload 에 싣는다."""
    _post_response(project, session_id, answered["result"], host)


def _post_response(project: Path, session_id: str, response: Any, host: str = "claude") -> None:
    """PostToolUse 훅 하나 — ``tool_response`` 칸에 *response* 를 그대로 싣는다."""
    code = post_tool_dispatch.dispatch(host, json.dumps({
        "hook_event_name": "PostToolUse", "cwd": str(project), "session_id": session_id,
        "tool_name": "mcp__ln-context__create_draft", "tool_input": {},
        "tool_response": response, "tool_use_id": f"call-{session_id}",
    }))
    assert code == 0


def _compact(project: Path, session_id: str) -> None:
    session_start.run_hook(
        session_start.HOOK_NAME, session_start.handle,
        json.dumps({"hook_event_name": "SessionStart", "source": "compact",
                    "cwd": str(project), "session_id": session_id}),
        namespace="claude",
    )


def _stage_outcomes(project: Path) -> Dict[str, str]:
    """통합 진입점의 마지막 단계 진단 — 일지의 마지막 stages 줄."""
    journal = HookJournal.beside(str(project / ".ln_context" / "store.sqlite3"), "stage").log()
    assert journal is not None and journal.path().name == JOURNAL_FILE_NAME
    rows = [json.loads(line) for line in journal.lines() if 'stages' in line]
    document = json.loads(rows[-1]["note"])
    return {row["stage"]: row["outcome"] for row in document["stages"]}


# ------------------------------------------------------------------ 응답의 식별자


def test_a_conversation_server_stamps_its_context_into_every_tool_answer(stage: SurfaceStage) -> None:
    server = build_conversation_server(stage.assembly, "ctx-a")

    answered = _call(server, "get_subtree", {})

    assert client_context_of(answered["result"]) == "ctx-a"
    assert _surface(answered)[CLIENT_CONTEXT_KEY] == "ctx-a"
    listed = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert listed is not None and CLIENT_CONTEXT_KEY not in json.dumps(listed)
    # 공개 도구의 인자는 늘지 않았다 — 식별자는 응답의 것이다.
    assert all(
        CLIENT_CONTEXT_KEY not in json.dumps(tool["inputSchema"]) for tool in listed["result"]["tools"]
    )


def test_a_server_without_a_context_stamps_nothing(stage: SurfaceStage) -> None:
    from lncontextservice.surface.mcp_server import build_server

    answered = _call(build_server(stage.assembly), "get_subtree", {})
    assert client_context_of(answered["result"]) == ""


# ------------------------------------------------------------------ 훅의 결속


def test_the_post_tool_hook_binds_the_session_to_the_answering_context(
    project: Path, stage: SurfaceStage,
) -> None:
    server = build_conversation_server(stage.assembly, "ctx-a")
    answered = _call(server, "get_subtree", {})

    _hook_bind(project, "S-A", answered)

    state = SessionStateFile.beside(stage.assembly.database_path() or "")
    assert state is not None and state.bound_session_of("ctx-a") == "claude:S-A"
    assert _stage_outcomes(project)["bind"] == BIND_BOUND
    _hook_bind(project, "S-A", answered)
    assert _stage_outcomes(project)["bind"] == BIND_IDEMPOTENT
    # 다른 세션의 훅이 같은 문맥을 주장하면 충돌이다 — 덮어쓰지 않는다.
    _hook_bind(project, "S-B", answered)
    assert _stage_outcomes(project)["bind"] == BIND_CONFLICT
    assert state.bound_session_of("ctx-a") == "claude:S-A"


def test_a_hook_without_a_session_id_binds_nothing(project: Path, stage: SurfaceStage) -> None:
    server = build_conversation_server(stage.assembly, "ctx-a")
    answered = _call(server, "get_subtree", {})

    _hook_bind(project, "", answered)

    state = SessionStateFile.beside(stage.assembly.database_path() or "")
    assert state is not None and state.bound_session_of("ctx-a") == ""
    assert _stage_outcomes(project)["bind"] == "unidentified"


def test_the_direct_site_reads_the_same_key_the_server_stamped(project: Path, stage: SurfaceStage) -> None:
    """추출과 삽입이 한 부품이다 — 호스트 봉투 네 겹 안에서도 같은 키를 찾는다."""
    server = build_conversation_server(stage.assembly, "ctx-a")
    answered = _call(server, "get_subtree", {})
    site = HookSite(stage.assembly.database_path() or "", SessionKey("codex", "S"))

    wrapped = json.dumps(answered["result"])  # Codex 는 응답을 문자열로 넘긴다
    assert site.note_tool_response("mcp__ln_context__get_subtree", wrapped) == BIND_BOUND
    assert site.note_tool_response("Bash", wrapped) is None  # ln-context 도구가 아니다


# ------------------------------------------------------------------ Claude 의 내용 블록 열


def _block_list(answered: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Claude Code 가 MCP PostToolUse 의 ``tool_response`` 로 싣는 꼴 — 봉투의 ``content`` 열.

    The design mcp__stub__echo 응답이 이 꼴이었다: ``[{"type": "text", "text": "…"}]``.
    """
    blocks = answered["result"]["content"]
    assert isinstance(blocks, list) and len(blocks) == 1 and blocks[0]["type"] == "text"
    return list(blocks)


def test_a_block_list_answer_yields_the_client_context(stage: SurfaceStage) -> None:
    server = build_conversation_server(stage.assembly, "ctx-a")
    answered = _call(server, "get_subtree", {})

    assert client_context_of(_block_list(answered)) == "ctx-a"


def test_one_claude_post_tool_use_with_a_block_list_binds_the_session(
    project: Path, stage: SurfaceStage,
) -> None:
    server = build_conversation_server(stage.assembly, "ctx-a")
    answered = _call(server, "get_subtree", {})

    _post_response(project, "S-A", _block_list(answered))

    assert _stage_outcomes(project)["bind"] == BIND_BOUND
    state = SessionStateFile.beside(stage.assembly.database_path() or "")
    assert state is not None and state.bound_session_of("ctx-a") == "claude:S-A"


def test_the_string_and_envelope_shapes_still_bind_through_the_hook(
    project: Path, stage: SurfaceStage,
) -> None:
    server = build_conversation_server(stage.assembly, "ctx-a")
    answered = _call(server, "get_subtree", {})
    other = build_conversation_server(stage.assembly, "ctx-b")
    answered_b = _call(other, "get_subtree", {})

    _post_response(project, "S-A", json.dumps(answered["result"]), host="codex")
    assert _stage_outcomes(project)["bind"] == BIND_BOUND
    _post_response(project, "S-B", answered_b["result"])
    assert _stage_outcomes(project)["bind"] == BIND_BOUND

    state = SessionStateFile.beside(stage.assembly.database_path() or "")
    assert state is not None
    assert state.bound_session_of("ctx-a") == "codex:S-A"
    assert state.bound_session_of("ctx-b") == "claude:S-B"


@pytest.mark.parametrize("shape", ["two_blocks", "image_block", "unknown"])
def test_two_blocks_a_non_text_block_or_an_unknown_shape_do_not_bind(
    project: Path, stage: SurfaceStage, shape: str,
) -> None:
    server = build_conversation_server(stage.assembly, "ctx-a")
    blocks = _block_list(_call(server, "get_subtree", {}))
    response: Any = {
        "two_blocks": blocks + blocks,
        "image_block": [{"type": "image", "data": blocks[0]["text"]}],
        "unknown": 7,
    }[shape]

    assert client_context_of(response) == ""
    _post_response(project, "S-A", response)

    assert _stage_outcomes(project)["bind"] == "ok"  # 결속할 것이 없었다
    state = SessionStateFile.beside(stage.assembly.database_path() or "")
    assert state is not None and state.bound_session_of("ctx-a") == ""


# ------------------------------------------------------------------ A/B 격리


def test_two_sessions_on_one_assembly_keep_separate_ledgers(project: Path, stage: SurfaceStage) -> None:
    """A 의 compact 는 A 에게만 재공급이고 B 는 그대로다(설계 수용 시험)."""
    sibling = stage.number_of("자리를 지키는 컨셉", CONCEPT, stage.generation())
    a = build_conversation_server(stage.assembly, "ctx-a")
    b = build_conversation_server(stage.assembly, "ctx-b")
    _hook_bind(project, "S-A", _call(a, "get_subtree", {}))
    _hook_bind(project, "S-B", _call(b, "get_subtree", {}))

    assert sibling not in _already(_draft(a, stage, "A 첫 물음"))
    assert sibling not in _already(_draft(b, stage, "B 첫 물음"))  # A 가 봤어도 B 는 처음이다
    assert sibling in _already(_draft(a, stage, "A 둘째 물음"))
    assert sibling in _already(_draft(b, stage, "B 둘째 물음"))

    _compact(project, "S-A")

    declared = _surface(_call(a, "declare_roles", {"role_names": ["designer"]}))
    assert notices_of(declared, NOTICE_CONTEXT_EPOCH_CLEARED)  # 새 문맥의 첫 호출이 비움을 알린다
    fresh = _draft(a, stage, "A compact 뒤 물음")
    assert sibling not in _already(fresh)
    assert sibling in _already(_draft(b, stage, "B 는 그대로"))


def test_an_unbound_context_suspends_elision_and_a_compact_before_binding_still_lands(
    project: Path, stage: SurfaceStage,
) -> None:
    """결속 전의 «이미 줬다»는 근거가 아니다; 결속보다 먼저 온 신호도 잃지 않는다."""
    sibling = stage.number_of("자리를 지키는 컨셉", CONCEPT, stage.generation())
    a = build_conversation_server(stage.assembly, "ctx-a")
    assert _surface(_call(a, "declare_roles", {"role_names": ["designer"]}))["ok"]
    first = _surface(_call(a, "create_concept_draft", {
        "subject_noun_nos": [stage.subject_noun()], **concept_verb_parts("결속 전 물음"),
        "source_text": "시험 결정", "reason_text": "본문",
        "parent_no": stage.other_generation(), "author_text": "시험",
    }))
    assert not notices_of(first, NOTICE_BODIES_SENT_IN_FULL)
    assert first["ok"] is True and first["result"]["draft_no"] > 0
    committed = _surface(_call(
        a, "commit_draft", {
            **first["result"]["commit_calls"]["commit_draft"]["arguments"],
        },
    ))
    assert committed["ok"] is True
    assert not notices_of(committed, NOTICE_BODIES_SENT_IN_FULL)  # 같은 사실을 두 고지로 싣지 않는다
    notice = notices_of(committed, NOTICE_SESSION_UNBOUND)
    assert notice and notice[0]["reason_tag"] == SUSPENDED_NOT_BOUND
    assert notice[0]["message_text"] == text("notice.session_unbound", installer_command=PROJECT_INSTALL_LINE)
    saved_no = committed["result"]["node_no"]
    saved = _surface(_call(a, "get_nodes", {"node_nos": [saved_no]}))
    assert saved["ok"] is True
    assert notices_of(saved, NOTICE_SESSION_UNBOUND)  # 결속될 때까지 응답마다
    # concept 의 본문은 그 명세가 렌더한 글이다.
    assert saved["result"]["entries"][0]["item"]["body_text"].endswith("Reason: 본문\nSource: 시험 결정")
    assert sibling not in _already(_draft(a, stage, "결속 전 둘째 물음"))  # 보류 — 전문이다

    _compact(project, "S-A")  # 결속보다 먼저 온 신호
    _hook_bind(project, "S-A", _call(a, "get_subtree", {}))

    bound = _draft(a, stage, "결속 뒤 첫 물음")
    assert not notices_of(bound, NOTICE_SESSION_UNBOUND)  # 결속이 서면 고지가 멎는다
    assert sibling not in _already(bound)
    state = SessionStateFile.beside(stage.assembly.database_path() or "")
    assert state is not None and state.reading_for("ctx-a").token is None  # 결속·epoch 1 을 소비했다
    assert sibling in _already(_draft(a, stage, "결속 뒤 둘째 물음"))


def test_a_legacy_mark_on_the_new_path_suspends_elision_even_when_bound(project: Path, stage: SurfaceStage) -> None:
    """옛 판의 훅이 찍은 전역 표식은 세션 신호가 아니다 — 결속이 있어도 미지원으로 드러난다."""
    sibling = stage.number_of("자리를 지키는 컨셉", CONCEPT, stage.generation())
    a = build_conversation_server(stage.assembly, "ctx-a")
    _hook_bind(project, "S-A", _call(a, "get_subtree", {}))
    _draft(a, stage, "첫 물음")
    assert sibling in _already(_draft(a, stage, "둘째 물음"))

    CompactionMark.beside(stage.assembly.database_path() or "").stamp(9_999_999_999.0, "old hook")

    first_call = _surface(_call(a, "declare_roles", {"role_names": ["designer"]}))
    suspended = _draft(a, stage, "옛 표식 뒤 물음")
    assert sibling not in _already(suspended)
    notice = notices_of(first_call, NOTICE_BODIES_SENT_IN_FULL) or notices_of(suspended, NOTICE_BODIES_SENT_IN_FULL)
    assert notice and notice[0]["reason_tag"] == SUSPENDED_LEGACY_MARK_ONLY
    # 보류 중에는 매 호출이 전문이다 — 세션 간 생략이 없다.
    assert sibling not in _already(_draft(a, stage, "보류 중 또 물음"))


# ------------------------------------------------------------------ 부재 저장소의 재발견


@pytest.fixture()
def absent_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "무배선프로젝트"
    root.mkdir()
    monkeypatch.chdir(root)
    return root


def test_a_store_found_during_a_call_keeps_the_connection_context(absent_root: Path) -> None:
    """부재로 선 서버가 저장소를 만나도 문맥은 그대로다."""
    pending = PendingStore(stage_settings(), lambda: "http://127.0.0.1:1", discover_store(absent_root).statement())
    server = McpServer(default_catalog(), pending=pending, context_id="ctx-pending")
    call = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": "get_subtree", "arguments": {}}})
    sink = io.StringIO()
    try:
        server.serve(io.StringIO(call + "\n"), sink)
        install_project(absent_root, InstallerLocations.from_runtime(), make_store=True)
        server.serve(io.StringIO(call + "\n"), sink)
        lines = [json.loads(line) for line in sink.getvalue().splitlines()]
        answers = [line for line in lines if "result" in line]
        assert len(answers) == 2
        assert all(client_context_of(one["result"]) == "ctx-pending" for one in answers)
        # 재발견한 조립 위의 문도 세션 장부다 — 훅의 결속이 그 문맥에 선다.
        state = SessionStateFile.beside(str(absent_root / ".ln_context" / "store.sqlite3"))
        assert state is not None
        assert state.bind(SessionKey("claude", "S"), "ctx-pending").kind == BIND_BOUND
    finally:
        pending.stop()
