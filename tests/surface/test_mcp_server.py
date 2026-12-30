"""MCP wire — 봉투만 바꾼다 (계약 «그 밖의 동사는 표현이 존재하지 않는다»).

과녁 넷: 1) 표면 전수가 그대로 tool 목록이다 2) tool의 거절은 프로토콜 오류가
아니라 ``isError`` 를 켠 **답**이다 3) 없는 이름은 조용한 404가 아니라 문장으로
거절된다 4) 실행 형태의 문면(도움말·결손 실패)이 «무엇이 왜 필요한가»를 다 말한다.
"""

from __future__ import annotations

import copy
import io
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Mapping, Sequence, Tuple

import pytest
from surface_stage import (
    SurfaceStage,
    one_notice,
    stage_settings,
)

from lncontextservice.surface import store_opening
from lncontextservice.surface.fault_log import FaultLog
from lncontext.body.corpus_assembly import MEASURED_MODEL
from lninstallbase.locations import InstallerLocations
from lncontextservice.installer.project_wiring import install_project
from lncontextservice.plugin_skill import warm_up_manual
from lncontextservice.plugin_skill import SESSION_START_TRANSPORT
from lncontext.search.region_embedder import model_pull_command
from lncontextservice.surface.mcp_server import (
    TOOL_LIST_CHANGED,
    McpServer,
    build_server,
    main,
)
from lncontextservice.surface.server_environment import (
    DEFAULT_LOG_LEVEL,
    DEFAULT_PROTOCOL_VERSION,
    ENV_PROFILE_HOME,
    LOG_LEVEL_OPTION,
    SEARCH_SETTINGS_HELP,
)
from lncontextservice.search_settings import MISSING_EMBED_HOST_ACTION, SEARCH_SETTINGS_FILE_NAME
from search_settings_stage import stand_search_settings
from lncontextservice.surface.store_opening import PendingStore
from lncontextservice.surface.request_shape import INTEGER, Field, shape_of
from lncontext.store.store_discovery import (
    STORE_DIRECTORY_NAME,
    discover_store,
)
from lncontext.interface_text import (
    ROOT_NODE_NO,
    EXPECTED_REQUIRED,
    NOTICE_STORE_OPENED_DURING_CALL,
    REASON_INTERNAL_FAULT,
    REASON_STORE_ABSENT,
    REFUSAL_FIX_ARGUMENT,
    REFUSAL_NOT_RECOVERABLE,
    REFUSAL_USE_OTHER_TOOL,
    SCOPE_READ,
)
from lncontextservice.surface.surface_response import answered
from lncontextservice.surface.tool_catalog import ToolSpec, default_catalog

_EXPECTED_TOOLS = {
    "create_draft",
    # 명사·컨셉의 전용 문 넷.
    "create_noun_draft",
    "modify_and_commit_noun_draft",
    "create_concept_draft",
    "modify_and_commit_concept_draft",
    "commit_draft",
    "modify_and_commit_draft",
    "commit_draft_as_verdict",
    "modify_and_commit_draft_as_verdict",
    "discard_draft",
    "move_subtree_if_none_resolved",
    "move_leaf_to_other_stage",
    # 컨셉을 뿌리로 하는 subtree의 이동.
    "move_concept_subtree",
    "supersede_node_by_newer_leaf",
    # 과다하거나 섞인 node를 둘로 가르는 문.
    "split_node_by_chunks",
    # 반성 결론 인수의 사후 표시.
    "mark_citation_as_reflection_followup",
    "retrieve_nodes",
    "get_nodes",
    "get_changelog_of_node",
    "get_node_revision",
    "get_subtree",
    "get_unresolved_leaves",
    "get_links_around_nodes",
    "get_changelog_during_period",
    "get_upstream_report",
    "get_work_chain_omitting_bodies_in_context",
    "export_to_backup",
    # 복구 병합의 문 다섯.
    "plan_recovery_merge",
    "get_recovery_merge",
    "decide_recovery_bundle",
    "apply_recovery_merge",
    "rehearse_recovery_merge",
    "get_recovery_origin",
    # 호출자의 쓰기 집합.
    "declare_roles",
    # 일의 판단 원장을 쓰는 문 넷과 밀린 일 조회.
    "claim_parent_coverage",
    "set_node_priority",
    "defer_node_until",
    "cancel_node_deferral",
    "get_waiting_work",
    # 처분의 문 둘.
    "close_node_as_legacy",
    "mark_citation_as_takeover",
    # 프로젝트 사이 메시지의 문 셋과 안 읽은 메시지.
    "send_project_message",
    "get_project_messages",
    "wait_for_project_message",
    "get_unread_project_messages",
}


def _server(stage: SurfaceStage) -> McpServer:
    return build_server(stage.assembly)


def test_direct_without_verified_registration_refuses_receipt_metadata(stage: SurfaceStage) -> None:
    from lncontextservice.surface.request_transport import REQUEST_META

    answer = _server(stage).handle({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
            "name": "create_draft", "arguments": {
                "summary_text": "must not execute", "body_text": "body",
                "stage_name": "generation", "parent_no": 0,
            }, "_meta": {REQUEST_META: {}},
        },
    })
    assert answer is not None
    response = json.loads(answer["result"]["content"][0]["text"])
    assert response["rejection"]["faults"][0]["code"] == "NOT_RECOVERABLE"
    assert response["rejection"]["faults"][0]["reason_tag"] == "request_recovery_unsupported"


