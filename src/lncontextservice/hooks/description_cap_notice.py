"""description_cap_notice — 이 세션의 MCP 문면 상한이 모자라면 크게 말하는 한 문단.

Claude Code 는 MCP 서버의 ``instructions`` 와 도구 설명을 ``CLAUDE_CODE_MAX_MCP_
DESCRIPTION_LENGTH`` 에서 자른다(없으면 2048자). 값이 모자란 세션은 잘린 설명서와
잘린 도구 설명 위에서 일하는데, 도구는 그대로 답하므로 그 결손은 아무 증상도 내지
않는다. 전역 설치기가 그 값을 Claude Code 전역 설정에 적지만, 설치기를 안 돌린
기계·사람이 다른 값을 적어 둔 기계·설정을 안 읽은 기동은 여전히 있다. 그래서 세션이
**실제로 받은** 값을 세션이 열릴 때 재고, 모자라면 세션 문맥에 그 사실과 고치는
길을 싣는다(조용한 폴백보다 시끄러운 실패).

★**순수 함수다**: 환경은 부르는 쪽(훅 엔트리 :func:`~lncontextservice.hooks.session_start.
handle`)이 경계에서 읽어 인자로 넘기고, 전역 설치기 명령 한 줄도 그쪽이 설치기의
조립 함수(:meth:`~lninstallbase.locations.InstallerLocations.global_command`)
에서 받아 넘긴다. 이 모듈은 프로세스 환경도 설치기도 안 문다 — 요구값과 해석
규칙은 :mod:`~lncontextservice.mcp_description_cap` 한 자리에서 읽는다.

★**Claude Code 엔트리만 부른다**: 이 상한은 Claude Code 의 것이라 Codex 엔트리와
호스트 공용 공급 본문에는 싣지 않는다.

문면은 세션 주입 산문이라 카탈로그(:mod:`~lncontext.interface_text` 의
``hook.description_cap.*``)가 진다.
"""

from __future__ import annotations

import json
from typing import Mapping

from lncontext.interface_text import text
from lncontextservice.mcp_description_cap import (
    CAP_REQUIRED,
    CAP_STATE_ABSENT,
    CAP_STATE_TOO_SMALL,
    CAP_STATE_UNPARSABLE,
    CAP_VARIABLE,
    CLAUDE_CODE_DEFAULT_CAP,
    EffectiveDescriptionCap,
    effective_description_cap,
)


def description_cap_notice(
    environ: Mapping[str, str], global_installer_command: str
) -> str:
    """환경 하나 → 경고 문단 하나. 상한이 충분하면 빈 문자열이다."""
    cap = effective_description_cap(environ)
    if cap.is_sufficient():
        return ""
    return text(
        "hook.description_cap.notice",
        cap_statement=_cap_statement(cap),
        required=CAP_REQUIRED,
        installer_command=global_installer_command,
        variable=CAP_VARIABLE,
    )


def _cap_statement(cap: EffectiveDescriptionCap) -> str:
    """실효 상한의 한 문장 — 상태마다 무엇이 걸려 있는가."""
    if cap.state == CAP_STATE_ABSENT:
        return text(
            "hook.description_cap.absent",
            variable=CAP_VARIABLE,
            default=CLAUDE_CODE_DEFAULT_CAP,
        )
    if cap.state == CAP_STATE_UNPARSABLE:
        return text(
            "hook.description_cap.unparsable",
            variable=CAP_VARIABLE,
            raw=json.dumps(cap.raw_value, ensure_ascii=False),
        )
    if cap.state == CAP_STATE_TOO_SMALL:
        return text(
            "hook.description_cap.too_small",
            variable=CAP_VARIABLE,
            characters=cap.effective_characters,
        )
    raise ValueError(
        f"no statement for the description cap state {cap.state!r}"
    )
