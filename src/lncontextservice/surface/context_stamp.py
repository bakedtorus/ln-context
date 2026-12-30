"""context_stamp — 도구 응답에 **연결 문맥 식별자**를 싣고 꺼내는 한 쌍.

호스트는 MCP 스폰에 세션을 안 넘기지만 도구 응답은 PostToolUse 훅에 넘긴다. 그래서
응답의 표면 JSON 에 ``client_context`` 한 키를 얹고, 훅이 그 키를 읽어 «호스트 세션
↔ 연결 문맥»을 결속한다. 싣는 쪽은 MCP 서버이고 꺼내는 쪽은
훅이다 — 계약이 한 자리에 있어야 둘이 같은 키를 쓴다.

공개 도구의 인자는 늘리지 않는다: 이 키는 응답의 것이고 요청의 것이 아니다.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, Mapping

from lncontextservice.access.request_wire import CLIENT_CONTEXT_KEY
from lncontextservice.surface.response_envelope import surface_object_of


def with_client_context(answer: Mapping[str, Any], context_id: str) -> Dict[str, Any]:
    """JSON-RPC 응답 봉투의 표면 문면에 문맥 식별자를 싣는다 — 표면 JSON 이 아니면 그대로."""
    carried = dict(answer)
    result = carried.get("result")
    if not isinstance(result, Mapping) or not context_id:
        return carried
    carried["result"] = rewritten_text(
        result, lambda parsed: {**parsed, CLIENT_CONTEXT_KEY: context_id}
    )
    return carried


def rewritten_text(
    result: Mapping[str, Any], change: Callable[[Dict[str, Any]], Dict[str, Any]]
) -> Dict[str, Any]:
    """``content[0].text`` 의 JSON 객체를 고쳐 다시 싣는다 — JSON 이 아니면 그대로."""
    carried = dict(result)
    content = list(carried.get("content", ()))
    if content and isinstance(content[0], Mapping) and isinstance(content[0].get("text"), str):
        try:
            parsed = json.loads(content[0]["text"])
        except ValueError:
            return carried
        if isinstance(parsed, dict):
            content[0] = {
                "type": "text",
                "text": json.dumps(change(parsed), ensure_ascii=False, separators=(",", ":")),
            }
            carried["content"] = content
    return carried


def client_context_of(tool_response: Any) -> str:
    """훅이 받은 도구 응답(호스트 그릇째)에서 문맥 식별자를 꺼낸다 — 없으면 빈 문자열.

    그릇은 :func:`~lncontextservice.surface.response_envelope.surface_object_of` 가 벗긴다
    — 기록 판정과 같은 세 꼴이다. 이 함수는 꺼낸 표면 객체에서 식별자
    키 하나만 본다.
    """
    surface = surface_object_of(tool_response)
    if surface is None:
        return ""
    found = surface.get(CLIENT_CONTEXT_KEY)
    return found if isinstance(found, str) else ""


__all__ = ["client_context_of", "rewritten_text", "with_client_context"]