def _call(
    server: McpServer, name: str, arguments: Dict[str, Any]
) -> Dict[str, Any]:
    answered = server.handle(
        {
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments},
        }
    )
    assert answered is not None
    result = answered["result"]
    assert isinstance(result, dict)
    return result


def test_initialize_echoes_the_clients_protocol(stage: SurfaceStage) -> None:
    answered = _server(stage).handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"protocolVersion": "2025-03-26"},
        }
    )
    assert answered is not None
    assert answered["result"]["protocolVersion"] == "2025-03-26"
    assert answered["result"]["serverInfo"]["name"] == "ln_context"
    instructions = answered["result"]["instructions"]
    assert instructions == warm_up_manual()
    # Codex 공식 권고: 도구를 고르는 때에도 보이도록 첫 512자가 자립한다.
    head = instructions[:512]
    assert "Reading is unconditional" in head
    assert "record-tool calls are conditional" in head

    silent = _server(stage).handle(
        {"jsonrpc": "2.0", "id": 2, "method": "initialize"}
    )
    assert silent is not None
    assert silent["result"]["protocolVersion"] == DEFAULT_PROTOCOL_VERSION


def test_hook_transport_keeps_manual_out_of_each_codex_description(
    stage: SurfaceStage,
) -> None:
    server = build_server(stage.assembly, manual_transport=SESSION_START_TRANSPORT)
    initialized = server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    listed = server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert initialized is not None and listed is not None
    instructions = initialized["result"]["instructions"]
    assert "Read the full ln-context operating manual" in instructions
    assert "Manual file:" in instructions
    assert len(instructions) < 1024
    manual = warm_up_manual()
    # Codex Code mode decorates every tool with the namespace instructions.
    decorated = [instructions + "\n\n" + tool["description"] for tool in listed["result"]["tools"]]
    assert all(manual not in description for description in decorated)
    assert all("## Procedure" not in description for description in decorated)


def test_tools_list_is_the_whole_surface_set(stage: SurfaceStage) -> None:
    answered = _server(stage).handle(
        {"jsonrpc": "2.0", "id": 3, "method": "tools/list"}
    )
    assert answered is not None
    tools = answered["result"]["tools"]
    assert {tool["name"] for tool in tools} == _EXPECTED_TOOLS
    for tool in tools:
        schema = tool["inputSchema"]
        # 선언 밖 키는 스키마에서도 닫힌다(검증과 광고가 한 선언에서 나온다).
        assert schema["additionalProperties"] is False
        assert tool["description"].strip()
        # Server-wide instructions belong to initialize, not eighteen copies
        # in tools/list. A host may decorate these descriptions afterwards.
        assert warm_up_manual() not in tool["description"]
    drafted = next(tool for tool in tools if tool["name"] == "create_draft")
    assert set(drafted["inputSchema"]["required"]) == {
        "summary_text",
        "body_text",
        "stage_name",
        "parent_no",
    }
    # 인자 표는 스키마와 한 사실이다 — 이름·꼴·필수 여부가 설명에 그대로 선다
    # (전수 대조는 tests/surface/test_tool_catalog.py 가 진다).
    for row in (
        "  summary_text (str, required)",
        "  body_text (str, required)",
        "  stage_name (str, required)",
        "  parent_no (int, required)",
    ):
        assert row in drafted["description"]
    assert (
        drafted["inputSchema"]["properties"]["summary_text"]["maxLength"]
        == 120
    )
    # 명시 병립 지정도 «검증과 광고가 한 선언»을 지난다(인용과 같은 꼴).
    unchanged = next(
        tool for tool in tools if tool["name"] == "commit_draft"
    )
    edited = next(
        tool for tool in tools if tool["name"] == "modify_and_commit_draft"
    )
    assert set(unchanged["inputSchema"]["required"]) == {
        "draft_no", "parent_no"
    }
    assert not {
        "summary_text", "body_text", "stage_name", "verdict_tag"
    } & set(unchanged["inputSchema"]["properties"])
    assert set(edited["inputSchema"]["required"]) == {
        "draft_no", "summary_text", "body_text", "stage_name", "parent_no"
    }
    assert "verdict_tag" not in edited["inputSchema"]["properties"]
    for commit in (unchanged, edited):
        complements = commit["inputSchema"]["properties"][
            "sibling_complement_nos"
        ]
        assert complements["type"] == "array"
        assert complements["items"] == {"type": "integer"}


