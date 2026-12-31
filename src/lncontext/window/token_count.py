"""토큰 계수 — 글자 수로 토큰을 추정한다. 네트워크도 서드파티도 쓰지 않는다.

압축의 모든 산술(예산·하드컷·절단 이득)이 여기 한 자리를 지난다. 계수기가 두
자리로 갈리면 «벌었다고 센 토큰»과 «실제로 준 토큰»이 어긋나고, 그 어긋남은
예산이 영영 안 닫히는 형태로만 드러난다.

★**외부 tokenizer를 부르지 않는다**: 어휘 파일을 쓰는 tokenizer는 캐시가 없으면
그 파일을 인터넷에서 내려받을 수 있다. 이 모듈은 어떤 패키지가 설치돼 있든 글자
:data:`CHARS_PER_TOKEN` 개당 한 토큰으로만 세므로, 같은 글은 어느 기계에서나 같은
수가 된다.

★**글자 환산 상수의 주인은 이 모듈 하나다**. 설정의 마지막 예산
폴백도 :data:`CHARS_PER_TOKEN` 을 여기서 읽는다 — 두 자리가 각자 사본을 두면 한쪽만
고친 날 «센 토큰»과 «벌 토큰»이 다른 눈금 위에 선다.

★**어느 계수기로 셌는지는 값으로 나간다**: :func:`token_estimator` 가 지금 쓰는
계수기를 :class:`TokenEstimator` 한 벌로 돌려주고, 압축의 토큰 좌표 줄과 감사가
그것을 싣는다. 이 수는 언제나 **내부 추정**이지 provider 실측이
아니다 — 실측은 호스트가 따로 주는 외부 눈금이고, 두 눈금의 환산은 엔진이 한 번만
한다. 여기서 배율을 곱하지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List

CHARS_PER_TOKEN = 4

# 메시지 하나의 고정 오버헤드(역할 + 봉투)와 도구 호출 하나의 고정분. 정확한
# 값은 호스트가 정하지만, 여기서 중요한 것은 **일관성**이다 — 같은 상수로
# 세는 한 예산은 같은 눈금 위에 있다.
MESSAGE_OVERHEAD_TOKENS = 4
TOOL_CALL_OVERHEAD_TOKENS = 3

# 계수기 갈래 — :class:`TokenEstimator` 의 ``mode`` 가 싣는 값.
ESTIMATOR_TOKENIZER = "tokenizer"
ESTIMATOR_CHAR_FALLBACK = "char_fallback"


@dataclass(frozen=True)
class TokenEstimator:
    """내부 토큰 계수기가 무엇인가 — 진단의 값 객체.

    ``mode`` 는 :data:`ESTIMATOR_TOKENIZER` 또는 :data:`ESTIMATOR_CHAR_FALLBACK`,
    ``label`` 은 계수기 이름(``char/4``), ``fallback_reason`` 은 다른 계수기 대신
    이것을 쓴 사유(없으면 빈 문자열)다. :func:`token_estimator` 는 글자 추정만
    돌려주고 사유를 달지 않는다.
    """

    mode: str
    label: str
    fallback_reason: str = ""

    def describe(self) -> str:
        """로그 한 칸에 싣는 문면 — 폴백 사유가 있으면 같이 말한다."""
        if self.fallback_reason:
            return f"{self.label} fallback: {self.fallback_reason}"
        return self.label


def token_estimator() -> TokenEstimator:
    """지금 쓰는 내부 계수기 — 언제나 글자 추정이다."""
    return TokenEstimator(mode=ESTIMATOR_CHAR_FALLBACK, label=f"char/{CHARS_PER_TOKEN}")


def count_tokens(text: str) -> int:
    """문자열 하나의 토큰 수."""
    if not text:
        return 0
    return len(text) // CHARS_PER_TOKEN + 1


def count_message_tokens(msg: Dict[str, Any]) -> int:
    """메시지 하나의 토큰 추정 — 본문 + 도구 호출(이름·인자)까지 센다.

    ``tool_calls`` 는 ``content`` 의 **형제 칸**이라 본문 계수가 절대 못 본다.
    그것을 안 세면 툴콜 그룹을 접어 번 토큰이 0으로 보여, 예산이 이미 채워졌는데
    필터가 계속 도는(혹은 그 반대의) 상태가 된다.
    """
    total = MESSAGE_OVERHEAD_TOKENS
    content = msg.get("content") or ""
    if isinstance(content, list):
        content = "".join(str(part) for part in content)
    total += count_tokens(str(content))
    tool_calls = msg.get("tool_calls") or []
    if isinstance(tool_calls, list):
        for call in tool_calls:
            total += _call_tokens(call)
    return total


def _call_tokens(call: Any) -> int:
    total = TOOL_CALL_OVERHEAD_TOKENS
    if not isinstance(call, dict):
        return total
    function = call.get("function", {})
    if isinstance(function, dict):
        total += count_tokens(str(function.get("name", "") or ""))
        total += count_tokens(str(function.get("arguments", "") or ""))
    return total


def count_messages_tokens(messages: List[Dict[str, Any]]) -> int:
    """메시지 열 전체의 토큰 추정."""
    return sum(count_message_tokens(msg) for msg in messages)
