"""사고 파일은 글 인자의 값을 싣지 않는다 — canary 대조.

fault.log는 DB가 병인 사고를 적기 위해 sqlite 밖에 둔 자리다. 그 줄은 동작을 정한 상태 값과 좌표를 싣고 gist, body,
query 같은 글 인자의 값을 싣지 않는다. 예외의 종류와 메시지는 싣는다. 여기서는 canary를 글 인자 셋에 싣고
상태 값만 든 메시지의 예외로 사고를 일으켜, 응답은 그대로 서되 파일의 바이트 어디에도 canary가 없고 node 번호와 인자의
이름·길이와 예외 메시지는 남는 것을 공개 표면(McpServer의 tools/call)으로 잰다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Mapping

from lncontext.interface_text import REASON_INTERNAL_FAULT, REFUSAL_NOT_RECOVERABLE, SCOPE_READ
from lncontextservice.surface.fault_log import FaultLog
from lncontextservice.surface.mcp_server import McpServer
from lncontextservice.surface.request_shape import Field, shape_of
from lncontextservice.surface.tool_catalog import ToolSpec

CANARY = "CANARY-9054-글인자의-평문은-사고-파일에-없다"
STATE_MESSAGE = "the write could not settle — parent_no=9054"


def _server(fault_log: FaultLog) -> McpServer:
    def explode(payload: Mapping[str, Any]) -> Dict[str, Any]:
        raise RuntimeError(f"{STATE_MESSAGE} · body length {len(payload['body_text'])}")

    shape = shape_of(
        "평문을 쥔 문",
        Field("summary_text", "string", "요지"),
        Field("body_text", "string", "본문"),
        Field("query_text", "string", "질의"),
        Field("parent_no", "integer", "부모"),
        Field("cited_nos", "integers", "인용"),
        Field("stage_tags", "strings", "층"),
    )
    return McpServer([ToolSpec("leak", "터진다", shape, explode, access_tag=SCOPE_READ)], fault_log=fault_log)


def _call(server: McpServer, arguments: Dict[str, Any]) -> Dict[str, Any]:
    answered = server.handle(
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "leak", "arguments": arguments}}
    )
    assert answered is not None
    return json.loads(answered["result"]["content"][0]["text"])


def test_no_text_argument_value_reaches_the_fault_file_and_the_exception_message_does(tmp_path: Path) -> None:
    faults = FaultLog(tmp_path / "fault.log")
    server = _server(faults)
    arguments = {
        "summary_text": f"요지 {CANARY}",
        "body_text": f"본문 {CANARY} 끝",
        "query_text": CANARY,
        "parent_no": 9054,
        "cited_nos": [9050, 9047],
        "stage_names": [CANARY],
    }

    body = _call(server, arguments)

    # 응답은 사고를 그대로 말한다 — 예외 메시지는 응답의 detail이 나른다.
    assert body["ok"] is False
    assert STATE_MESSAGE in body["fault"]["faults"][0]["detail"]
    written = b"".join(path.read_bytes() for path in sorted(tmp_path.glob("fault.log.*")) if path.is_file())
    assert written, "사고 줄이 실제로 쓰였다(대조군 없는 0건이 아니다)"
    assert CANARY.encode("utf-8") not in written
    line = json.loads(faults.log().lines()[0])
    assert line["tool"] == "평문을 쥔 문"
    assert (line["code"], line["reason_tag"]) == (REFUSAL_NOT_RECOVERABLE, REASON_INTERNAL_FAULT)
    assert line["node_nos"] == {"parent_no": 9054, "cited_nos": [9050, 9047]}
    assert line["argument_lengths"] == {
        "summary_text": len(arguments["summary_text"]),
        "body_text": len(arguments["body_text"]),
        "query_text": len(CANARY),
        "stage_names": 1,
    }
    assert "traceback" not in line
    assert STATE_MESSAGE in line["message"] and STATE_MESSAGE in line["chain"][0]["message"]


def test_a_number_shaped_name_with_a_text_value_is_counted_not_copied(tmp_path: Path) -> None:
    """이름이 ``…_no`` 꼴이어도 값이 정수가 아니면 번호가 아니다 — 길이로만 남는다."""
    faults = FaultLog(tmp_path / "fault.log")

    def explode(_: Mapping[str, Any]) -> Dict[str, Any]:
        raise ValueError("터짐")

    shape = shape_of("이름만 번호인 문", Field("draft_no", "string", "번호인 척하는 글"))
    server = McpServer([ToolSpec("odd", "터진다", shape, explode, access_tag=SCOPE_READ)], fault_log=faults)
    answered = server.handle(
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "odd", "arguments": {"draft_no": CANARY}}}
    )
    assert answered is not None

    line = json.loads(faults.log().lines()[0])
    assert line["node_nos"] == {}
    assert line["argument_lengths"] == {"draft_no": len(CANARY)}
    assert CANARY not in faults.log().lines()[0]