def test_a_tool_call_round_trips_a_surface_answer(
    stage: SurfaceStage,
) -> None:
    result = _call(
        _server(stage),
        "create_draft",
        {
            "summary_text": "wire 컨셉",
            "body_text": "wire 컨셉의 본문",
            # 문의 왕복만 잰다 — 뿌리 아래 idea 다(concept 의 초안은 그 전용 문으로만 열린다).
            "stage_name": "idea",
            "parent_no": ROOT_NODE_NO,
        },
    )
    assert result["isError"] is False
    # 문면 하나가 유일한 답이다 — 같은 답의 사본을 함께 싣지 않는다.
    assert "structuredContent" not in result
    payload = json.loads(result["content"][0]["text"])
    # 성공에는 문 이름을 되돌리지 않는다 — 부른 쪽이 안다.
    assert "tool_label" not in payload
    assert payload["ok"] is True
    assert isinstance(payload["result"]["draft_no"], int)
    number = payload["result"]["draft_no"]
    doors = payload["result"]["commit_calls"]
    unchanged = doors["commit_draft"]
    assert unchanged == {
        "arguments": {
            "draft_no": number,
            "parent_no": ROOT_NODE_NO,
        },
        "optional_argument_names": [
            "cited_nos",
            "sibling_complement_nos",
            "decision_fit_by_no",
            "followed_up_reflection_nos",
            "covers_parent_tag",
            "remaining_sibling_nos",
            "taken_over_nos",
            "supersedes_own_recent_no",
            "replacement_reason_no",
            "author_text",
            "decision_relevance_tag",
            "relevance_decision_no",
        ],
    }
    edited = doors["modify_and_commit_draft"]
    assert "tool" not in edited
    assert edited["required_argument_names"] == [
        "summary_text", "body_text", "stage_name"
    ]
    assert edited["arguments"] == unchanged["arguments"]
    assert (
        edited["optional_argument_names"]
        == unchanged["optional_argument_names"]
    )
    # 판정으로 닫는 두 문도 같은 자리에서 고른다 — 판정 값 칸은 없다:
    # 그대로 닫는 문은 더할 필수 인자가 없어 그 목록이 빠진다.
    closing = doors["commit_draft_as_verdict"]
    assert "tool" not in closing
    assert "required_argument_names" not in closing
    assert closing["arguments"] == unchanged["arguments"]
    edited_closing = doors["modify_and_commit_draft_as_verdict"]
    assert "tool" not in edited_closing
    assert edited_closing["required_argument_names"] == [
        "summary_text", "body_text", "stage_name"
    ]


def test_a_refusal_is_an_answer_not_a_protocol_error(
    stage: SurfaceStage,
) -> None:
    result = _call(_server(stage), "get_nodes", {})
    assert result["isError"] is True
    payload = json.loads(result["content"][0]["text"])
    assert payload["ok"] is False
    fault = payload["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert (fault["argument_name"], fault["expected"]) == (
        "node_nos",
        EXPECTED_REQUIRED,
    )


def test_write_call_logs_shape_coordinates_outcome_and_elapsed_without_body(
    stage: SurfaceStage, caplog: pytest.LogCaptureFixture,
) -> None:
    """예약→등록을 원문 없이 재구성하고 거절 코드도 같은 줄에서 읽는다."""
    server = _server(stage)
    with caplog.at_level(logging.INFO):
        drafted = _call(
            server,
            "create_draft",
            {
                "summary_text": "로그에 값이 나오면 안 되는 요지",
                "body_text": "절대로 로그에 복사하지 않을 비밀 본문",
                "stage_name": "idea",
                "parent_no": ROOT_NODE_NO,
            },
        )
        payload = json.loads(drafted["content"][0]["text"])
        arguments = payload["result"]["commit_calls"][
            "commit_draft"
        ]["arguments"]
        _call(server, "commit_draft", dict(arguments))
        _call(
            server,
            "create_draft",
            {
                "summary_text": "거절 요지",
                "body_text": "거절 본문",
                "stage_name": "idea",
                "derivation_ref": ROOT_NODE_NO,
            },
        )

    said = "\n".join(record.getMessage() for record in caplog.records)
    assert "surface call #1 started" in said
    assert "argument keys body_text, parent_no, stage_name, summary_text" in (
        said
    )
    assert f"parent_no={ROOT_NODE_NO}" in said
    assert "result=ok · draft_no=" in said
    assert "surface call #2 finished" in said
    assert "node_no=" in said
    assert "surface call #3 finished" in said
    assert f"result=refused · codes={REFUSAL_FIX_ARGUMENT}" in said
    assert "비밀 본문" not in said
    assert "로그에 값이 나오면 안 되는 요지" not in said


def test_a_name_outside_the_surface_set_is_refused_with_the_list(
    stage: SurfaceStage,
) -> None:
    """계약 — 그 밖의 동사는 표현이 존재하지 않는다.

    ★고른 이름이 «없는 동사»여야 이 시험이 성립한다 — 한 번 ``modify_item`` 이
    실제로 열리면서 이 자리가 «필수 인자 결손»을 잡게 됐다(같은 실수를 다시
    안 하도록: 문이 열릴 때마다 이 이름을 다시 고른다). ``edit_item`` 은 계약이
    이름을 배정한 적 없는 동사이고, 이름이 그럴듯한 만큼 실제로 불릴 법한 자리다.
    """
    result = _call(_server(stage), "edit_item", {})
    assert result["isError"] is True
    payload = json.loads(result["content"][0]["text"])
    fault = payload["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_USE_OTHER_TOOL
    # 부를 자리를 못 정한다 — 값이 나르는 것은 고를 수 있는 이름 전량이다.
    assert fault["tool"] is None
    for name in _EXPECTED_TOOLS:
        assert name in fault["expected"]


def test_notifications_get_no_answer(stage: SurfaceStage) -> None:
    assert (
        _server(stage).handle(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}
        )
        is None
    )


