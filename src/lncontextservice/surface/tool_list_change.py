"""도구 목록의 변경 — 정의가 바뀌면 설명을 다시 짓고, 호스트에게 목록을 다시 받으라고 말한다.

도구의 설명은 저장소의 정의에서 지어지므로 정의가 바뀌면 낡는다. 문 한 벌의 재료(:class:`CatalogSource`)를 쥔 서버는
``tools/list`` 에서 정의가 바뀌었으면 설명을 다시 짓고, 바뀐 정의를 알리는 고지가 실린 답을 내보낼 때 ``notifications/tools/list_changed`` 를
함께 보낸다. 소유 서비스에는 호스트에게 먼저 말할 길이 없으므로 그 답을 나르는 stdio 다리가 같은 판정으로 보낸다.

표면도 저장소도 모르는 잎이다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable, Dict, Mapping, Optional, Sequence, Tuple

from lncontext.interface_text import NOTICE_STAGE_DEFINITION_CHANGED

TOOL_LIST_CHANGED = "notifications/tools/list_changed"


@dataclass(frozen=True)
class CatalogSource:
    """한 서버의 문 한 벌을 지금의 정의로 짓는 재료 — 부를 자리는 그대로이고 설명만 다시 선다.

    *state* 는 설명이 무엇에서 지어지는가다(정의의 판, 설명에서 빠지는 stage). 그대로면 다시 짓지 않는다 — 다시 지으면
    설명이 안내한 역할 정책도 다시 읽히기 때문이다.
    """

    build: Callable[[], Tuple[Any, ...]]
    state: Callable[[], Any]


def list_changed_line() -> str:
    """알림 한 줄 — 요청의 답이 아니라 서버가 먼저 하는 말이다."""
    return json.dumps({"jsonrpc": "2.0", "method": TOOL_LIST_CHANGED}, ensure_ascii=False) + "\n"


def says_definition_changed(answer: Optional[Mapping[str, Any]]) -> bool:
    """JSON-RPC 답 하나가 정의의 변경을 알리는 고지를 실었는가."""
    for one in _notices_of(answer):
        if isinstance(one, Mapping) and one.get("kind_tag") == NOTICE_STAGE_DEFINITION_CHANGED:
            return True
    return False


def _notices_of(answer: Optional[Mapping[str, Any]]) -> Sequence[Any]:
    result = None if answer is None else answer.get("result")
    content = result.get("content") if isinstance(result, Mapping) else None
    if not isinstance(content, list) or not content or not isinstance(content[0], Mapping):
        return ()
    try:
        surface: Any = json.loads(str(content[0].get("text", "")))
    except ValueError:
        return ()
    notices: Dict[str, Any] = surface if isinstance(surface, dict) else {}
    found = notices.get("notices")
    return found if isinstance(found, list) else ()


__all__ = ["CatalogSource", "TOOL_LIST_CHANGED", "list_changed_line", "says_definition_changed"]
