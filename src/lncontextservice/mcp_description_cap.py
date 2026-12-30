"""mcp_description_cap — Claude Code 가 MCP 문면을 자르는 길이의 요구값 한 자리.

Claude Code 는 MCP 서버의 ``instructions`` 와 도구 설명 하나하나를 환경 변수
``CLAUDE_CODE_MAX_MCP_DESCRIPTION_LENGTH`` 의 값(없으면 2048자)에서 자른다. 우리
서버가 보내는 설명서와 도구 설명은 그 기본값보다 길어서, 값이 없거나 작은 세션은
잘린 설명서 위에서 일한다 — 도구는 그대로 답하므로 그 결손은 아무 증상도 내지
않는다.

★**요구값은 여기 하나다**: 전역 설치기(:mod:`~lncontextservice.installer.
claude_settings_env`)는 이 값을 Claude Code 전역 설정의 ``env`` 에 적고,
SessionStart 훅(:mod:`~lncontextservice.hooks.description_cap_notice`)은 세션이 실제로 받은
값을 이 값과 대조해 모자라면 크게 말한다. 두 자리가 각자 숫자를 쥐면 그중 하나가
먼저 낡고, 낡은 쪽은 «적었는데 경고가 뜬다»거나 «모자란데 조용하다»로만 드러난다.

★**정수 해석의 규칙도 여기 하나다**: 설치기가 «이미 충분한 값인가»를 판정하는 것과
훅이 «이 세션의 값이 충분한가»를 판정하는 것은 같은 물음이라, 둘 다
:func:`effective_description_cap` 를 지난다.

★**잎 모듈이다** — 표준 라이브러리 밖의 어떤 본체 모듈도 import 하지 않는다. 설치기와
훅이 이 모듈만 공유하므로 어느 한쪽을 통째로 빼도 다른 쪽은 그대로 선다.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Mapping, Optional

# Claude Code 가 읽는 변수의 이름 — 설치기가 적는 키이자 훅이 읽는 키다.
CAP_VARIABLE = "CLAUDE_CODE_MAX_MCP_DESCRIPTION_LENGTH"

# ln-context 가 요구하는 글자 수 — 설명서 예산과 가장 긴 도구 설명이 이 안에 들어야
# 한다(그 포함 관계는 게이트 시험이 지킨다).
CAP_REQUIRED = 32000

# 변수가 없을 때 Claude Code 가 쓰는 값.
CLAUDE_CODE_DEFAULT_CAP = 2048

# 실효 상한의 상태 넷 — 보고와 경고 문면이 이 토큰으로 갈래를 고른다.
CAP_STATE_ABSENT = "absent"
CAP_STATE_UNPARSABLE = "unparsable"
CAP_STATE_TOO_SMALL = "too_small"
CAP_STATE_SUFFICIENT = "sufficient"

# 십진 정수 하나 — 앞뒤 공백만 허용한다. ``int`` 를 그대로 쓰지 않는 이유는 그
# 함수가 밑줄 구분(``32_000``)과 ASCII 밖의 숫자까지 받아, 다른 해석기가 거절할
# 값을 우리만 «충분하다»고 읽는 자리가 생기기 때문이다.
_DECIMAL_INTEGER = re.compile(r"[+-]?[0-9]+")


@dataclass(frozen=True)
class EffectiveDescriptionCap:
    """한 환경이 Claude Code 에 주는 MCP 문면 상한 — 상태 · 원문 · 실효 글자 수.

    ``raw_value`` 는 변수가 없으면 ``None`` 이다. ``effective_characters`` 는 변수가
    없으면 Claude Code 기본값이고, 정수로 읽히지 않으면 ``None`` 이다 — 그때 Claude
    Code 가 무엇을 쓰는지는 이 자리에서 알 수 없으므로 수를 지어내지 않는다.
    """

    state: str
    raw_value: Optional[str]
    effective_characters: Optional[int]

    def is_sufficient(self) -> bool:
        """ln-context 의 설명서와 도구 설명이 잘리지 않고 도착하는가."""
        return self.state == CAP_STATE_SUFFICIENT


def effective_description_cap(
    environ: Mapping[str, str],
) -> EffectiveDescriptionCap:
    """환경 하나 → 실효 상한 하나. **순수 함수**다(프로세스 환경을 안 읽는다).

    부르는 쪽이 경계에서 읽은 환경(훅)이나 설정 파일의 ``env`` 표에서 꺼낸 값
    (설치기)을 사상으로 넘긴다.
    """
    raw = environ.get(CAP_VARIABLE)
    if raw is None:
        return EffectiveDescriptionCap(
            state=CAP_STATE_ABSENT,
            raw_value=None,
            effective_characters=CLAUDE_CODE_DEFAULT_CAP,
        )
    stripped = raw.strip()
    if not _DECIMAL_INTEGER.fullmatch(stripped):
        return EffectiveDescriptionCap(
            state=CAP_STATE_UNPARSABLE,
            raw_value=raw,
            effective_characters=None,
        )
    characters = int(stripped)
    return EffectiveDescriptionCap(
        state=(
            CAP_STATE_SUFFICIENT
            if characters >= CAP_REQUIRED
            else CAP_STATE_TOO_SMALL
        ),
        raw_value=raw,
        effective_characters=characters,
    )