def test_surface_calls_are_serialized_across_worker_threads() -> None:
    """공유 읽기 연결·색인 커서는 서버의 호출 경계에서 한 번에 하나만 쓴다."""
    state_lock = threading.Lock()
    first_entered = threading.Event()
    second_started = threading.Event()
    release_first = threading.Event()
    overlap = threading.Event()
    active = 0
    calls = 0

    def watched(_: Mapping[str, Any]) -> Dict[str, Any]:
        nonlocal active, calls
        with state_lock:
            ordinal = calls
            calls += 1
            active += 1
            if active > 1:
                overlap.set()
        try:
            if ordinal == 0:
                first_entered.set()
                assert release_first.wait(5)
            return answered("감시 문", {"차례": ordinal}, ())
        finally:
            with state_lock:
                active -= 1

    shape = shape_of("감시 문")
    server = McpServer([ToolSpec("watched", "직렬화 감시", shape, watched, access_tag=SCOPE_READ)])

    def invoke(started: threading.Event) -> Dict[str, Any]:
        started.set()
        return _call(server, "watched", {})

    with ThreadPoolExecutor(max_workers=2) as workers:
        first_started = threading.Event()
        first = workers.submit(invoke, first_started)
        assert first_started.wait(5)
        assert first_entered.wait(5)
        second = workers.submit(invoke, second_started)
        assert second_started.wait(5)
        assert not overlap.wait(0.2)
        release_first.set()
        first.result(timeout=5)
        second.result(timeout=5)

    assert calls == 2
    assert not overlap.is_set()


def test_an_unknown_method_is_a_protocol_error(stage: SurfaceStage) -> None:
    answered = _server(stage).handle(
        {"jsonrpc": "2.0", "id": 9, "method": "resources/list"}
    )
    assert answered is not None
    assert answered["error"]["code"] == -32601


@pytest.mark.parametrize(
    "method", ["resources/list", "resources/templates/list", "prompts/list"]
)
def test_an_unadvertised_list_method_answers_not_found_and_logs_debug(
    stage: SurfaceStage, method: str, caplog: pytest.LogCaptureFixture,
) -> None:
    """광고하지 않은 능력의 탐색은 method-not-found 이되 ERROR 가 아니다."""
    with caplog.at_level(logging.DEBUG, logger="lncontextservice.surface.mcp_server"):
        answered = _server(stage).handle({"jsonrpc": "2.0", "id": 9, "method": method})
    assert answered is not None and answered["error"]["code"] == -32601
    mine = [r for r in caplog.records if method in r.getMessage()]
    assert mine and all(record.levelno == logging.DEBUG for record in mine)


def test_another_unknown_method_still_logs_an_error(
    stage: SurfaceStage, caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG, logger="lncontextservice.surface.mcp_server"):
        answered = _server(stage).handle({"jsonrpc": "2.0", "id": 9, "method": "sampling/x"})
    assert answered is not None and answered["error"]["code"] == -32601
    assert any(
        record.levelno == logging.ERROR and "sampling/x" in record.getMessage()
        for record in caplog.records
    )


def test_serve_reads_and_writes_line_delimited_json(
    stage: SurfaceStage,
) -> None:
    """프레이밍 — 줄 단위 JSON-RPC. 빈 줄은 넘기고 알림은 답하지 않는다."""
    source = io.StringIO(
        "\n".join(
            [
                json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}),
                "",
                json.dumps(
                    {"jsonrpc": "2.0", "method": "notifications/initialized"}
                ),
                json.dumps(
                    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
                ),
                "부서진 줄",
            ]
        )
        + "\n"
    )
    sink = io.StringIO()
    _server(stage).serve(source, sink)
    answers: List[Dict[str, Any]] = [
        json.loads(line) for line in sink.getvalue().splitlines()
    ]
    assert [answer["id"] for answer in answers] == [1, 2, None]
    assert answers[0]["result"] == {}
    assert len(answers[1]["result"]["tools"]) == len(_EXPECTED_TOOLS)
    assert answers[2]["error"]["code"] == -32700


# ------------------------------------------------------------ 사고 경계


def _exploding_server(
    fault_log: FaultLog, blast: BaseException
) -> McpServer:
    """한 tool이 예상 밖의 예외를 던지고, 다른 tool은 멀쩡한 서버 하나."""

    def explode(_: Mapping[str, Any]) -> Dict[str, Any]:
        raise blast

    def calm(_: Mapping[str, Any]) -> Dict[str, Any]:
        return answered("무사한 문", {"살아있다": True}, ())

    shape = shape_of("터지는 문", Field("item_no", INTEGER, "번호"))
    calm_shape = shape_of("무사한 문")
    return McpServer(
        [
            ToolSpec("boom", "터진다", shape, explode, access_tag=SCOPE_READ),
            ToolSpec("calm", "안 터진다", calm_shape, calm, access_tag=SCOPE_READ),
        ],
        fault_log=fault_log,
    )


def test_a_fault_is_answered_loudly_and_the_server_lives(
    tmp_path: Any,
) -> None:
    """★사고는 프로세스를 죽이지 않는다 — 응답으로 서고 다른 문은 살아 있다.

    2026-08-13 실 사고: 표면의 ``OperationalError`` 가 아무 데서도 안 잡혀 서버가
    내려갔고, 죽는 순간의 stderr는 파이프와 함께 유실되어 클라이언트에는
    «Connection closed» 한 줄만 남았다 — 가장 시끄러워야 할 실패가 가장 조용한
    실패가 됐다. 결정: 잡아서 loud하게 답하고 서버는 산다.
    """
    log = FaultLog(tmp_path / "fault.log")
    server = _exploding_server(log, RuntimeError("칸이 없다"))

    result = _call(server, "boom", {"item_no": 8})

    body = json.loads(result["content"][0]["text"])
    assert result["isError"] is True
    assert body["ok"] is False
    assert "rejection" not in body, "사고는 거절 칸에 눕지 않는다(다른 층)"
    assert body["fault"]["tool"] == "터지는 문"
    fault = body["fault"]["faults"][0]
    assert fault["code"] == REFUSAL_NOT_RECOVERABLE
    assert fault["reason_tag"] == REASON_INTERNAL_FAULT
    assert fault["detail"] == "RuntimeError: 칸이 없다"
    assert fault["traceback_file"] == str(tmp_path / "fault.log.0")  # 줄이 놓일 슬롯
    # 다른 문은 그대로 살아 있다 — 이것이 «서버가 산다»의 관측 가능한 꼴이다.
    assert json.loads(_call(server, "calm", {})["content"][0]["text"])["ok"]


