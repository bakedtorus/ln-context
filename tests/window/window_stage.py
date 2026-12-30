"""창 압축 시험의 무대 — 호스트 메시지를 짓는 손과 «블록 하나» 자리.

★**메시지는 손으로 짓되 자리는 시스템의 부품으로 세운다.** 압축의 입력은 정의상
호스트가 만든 dict라 여기서 짓는 것이 맞지만, 그 위에 서는 자리(순서·창 유래
표·창·블록 축)는 분할기가 쓰는 것과 **같은 부품**으로 세운다 — 손으로 조립한
자리는 시스템이 실제로 만들 수 있는 자리가 아니다. 분할기 자신의 몫(보호구역
탐지·블록 나누기)은 :mod:`test_filter_structure_splitter` 가 따로 잰다.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Sequence, Tuple

from lncontext.window.access_segment_table import AccessSegmentTable
from lncontext.window.block_axes import BlockAxes
from lncontext.window.compression_context import CompressionContext
from lncontext.window.compression_window import CompressionWindow
from lncontext.window.earned_budget import EarnedBudget
from lncontext.window.file_recency_table import FileRecencyTable
from lncontext.window.hermes_message_formatter import HermesMessageFormatter
from lncontext.window.item_coordinate_port import (
    InMemoryItemCoordinatePort,
    ItemCoordinatePort,
    UnavailableItemCoordinatePort,
)
from lncontext.window.message_formatter import Msg
from lncontext.window.message_ordinal import mark_protected, stamp_ordinals
from lncontext.window.window_config import WindowConfig

UNBOUNDED = 10 ** 9


# ---------------------------------------------------------------- 메시지 짓기


def user(text: str) -> Msg:
    return {"role": "user", "content": text}


def assistant(
    text: str = "",
    *,
    calls: Sequence[Dict[str, Any]] = (),
    reasoning: Optional[str] = None,
) -> Msg:
    msg: Msg = {"role": "assistant", "content": text}
    if calls:
        msg["tool_calls"] = list(calls)
    if reasoning is not None:
        msg["reasoning"] = reasoning
    return msg


def tool_result(call_id: str, content: str) -> Msg:
    return {"role": "tool", "tool_call_id": call_id, "content": content}


def call(
    name: str, arguments: Optional[Dict[str, Any]] = None, call_id: str = "c1"
) -> Dict[str, Any]:
    return {
        "id": call_id,
        "function": {
            "name": name,
            "arguments": json.dumps(arguments or {}),
        },
    }


def deferred_call(inner: Dict[str, Any]) -> Dict[str, Any]:
    """호스트의 «지연 도구 껍질» 꼴로 같은 호출을 다시 싼다.

    바깥 ``function.name`` 이 문자 그대로 ``tool_call`` 이고, 바깥 인자(JSON
    문자열)가 ``{"name": 실제 이름, "arguments": 실제 인자}`` 를 나른다.
    """
    function = inner["function"]
    return {
        "id": inner.get("id", "c1"),
        "function": {
            "name": "tool_call",
            "arguments": json.dumps(
                {
                    "name": function["name"],
                    "arguments": json.loads(function["arguments"]),
                }
            ),
        },
    }


def deferred(calls: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """호출 목록 전부를 지연 도구 껍질로 싼다."""
    return [deferred_call(one) for one in calls]


def read_call(path: str, call_id: str = "c1") -> Dict[str, Any]:
    return call("read_file", {"path": path}, call_id)


def write_call(path: str, call_id: str = "c1") -> Dict[str, Any]:
    return call("write_file", {"path": path}, call_id)


def patch_call(path: str, call_id: str = "c1") -> Dict[str, Any]:
    return call("patch", {"path": path}, call_id)


def todo_call(call_id: str = "c1") -> Dict[str, Any]:
    return call("todo", {}, call_id)


def todo_result(call_id: str, statuses: Sequence[str]) -> Msg:
    return tool_result(
        call_id,
        json.dumps(
            {"todos": [{"id": i, "status": s} for i, s in enumerate(statuses)]}
        ),
    )


def register_call(
    name: str = "mcp__ln-context__register_edited_item", call_id: str = "r1"
) -> Dict[str, Any]:
    return call(name, {"gist": "결정"}, call_id)


def register_result(call_id: str = "r1", item_no: int = 421) -> Msg:
    return tool_result(call_id, json.dumps({"item_no": item_no}))


def pinpoint_call(
    numbers: Sequence[int], call_id: str = "p1"
) -> Dict[str, Any]:
    return call(
        "mcp__ln-context__pinpoint", {"numbers": list(numbers)}, call_id
    )


def pinpoint_result(
    call_id: str = "p1", items: Sequence[Tuple[int, Optional[int]]] = ()
) -> Msg:
    """pinpoint 응답 — 항목마다 번호와 (있으면) 판 수를 같은 dict에 싣는다."""
    payload = []
    for number, revision in items:
        row: Dict[str, Any] = {"item_no": number, "gist": f"항목 {number}"}
        if revision is not None:
            row["revision_count"] = revision
        payload.append(row)
    return tool_result(call_id, json.dumps({"items": payload}))


def recall_call(query: str = "화제", call_id: str = "q1") -> Dict[str, Any]:
    return call("mcp__ln-context__recall", {"query": query}, call_id)


def recall_result(
    call_id: str = "q1", numbers: Sequence[int] = ()
) -> Msg:
    return tool_result(
        call_id,
        json.dumps({"hits": [{"item_no": number} for number in numbers]}),
    )


def modify_call(item_no: int, call_id: str = "m1") -> Dict[str, Any]:
    return call(
        "mcp__ln-context__modify_item", {"item_no": item_no}, call_id
    )


# ------------------------------------------------------------------ 가짜 포트


def fake_port(
    parents: Optional[Dict[int, Optional[int]]] = None,
    superseded: Optional[Dict[int, int]] = None,
    revisions: Optional[Dict[int, int]] = None,
    deleted: Sequence[int] = (),
) -> InMemoryItemCoordinatePort:
    """부모 표만으로 서는 가짜 저장소 — 사슬은 뿌리까지 계산된다."""
    return InMemoryItemCoordinatePort(
        parents or {}, superseded, revisions, deleted
    )


def unavailable_port(reason: str = "저장소 없음") -> ItemCoordinatePort:
    return UnavailableItemCoordinatePort(reason)


# ---------------------------------------------------------------- 자리 세우기


def formatter() -> HermesMessageFormatter:
    return HermesMessageFormatter()


def block_stage(
    messages: List[Msg],
    *,
    budget: int = UNBOUNDED,
    config: Optional[WindowConfig] = None,
    context_length: int = 0,
    port: Optional[ItemCoordinatePort] = None,
) -> Tuple[CompressionContext, BlockAxes, List[Msg]]:
    """전체가 한 블록인 창을 세운다 — 분할기와 **같은 부품·같은 순서**로.

    돌려주는 것은 (컨텍스트, 블록 축, 블록 리스트). 블록 리스트는 편집이
    제자리에서 일어나는 그 리스트라, 시험은 그것을 그대로 읽어 결과를 본다.
    """
    shaped = formatter()
    seated_port: ItemCoordinatePort = (
        port if port is not None else UnavailableItemCoordinatePort("시험 기본")
    )
    stamp_ordinals(messages)
    recency = FileRecencyTable.of(messages, shaped)
    segments = AccessSegmentTable.of(messages, shaped, seated_port)
    block: List[Msg] = list(messages)
    window = CompressionWindow([], [block], [[]], [], shaped)
    ctx = CompressionContext(
        messages,
        config if config is not None else WindowConfig(),
        shaped,
        EarnedBudget(budget),
        context_length,
        seated_port,
    )
    ctx.install(window, recency, segments)
    return ctx, ctx.seat_block(block), block


def valve_stage(
    head: List[Msg],
    middle: List[Msg],
    tail: List[Msg],
    *,
    budget: int,
    config: Optional[WindowConfig] = None,
    context_length: int = 0,
    port: Optional[ItemCoordinatePort] = None,
) -> Tuple[CompressionContext, CompressionWindow]:
    """보호구역이 실제로 있는 창 — 밸브는 이것을 통째로 빌려 본다."""
    messages = [*head, *middle, *tail]
    stamp_ordinals(messages)
    shaped = formatter()
    seated_port: ItemCoordinatePort = (
        port if port is not None else UnavailableItemCoordinatePort("시험 기본")
    )
    window = CompressionWindow(head, [middle], [[]], tail, shaped)
    mark_protected(window.protected_messages())
    ctx = CompressionContext(
        messages,
        config if config is not None else WindowConfig(),
        shaped,
        EarnedBudget(budget),
        context_length,
        seated_port,
    )
    ctx.install(
        window,
        FileRecencyTable.of(messages, shaped),
        AccessSegmentTable.of(messages, shaped, seated_port),
    )
    return ctx, window


def roles(messages: Sequence[Msg]) -> List[str]:
    return [str(msg.get("role")) for msg in messages]


def contents(messages: Sequence[Msg]) -> List[str]:
    return [str(msg.get("content")) for msg in messages]
