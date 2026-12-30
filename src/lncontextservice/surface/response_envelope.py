"""response_envelope — 호스트가 넘긴 도구 응답 그릇에서 표면 JSON 객체를 꺼내는 한 자리.

훅은 ln-context 도구의 응답을 호스트가 싣는 그릇째 받는다. 그 응답을 읽는 쪽은
둘이다 — 기록 판정(:func:`~lncontextservice.hooks.reminder_tools.record_outcome`)과 문맥
결속(:func:`~lncontextservice.surface.context_stamp.client_context_of`). 둘이 그릇을 따로
벗기면 한쪽만 새 꼴을 알게 된다. 그래서 벗기기는 이 함수 하나이고, 두 쪽은 이
함수가 답한 객체 위에서 제 판정만 한다.

아는 그릇은 셋이다.

1) JSON 문자열 — Codex·Hermes 가 응답을 글로 넘기는 꼴.
2) ``{"content": [블록]}`` 봉투 — MCP tool 결과 그대로.
3) 내용 블록 열 ``[{"type": "text", "text": "{...}"}]`` — Claude Code 가 MCP
   PostToolUse 의 ``tool_response`` 로 싣는 꼴.

봉투와 열은 text 블록이 정확히 하나일 때만 그 글을 다음 꼴로 넘긴다. 블록이 둘
이상이거나 text 블록이 아니면 debug 를 남기고 «없음»이다. 세 꼴 어느 것도 아닌 값
(숫자·널 등)은 warning 을 남기고 «없음»이다 — 처음 보는 꼴을 조용히 접지 않는다.
``content`` 칸이 없는 사전은 이미 표면 객체다.

★**판정은 하지 않는다**: ``ok``·``isError``·``client_context`` 는 읽는 쪽의 몫이다.
이 모듈은 프로젝트의 다른 모듈을 import 하지 않는 잎이다.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, Mapping, Optional

logger = logging.getLogger(__name__)

# 그릇이 그릇을 싸는 깊이의 상한 — 문자열 안의 봉투 안의 글 같은 겹을 이만큼 벗긴다.
_MAX_LAYERS = 4


def surface_object_of(value: Any) -> Optional[Dict[str, Any]]:
    """호스트 응답 값 하나 → 안의 표면 JSON 객체, 아는 그릇이 아니면 ``None``."""
    for _ in range(_MAX_LAYERS):
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                logger.debug("tool response text is not JSON (%d chars) — no surface object", len(value))
                return None
        elif isinstance(value, Mapping) and "content" in value:
            blocks = value["content"]
            text = _single_text_block(blocks)
            if text is None:
                logger.debug(
                    "tool response envelope does not hold one text block (%s) — no surface object",
                    _block_count(blocks),
                )
                return None
            value = text
        elif isinstance(value, list):
            text = _single_text_block(value)
            if text is None:
                logger.debug(
                    "tool response is a content block list that is not one text block "
                    "(%d blocks) — no surface object", len(value),
                )
                return None
            value = text
        elif isinstance(value, Mapping):
            return dict(value)
        else:
            logger.warning(
                "tool response has an unknown shape (%s) — no surface object",
                type(value).__name__,
            )
            return None
    if isinstance(value, Mapping) and "content" not in value:
        return dict(value)  # 마지막 겹을 벗기자 객체가 나왔다
    logger.debug("tool response is still wrapped after %d layers — no surface object", _MAX_LAYERS)
    return None


def _single_text_block(blocks: Any) -> Optional[str]:
    """블록 열에서 유일한 text 블록의 글 — 그 꼴이 아니면 ``None``."""
    if not isinstance(blocks, list) or len(blocks) != 1:
        return None
    block = blocks[0]
    if not isinstance(block, Mapping) or block.get("type") != "text":
        return None
    text = block.get("text")
    return text if isinstance(text, str) else None


def _block_count(blocks: Any) -> str:
    return f"{len(blocks)} blocks" if isinstance(blocks, list) else f"content is {type(blocks).__name__}"


__all__ = ["surface_object_of"]