def test_a_fault_is_written_to_the_log_beside_the_store(tmp_path: Any) -> None:
    """사고 파일의 줄은 도구 이름·거절 코드·node 번호·인자의 이름과 길이·예외의 종류, 메시지, 프레임을 싣는다."""
    path = tmp_path / "fault.log"
    faults = FaultLog(path)
    server = _exploding_server(faults, ValueError("터짐"))

    _call(server, "boom", {"item_no": 8})
    _call(server, "boom", {"item_no": 9})

    lines = faults.log().lines()
    assert len(lines) == 2, "append-only — 사고마다 한 줄"
    first = json.loads(lines[0])
    assert set(first) == {"at", "tool", "code", "reason_tag", "node_nos", "argument_lengths", "kind", "message", "chain"}
    assert first["kind"] == "ValueError" and first["message"] == "터짐"
    assert [link["kind"] for link in first["chain"]] == ["ValueError"]
    assert any("in explode" in frame for frame in first["chain"][0]["frames"])
    assert first["tool"] == "터지는 문"
    assert first["code"] == REFUSAL_NOT_RECOVERABLE
    assert first["reason_tag"] == REASON_INTERNAL_FAULT
    assert first["node_nos"] == {"item_no": 8}
    assert first["argument_lengths"] == {}
    assert first["chain"][0]["message"] == "터짐"


def test_a_broken_fault_log_never_hides_the_fault(tmp_path: Any) -> None:
    """★사고 파일에 못 적어도 사고는 응답에 그대로 선다 — 사고 위의 사고 금지."""
    unwritable = tmp_path / "없는-폴더" / "fault.log"
    server = _exploding_server(FaultLog(unwritable), RuntimeError("터짐"))

    body = json.loads(
        _call(server, "boom", {"item_no": 8})["content"][0]["text"]
    )

    fault = body["fault"]["faults"][0]
    assert fault["code"] == REFUSAL_NOT_RECOVERABLE
    assert fault["detail"] == "RuntimeError: 터짐"
    assert fault["traceback_file"] == str(unwritable.with_name("fault.log.0"))
    assert not unwritable.parent.exists()  # 사고 열은 없는 자리를 만들지 않는다


def test_a_stop_signal_is_not_a_fault(tmp_path: Any) -> None:
    """``KeyboardInterrupt`` 는 «끝내라»는 지시다 — 응답으로 바꾸면 안 끝난다."""
    server = _exploding_server(
        FaultLog(tmp_path / "fault.log"), KeyboardInterrupt()
    )
    with pytest.raises(KeyboardInterrupt):
        _call(server, "boom", {"item_no": 8})


def test_the_fault_log_sits_beside_the_database(tmp_path: Any) -> None:
    database = tmp_path / "store" / "x.sqlite3"
    database.parent.mkdir()
    assert FaultLog.beside(str(database)).path_text() == str(
        database.parent.resolve() / "fault.log.0"
    )
    # 메모리 저장소에는 «옆»이 없다 — 자리가 없는 것은 실패가 아니다.
    assert FaultLog.beside(":memory:").path_text() is None


# ------------------------------------------------------------ 실행 형태


def test_help_says_what_is_needed_and_why() -> None:
    """``--help`` 는 이름만 대지 않는다 — 무엇이·왜 필요한지 전부 말한다.

    이름만 대면 부르는 쪽이 값을 지어내게 되고, 그 순간 «자리표를 조용한
    기본값으로 채우지 않는다»가 프로세스 경계에서 무너진다.
    """
    sink = io.StringIO()
    main(["--help"], help_sink=sink)
    printed = sink.getvalue()
    for name, why in SEARCH_SETTINGS_HELP:
        assert name in printed
        assert why in printed  # 이름 옆에 «무엇이·왜»가 함께 선다
    assert SEARCH_SETTINGS_FILE_NAME in printed  # 그 키들이 서는 파일
    assert "lncontext-mcp" in printed  # 콘솔 엔트리(실행 형태)
    assert "indexing" in printed  # 배경 보강의 정직
    assert LOG_LEVEL_OPTION in printed  # 인자도 도움말이 나른다


def _recorded_levels(monkeypatch: Any) -> List[Any]:
    """``basicConfig`` 가 받은 수위 열 — 로그 설정은 값이 아니라 부작용이다."""
    recorded: List[Any] = []
    monkeypatch.setattr(
        logging,
        "basicConfig",
        lambda **fields: recorded.append(fields.get("level")),
    )
    return recorded


