"""새는 식별자의 게이트 — 시험 묶음이 받은 모든 응답, 도구 목록, 훅의 글에 식별자 꼴이 없다.

안쪽은 식별자만, 바깥은 이름만 다룬다. 이 잔손은 바깥으로 나가는 세 자리(표면의 문, MCP 서버의 답, 세션 공급의 글)를 지나는
값을 글로 옮겨 식별자 꼴(``stg_``·``role_`` 뒤 열 글자)을 찾는다. 발견은 모아 두었다가 시험의 끝에서 실패로 낸다 — 그 자리에서
던지면 문의 사고 경계가 삼킨다. 식별자를 본문이나 자료로 일부러 쓰는 시험은 ``@pytest.mark.ids_in_text`` 로 뺀다.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable, List

import pytest

_AN_ID = re.compile(r"\b(?:stg|role)_[0-9a-z]{10}\b")


def leaked(value: Any) -> List[str]:
    """값 하나에 든 식별자 꼴들."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return sorted(set(_AN_ID.findall(text)))


def watch(monkeypatch: pytest.MonkeyPatch) -> List[str]:
    """나가는 자리들을 감싸고, 새어 나간 것의 목록을 돌려준다 — 시험이 도는 동안 채워진다."""
    from lncontextservice.hooks.session_supply_notice import SessionSupplyNotice
    from lncontextservice.surface.mcp_server import McpServer
    from lncontextservice.surface.stage_name_doors import StageNameDoors

    found: List[str] = []

    def note(where: str, value: Any) -> None:
        ids = leaked(value)
        if ids:
            found.append(f"{where}: {ids}")

    inner: Callable[[Any, str], Any] = StageNameDoors.__getattr__

    def door(self: Any, attribute: str) -> Any:
        standing = inner(self, attribute)
        if not callable(standing):
            return standing

        def call(*arguments: Any, **options: Any) -> Any:
            answer = standing(*arguments, **options)
            if isinstance(answer, dict):
                note(attribute, answer)
            return answer

        return call

    answered = McpServer.handle

    def handle(self: Any, *arguments: Any, **options: Any) -> Any:
        answer = answered(self, *arguments, **options)
        if isinstance(answer, dict):
            note("mcp", answer)
        return answer

    written = SessionSupplyNotice.text

    def text(self: Any) -> str:
        one = written(self)
        note("supply", one)
        return one

    monkeypatch.setattr(StageNameDoors, "__getattr__", door)
    monkeypatch.setattr(McpServer, "handle", handle)
    monkeypatch.setattr(SessionSupplyNotice, "text", text)
    return found


__all__ = ["leaked", "watch"]
