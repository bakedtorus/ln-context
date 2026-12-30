"""토큰 계수 — ``tiktoken`` 이 있으면 그것으로, 없으면 글자로 추정한다.

압축의 모든 산술(예산·하드컷·절단 이득)이 여기 한 자리를 지난다. 계수기가 두
자리로 갈리면 «벌었다고 센 토큰»과 «실제로 준 토큰»이 어긋나고, 그 어긋남은
예산이 영영 안 닫히는 형태로만 드러난다.

★**서드파티는 선택적이다**: ``tiktoken`` 은 설치돼 있으면 쓰고 없으면 글자 넷당
한 토큰으로 내려앉는다. 이 패키지는 의존성 0으로도 돌아야 하므로(호스트가 무엇을
깔았는지 우리가 정하지 않는다) 부재는 실패가 아니라 **알려진 경계**다 — 대신
어느 쪽으로 셌는지는 로그에 한 번 남는다(조용한 축척 변화는 예산 미스터리가
된다).

★**글자 환산 상수의 주인은 이 모듈 하나다**. 설정의 마지막 예산
폴백도 :data:`CHARS_PER_TOKEN` 을 여기서 읽는다 — 두 자리가 각자 사본을 두면 한쪽만
고친 날 «센 토큰»과 «벌 토큰»이 다른 눈금 위에 선다.

★**어느 계수기로 셌는지는 값으로 나간다**: :func:`token_estimator` 가 지금 쓰는
계수기(tokenizer 이름 또는 글자 폴백)와 폴백 사유, 인코더가 있는데도 글자로
내려앉은 문자열 수를 :class:`TokenEstimator` 한 벌로 돌려준다. 압축의 토큰 좌표
줄과 감사가 그것을 싣는다. 이 수는 언제나 **내부 추정**이지 provider 실측이
아니다 — 실측은 호스트가 따로 주는 외부 눈금이고, 두 눈금의 환산은 엔진이 한 번만
한다. 여기서 배율을 곱하지 않는다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

CHARS_PER_TOKEN = 4
ENCODING_NAME = "cl100k_base"

# 메시지 하나의 고정 오버헤드(역할 + 봉투)와 도구 호출 하나의 고정분. 정확한
# 값은 호스트가 정하지만, 여기서 중요한 것은 **일관성**이다 — 같은 상수로
# 세는 한 예산은 같은 눈금 위에 있다.
MESSAGE_OVERHEAD_TOKENS = 4
TOOL_CALL_OVERHEAD_TOKENS = 3

# 계수기 갈래 — :class:`TokenEstimator` 의 ``mode`` 가 싣는 값.
ESTIMATOR_TOKENIZER = "tokenizer"
ESTIMATOR_CHAR_FALLBACK = "char_fallback"

_encoder: Optional[Any] = None
_encoder_checked = False
# 인코더를 못 세운 사유 — 세웠으면 빈 문자열.
_fallback_reason = ""
# 인코더가 섰는데도 encode 가 실패해 글자로 센 문자열 수와 마지막 사유.
_encode_failures = 0
_encode_failure_reason = ""


@dataclass(frozen=True)
class TokenEstimator:
    """지금 이 프로세스의 내부 토큰 계수기가 무엇인가 — 진단의 값 객체.

    ``mode`` 는 :data:`ESTIMATOR_TOKENIZER` 또는 :data:`ESTIMATOR_CHAR_FALLBACK`,
    ``label`` 은 계수기 이름(``tiktoken:cl100k_base`` · ``char/4``),
    ``fallback_reason`` 은 인코더를 못 세운 사유(섰으면 빈 문자열)다.
    ``encode_failures`` 는 인코더가 섰는데도 글자로 센 문자열 수이고
    ``encode_failure_reason`` 은 그 마지막 사유다 — 그 수가 0이 아니면 한 계수
    안에 두 눈금이 섞였다는 뜻이다.
    """

    mode: str
    label: str
    fallback_reason: str = ""
    encode_failures: int = 0
    encode_failure_reason: str = ""

    def describe(self) -> str:
        """로그 한 칸에 싣는 문면 — 폴백이면 사유까지 같이 말한다."""
        if self.mode == ESTIMATOR_CHAR_FALLBACK:
            return f"{self.label} fallback: {self.fallback_reason}"
        if self.encode_failures:
            return (
                f"{self.label} with {self.encode_failures} texts at"
                f" char/{CHARS_PER_TOKEN} after encode failure:"
                f" {self.encode_failure_reason}"
            )
        return self.label


def token_estimator() -> TokenEstimator:
    """지금 쓰는 내부 계수기 — 아직 안 세웠으면 여기서 세운다."""
    encoder = _encoder_or_none()
    if encoder is None:
        return TokenEstimator(
            mode=ESTIMATOR_CHAR_FALLBACK,
            label=f"char/{CHARS_PER_TOKEN}",
            fallback_reason=_fallback_reason or "tokenizer not available",
        )
    return TokenEstimator(
        mode=ESTIMATOR_TOKENIZER,
        label=f"tiktoken:{ENCODING_NAME}",
        encode_failures=_encode_failures,
        encode_failure_reason=_encode_failure_reason,
    )


def _encoder_or_none() -> Optional[Any]:
    """``tiktoken`` 인코더 한 번만 세운다 — 없으면 ``None``(한 번만 고지)."""
    global _encoder, _encoder_checked, _fallback_reason
    if _encoder_checked:
        return _encoder
    _encoder_checked = True
    try:
        import tiktoken
    except Exception as absent:  # noqa: BLE001 — 부재도 형태 불문 한 갈래다.
        _fallback_reason = f"tiktoken absent ({type(absent).__name__})"
        logger.info(
            "tiktoken absent — counting by character estimate char/%d: %s",
            CHARS_PER_TOKEN, absent,
        )
        return None
    try:
        _encoder = tiktoken.get_encoding(ENCODING_NAME)
    except Exception as unavailable:  # noqa: BLE001 — 위와 같은 자리.
        _fallback_reason = (
            f"tiktoken encoding {ENCODING_NAME} could not be built"
            f" ({type(unavailable).__name__}: {unavailable})"
        )
        logger.info(
            "tiktoken encoding %s could not be built — counting by character"
            " estimate char/%d: %s",
            ENCODING_NAME, CHARS_PER_TOKEN, unavailable,
        )
        _encoder = None
    return _encoder


def count_tokens(text: str) -> int:
    """문자열 하나의 토큰 수."""
    if not text:
        return 0
    encoder = _encoder_or_none()
    if encoder is not None:
        try:
            encoded: List[int] = encoder.encode(text)
            return len(encoded)
        except Exception as unusable:  # noqa: BLE001 — 아래 추정으로 내려간다.
            _note_encode_failure(unusable)
    return len(text) // CHARS_PER_TOKEN + 1


def _note_encode_failure(unusable: Exception) -> None:
    """인코더가 섰는데 encode 가 실패했다 — 세고, 첫 번은 크게 적는다.

    한 계수 안에서 두 눈금이 섞이는 자리라 조용히 넘기면 예산 어긋남의 원인이
    물밑에 잠긴다. 매번 경고하면 로그가 잠기므로 첫 실패만 warning 이고 나머지는
    :func:`token_estimator` 의 수로 드러난다.
    """
    global _encode_failures, _encode_failure_reason
    _encode_failures += 1
    _encode_failure_reason = f"{type(unusable).__name__}: {unusable}"
    if _encode_failures == 1:
        logger.warning(
            "tiktoken encoding failed — this text is counted by character"
            " estimate char/%d: %s",
            CHARS_PER_TOKEN, unusable,
        )
    else:
        logger.debug(
            "tiktoken encoding failed again (%d texts so far): %s",
            _encode_failures, unusable,
        )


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