def test_the_log_level_argument_carries_the_level(monkeypatch: Any, tmp_path: Path) -> None:
    """수위는 배선(env)이 아니라 **이 한 번의 실행**에 붙는다.

    기동은 접속처 결손에서 멈추는데(그 검사가 로그 설정 **바로 뒤**다), 그
    자리까지는 이미 수위가 정해져 있다 — 그래서 이 무대가 기동 전체를 안 세우고
    그 값을 본다.
    """
    monkeypatch.chdir(tmp_path)  # 이 저장소 자체가 서버 모드일 수 있다 — 빈 자리에서 잰다.
    monkeypatch.setenv(ENV_PROFILE_HOME, str(tmp_path / "빈프로필홈"))  # search_settings.json 이 없다
    recorded = _recorded_levels(monkeypatch)

    for arguments in ([], [LOG_LEVEL_OPTION, "debug"], [f"{LOG_LEVEL_OPTION}=warning"]):
        with pytest.raises(ValueError):
            main(arguments)

    assert recorded == [DEFAULT_LOG_LEVEL, "DEBUG", "WARNING"]


@pytest.mark.parametrize(
    "arguments",
    [
        [LOG_LEVEL_OPTION, "시끄럽게"],
        [LOG_LEVEL_OPTION],
        [f"{LOG_LEVEL_OPTION}="],
    ],
)
def test_a_log_level_that_is_not_a_level_is_refused_loudly(
    arguments: List[str], monkeypatch: Any, tmp_path: Path
) -> None:
    """조용히 기본으로 접으면 «켰는데 왜 안 나오지»가 침묵으로만 남는다.

    ★거절은 접속처 검사보다 **앞**이다 — 인자를 못 읽는 것은 배선의 결손이
    아니라 이 명령 자체의 결손이라, 다른 결손에 가려지면 안 된다.
    """
    monkeypatch.setenv(ENV_PROFILE_HOME, str(stand_search_settings(tmp_path / "프로필", "http://무대:11434")))

    with pytest.raises(ValueError) as raised:
        main(arguments)

    message = str(raised.value)
    assert LOG_LEVEL_OPTION in message
    assert "DEBUG" in message  # 아는 이름 전량을 함께 싣는다
    assert DEFAULT_LOG_LEVEL in message  # 안 주면 무엇이 되는지도


def test_the_help_carries_the_prescription_from_the_model_constant() -> None:
    """접속처 항의 «왜»는 모델 이름을 **그 상수에서** 읽어 처방까지 싣는다.

    도움말과 실패 번역이 같은 조립 함수를 읽으므로, 모델을 갈면 두 문면이 함께
    움직인다 — 한쪽만 낡아 엉뚱한 모델을 받게 하지 않는다.
    """
    sink = io.StringIO()
    main(["--help"], help_sink=sink)
    printed = sink.getvalue()
    assert "embed_host" in printed
    assert model_pull_command(MEASURED_MODEL) in printed


def test_the_embedding_host_is_required_like_every_placeholder(
    monkeypatch: Any, tmp_path: Path,
) -> None:
    """접속처는 숫자가 아니지만 같은 결이다 — 없으면 **기동하지 않는다**.

    코드에 적어 둔 주소는 어느 설정 파일에도 안 나타나는 암묵 전제가 된다.
    이 결손은 저장소 해소보다 **앞에서** 걸린다(부재가 저장소 문제로 위장되지
    않는다).
    """
    home = stand_search_settings(tmp_path / "프로필", embed_host=None, rerank_host="http://리랭커:1")
    monkeypatch.setenv(ENV_PROFILE_HOME, str(home))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError) as raised:
        main([])
    assert "embed_host" in str(raised.value)
    assert str(home / SEARCH_SETTINGS_FILE_NAME) in str(raised.value)


@pytest.mark.parametrize("transport", ["instructions", "session-start"])
def test_entry_point_passes_manual_transport_when_store_is_absent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, transport: str,
) -> None:
    from lncontextservice.plugin_skill import MANUAL_TRANSPORT_ENV, mcp_instructions
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(ENV_PROFILE_HOME, str(stand_search_settings(tmp_path / "프로필", "http://localhost:11434")))
    monkeypatch.setenv(MANUAL_TRANSPORT_ENV, transport)
    monkeypatch.setattr("sys.stdin", io.StringIO('{"jsonrpc":"2.0","id":1,"method":"initialize"}\n'))
    sink = io.StringIO()
    monkeypatch.setattr("sys.stdout", sink)
    main([])
    assert json.loads(sink.getvalue())["result"]["instructions"] == mcp_instructions(transport)


def test_a_missing_search_settings_file_fails_with_its_place_and_the_action(
    monkeypatch: Any, tmp_path: Path,
) -> None:
    """결손은 loud하고, 그 문면이 파일의 자리와 설치기가 쓴다는 조치를 싣는다."""
    monkeypatch.setenv(ENV_PROFILE_HOME, str(tmp_path / "빈프로필홈"))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ValueError) as raised:
        main([])
    message = str(raised.value)
    assert str(tmp_path / "빈프로필홈" / SEARCH_SETTINGS_FILE_NAME) in message
    assert MISSING_EMBED_HOST_ACTION in message


# ------------------------------------- 부재는 상태다


def _handled(
    server: McpServer, message: Dict[str, Any]
) -> Dict[str, Any]:
    """요청 하나 → 결과 칸 하나(알림이 아니라 답인 것도 함께 본다)."""
    said = server.handle(message)
    assert said is not None
    result = said["result"]
    assert isinstance(result, dict)
    return result


class _ScriptedSource:
    """줄 사이에 무대를 바꾸는 입력 — «호출 **사이에** 저장소가 생겼다»의 실물.

    프레이밍(:meth:`~lncontextservice.surface.mcp_server.McpServer.serve`)이 줄을
    당겨 갈 때마다 무대가 한 걸음 움직이므로, 서버가 첫 줄에 답한 뒤 다음 줄을
    읽기 전에 자리가 선다 — 실제 세션에서 에이전트가 거절문을 읽고 명령을
    실행하는 그 순간이다.
    """

    def __init__(
        self, lines: Sequence[str], after_first: Callable[[], Any]
    ) -> None:
        self._lines = tuple(lines)
        self._after_first = after_first

    def __iter__(self) -> Iterator[str]:
        for ordinal, line in enumerate(self._lines):
            if ordinal == 1:
                self._after_first()
            yield line + "\n"



_ABSENT_EMBED_HOST = "http://127.0.0.1:1"  # 부를 일이 없는 자리(임베딩 없는 문만).


@pytest.fixture()
def absent_root(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> Any:
    """저장소가 없는 자리에 **프로세스를 세운다** — 재해소가 여기서 걷는다.

    재해소는 기동과 같은 인자(``Path.cwd``)를 다시 읽으므로, 무대가 흔들어야
    할 것은 프로세스가 선 자리이지 함수의 인자가 아니다.
    """
    root = tmp_path / "무배선프로젝트"
    root.mkdir()
    monkeypatch.chdir(root)
    return root


def _pending_server(root: Any) -> Tuple[McpServer, PendingStore]:
    """부재로 선 서버 하나 — 문 전량을 광고하고 호출마다 다시 찾는다."""
    pending = PendingStore(
        stage_settings(), lambda: _ABSENT_EMBED_HOST, discover_store(root).statement()
    )
    return McpServer(default_catalog(), pending=pending), pending


def _counted_resolution(monkeypatch: pytest.MonkeyPatch) -> List[int]:
    """재해소가 **몇 번** 돌았나 — «찾은 뒤에는 안 돈다»를 재는 자다."""
    counted = [0]
    real = store_opening.discover_store

    def counting(cwd: Path) -> Any:
        counted[0] += 1
        return real(cwd)

    monkeypatch.setattr(store_opening, "discover_store", counting)
    return counted


def _lines(sink: io.StringIO) -> List[Dict[str, Any]]:
    return [json.loads(line) for line in sink.getvalue().splitlines()]


def test_an_absent_store_advertises_the_whole_door_set(
    absent_root: Any, stage: SurfaceStage
) -> None:
    """★문 0은 자기가 안내한 초기화를 자기가 못 보게 만든다.

    그래서 부재로 선 서버도 문 전량을 광고한다 — 이름·스키마는 저장소를 찾은
    서버의 것과 **같은 한 벌**이고, 설명만 기본 사슬 어휘로 선다.
    """
    server, pending = _pending_server(absent_root)
    try:
        listed = _handled(
            server, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        )
        found = _handled(
            _server(stage), {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}
        )
    finally:
        pending.stop()

    assert {tool["name"] for tool in listed["tools"]} == _EXPECTED_TOOLS
    assert [tool["name"] for tool in listed["tools"]] == [
        tool["name"] for tool in found["tools"]
    ]
    # 저장소 전의 광고는 본문을 받는 세 문의 body_text에 상한 수를 싣지 않는다; 그 밖은 같은 한 벌이다.
    body_taking = {"create_draft", "modify_and_commit_draft", "modify_and_commit_draft_as_verdict"}

    def without_body_limit(tool: Any) -> Any:
        schema = copy.deepcopy(tool["inputSchema"])
        if tool["name"] in body_taking:
            schema["properties"]["body_text"].pop("maxLength")
        return schema

    for tool in listed["tools"]:
        if tool["name"] in body_taking:
            assert "maxLength" not in tool["inputSchema"]["properties"]["body_text"], tool["name"]
    assert [tool["inputSchema"] for tool in listed["tools"]] == [
        without_body_limit(tool) for tool in found["tools"]
    ]
    for tool in listed["tools"]:
        assert tool["description"].strip()


def test_a_server_whose_list_can_change_says_so_in_the_handshake(
    absent_root: Any, stage: SurfaceStage
) -> None:
    """목록이 바뀔 수 있는 서버가 거짓을 선언하면 호스트는 갱신을 못 받는다."""
    server, pending = _pending_server(absent_root)
    try:
        absent = _handled(
            server, {"jsonrpc": "2.0", "id": 1, "method": "initialize"}
        )
    finally:
        pending.stop()
    settled = _handled(
        _server(stage), {"jsonrpc": "2.0", "id": 2, "method": "initialize"}
    )

    assert absent["capabilities"]["tools"]["listChanged"] is True
    # 설명은 저장소의 정의에서 지어지고, 정의는 서버가 도는 동안 바뀔 수 있다.
    assert settled["capabilities"]["tools"]["listChanged"] is True


def test_a_call_while_absent_is_refused_with_the_founding_command(
    absent_root: Any,
) -> None:
    """거절문이 «무엇이·어디까지 걸었나·어느 한 줄이 이걸 세우나»를 다 싣는다."""
    server, pending = _pending_server(absent_root)
    try:
        called = _handled(
            server,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "retrieve_nodes",
                    "arguments": {"query_text": "무엇"},
                },
            },
        )
    finally:
        pending.stop()

    assert called["isError"] is True
    fault = json.loads(called["content"][0]["text"])["rejection"]["faults"][0]
    assert fault["code"] == REFUSAL_NOT_RECOVERABLE
    assert fault["reason_tag"] == REASON_STORE_ABSENT
    # 세우는 한 줄은 설치기의 그 함수에서 온다(재타이핑 금지).
    assert fault["remedy_command"] == (
        InstallerLocations.from_runtime().project_command()
    )


def test_a_malformed_request_while_absent_is_refused_by_its_shape(
    absent_root: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """★꼴 검증이 **먼저**다(잠긴 삭제 문과 같은 규율).

    부재만 답하면 요청의 다른 병이 부재 뒤에 숨어, 저장소를 세운 뒤 같은 요청이
    또 거절당한다. 검증이 앞서면 재해소를 돌리기 전에 그 병이 먼저 나온다.
    """
    counted = _counted_resolution(monkeypatch)
    server, pending = _pending_server(absent_root)
    try:
        missing = _handled(
            server,
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "create_draft",
                    "arguments": {"summary_text": "가"},
                },
            },
        )
        unknown = _handled(
            server,
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "get_nodes",
                    "arguments": {"node_nos": [1], "없는키": 1},
                },
            },
        )
    finally:
        pending.stop()

    missing_fault = json.loads(missing["content"][0]["text"])["rejection"][
        "faults"
    ][0]
    assert (missing_fault["argument_name"], missing_fault["expected"]) == (
        "body_text",
        EXPECTED_REQUIRED,
    )
    unknown_fault = json.loads(unknown["content"][0]["text"])["rejection"][
        "faults"
    ][0]
    assert unknown_fault["argument_name"] == "없는키"
    assert unknown_fault["actual"] == ["없는키"]
    assert counted[0] == 0, "꼴이 틀린 요청은 재해소까지 가지 않는다"


def test_a_store_founded_between_calls_is_assembled_on_the_next_call(
    absent_root: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """★이 시험이 설계의 병을 잠근다 — 초기화 뒤 **재시작이 없다**.

    첫 호출은 부재로 거절되고, 그 안내대로 자리가 서면 다음 호출이 그 자리에서
    조립을 세워 정상으로 답한다. 알림은 그 응답보다 **먼저** 줄에 눕고, 그 뒤의
    호출은 발견을 다시 돌지 않는다(있음은 캐시다).
    """
    counted = _counted_resolution(monkeypatch)
    server, pending = _pending_server(absent_root)
    call = json.dumps(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "get_subtree", "arguments": {}},
        }
    )
    source = _ScriptedSource(
        [call, call, call],
        after_first=lambda: install_project(
            Path(absent_root),
            InstallerLocations.from_runtime(),
            make_store=True,
        ),
    )
    sink = io.StringIO()
    try:
        server.serve(source, sink)
    finally:
        pending.stop()

    said = _lines(sink)
    assert len(said) == 4, "거절 · 알림 · 답 · 답"
    refusal = json.loads(said[0]["result"]["content"][0]["text"])
    assert refusal["ok"] is False
    assert refusal["rejection"]["faults"][0]["code"] == (
        REFUSAL_NOT_RECOVERABLE
    )
    # ★알림이 응답보다 먼저다 — 그 순서가 «목록이 바뀐 뒤의 답»을 나른다.
    assert said[1] == {"jsonrpc": "2.0", "method": TOOL_LIST_CHANGED}
    assert "id" not in said[1]
    answered = json.loads(said[2]["result"]["content"][0]["text"])
    assert said[2]["result"]["isError"] is False
    assert answered["ok"] is True
    # 「이 호출 도중에 저장소가 섰다」는 이제 고지의 **종류**이고, 「목록 갱신
    # 알림을 쐈다」는 그 종류가 쥔 값이다 — 옛 문장이 나르던 두 사실
    # 그대로다. 갱신을 무시하는 호스트의 한계는 도구 설명의 자리로 갔다.
    notice = one_notice(answered, NOTICE_STORE_OPENED_DURING_CALL)
    assert notice["list_changed_notified_flag"] is True
    # 옛 문면이 적어 주던 «어느 자리에 섰나»는 그 자리의 실물이 답한다.
    assert (Path(absent_root) / STORE_DIRECTORY_NAME).is_dir()
    # 셋째 호출은 평범한 답이다 — 고지도 알림도 다시 나오지 않는다.
    plain = json.loads(said[3]["result"]["content"][0]["text"])
    assert plain["ok"] is True
    assert "notices" not in plain
    # ★있음은 캐시다: 재해소는 부재인 동안에만 돈다(1회차 부재 + 2회차 발견).
    assert counted[0] == 2


def test_the_assembled_server_answers_from_the_founded_store(
    absent_root: Any,
) -> None:
    """전이는 문면만이 아니다 — 쓰기가 실제로 그 자리의 저장소에 눕는다."""
    server, pending = _pending_server(absent_root)
    install_project(
        Path(absent_root), InstallerLocations.from_runtime(), make_store=True
    )
    try:
        opened = _handled(
            server,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "get_subtree", "arguments": {}},
            },
        )
        assert json.loads(opened["content"][0]["text"])["ok"] is True
        store = Path(absent_root) / STORE_DIRECTORY_NAME / "store.sqlite3"
        assert store.is_file(), "조립은 발견한 그 디렉토리의 관례 이름으로 선다"
    finally:
        pending.stop()
