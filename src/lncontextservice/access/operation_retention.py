"""operation_retention — 접수 키의 **재전송 시한** 규칙 한 자리(원칙).

중복 방지 키(본체 요청 영수증의 request_id)는 보낸 쪽이 그
키로 아직 다시 보낼 수 있는 동안만 산다. 코드에는 binding 을 끝내는 길이 없으므로
키의 수명은 재전송 시한 하나이고, 그 값은 소유 프로필 키
``operation_retention_seconds`` 다(기본 7일). 시한의 기준점은 **최초 전송 시각**이다:
보내는 쪽이 키를 만들 때 한 번 정하고, 같은 키의 재전송에도 같은 값을 싣는다 — 그래서
재전송이 시한을 늘리지 못한다.

이 모듈은 클라이언트와 소유 프로세스(영수증 대조·회수)가
**함께 읽는** 순수 규칙이다. 시각의 꼴·판정·문턱을 양쪽이 각자 적으면 하나가 낡고,
그 낡음은 «거둔 키가 재실행됐다»로만 드러난다.

★**미래 시각도 거절한다**(:data:`FIRST_SENT_FUTURE_SKEW_SECONDS`): 최초 전송 시각을
보내는 쪽의 시계가 정하므로, 서버 시계보다 크게 앞선 값을 받아 주면 그 키의 행이
시한을 넘겨 살고(회수가 그 시각을 기준으로 한다) 보내는 쪽이 값을 미래로 밀어 시한을
얼마든지 늘릴 수 있다. 문턱은 VM ↔ 호스트처럼 기계가 다른 두 시계의 어긋남(동기화된
시계는 초 단위, 일시 정지에서 깬 VM 은 분 단위)을 받아 주되 시한(일 단위)을 의미 있게
늘리지 못하는 크기로 5분을 둔다.
"""

from __future__ import annotations

import math
import time
from typing import Any, Callable

# 소유 프로필 키 ``operation_retention_seconds`` 의 기본값 — 7일.
DEFAULT_OPERATION_RETENTION_SECONDS = 7 * 24 * 60 * 60.0
# 시한 지난 키·영수증을 거두는 주기 — 하루 수천 행씩 자라는 장부(설계 실측)를
# 시한 경계 근처에서 붙들되 회수 질의를 바쁘게 돌리지 않는 간격. 소유 서버의 대기 루프와
# 직접 저장소의 요청 준비가 같은 값을 쓴다.
RETIREMENT_INTERVAL_SECONDS = 600.0
# 최초 전송 시각이 서버 시계보다 앞서도 받아 주는 폭 — 모듈 도크의 근거.
FIRST_SENT_FUTURE_SKEW_SECONDS = 300.0

# 판정 셋 — 시한 안 · 시한 지남 · 너무 먼 미래.
FIRST_SENT_WITHIN = "within"
FIRST_SENT_EXPIRED = "expired"
FIRST_SENT_FUTURE = "future"


class FirstSentInvalid(ValueError):
    """최초 전송 시각이 없거나 꼴이 틀리다 — 판정할 수 없으니 받지 않는다."""


def first_sent_now(clock: Callable[[], float] = time.time) -> float:
    """지금을 최초 전송 시각으로 — 마이크로초로 맞춰 헤더 문면과 값이 같게 한다."""
    return round(float(clock()), 6)


def first_sent_text(first_sent_at: float) -> str:
    """헤더 ``Ln-Context-Operation-First-Sent`` 의 문면 — Unix epoch 초(소수 여섯 자리)."""
    return f"{parse_first_sent(first_sent_at):.6f}"


def parse_first_sent(raw: Any) -> float:
    """헤더 문면이나 JSON 수를 최초 전송 시각으로 — 꼴이 틀리면 :class:`FirstSentInvalid`.

    받는 꼴은 양의 유한 실수다(Unix epoch 초). bool 은 수가 아니다.
    """
    if isinstance(raw, bool) or raw is None:
        raise FirstSentInvalid(f"the first-send time is missing or not a number: {raw!r}")
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            raise FirstSentInvalid("the first-send time is empty")
        try:
            value = float(text)
        except ValueError as malformed:
            raise FirstSentInvalid(
                f"the first-send time {raw!r} is not a number of epoch seconds"
            ) from malformed
    elif isinstance(raw, (int, float)):
        value = float(raw)
    else:
        raise FirstSentInvalid(
            f"the first-send time has to be a number, got {type(raw).__name__}"
        )
    if not math.isfinite(value) or value <= 0.0:
        raise FirstSentInvalid(f"the first-send time {raw!r} is not a positive epoch time")
    return value


def first_sent_verdict(first_sent_at: float, now: float, retention_seconds: float) -> str:
    """시한 판정 — :data:`FIRST_SENT_WITHIN` · :data:`FIRST_SENT_EXPIRED` · :data:`FIRST_SENT_FUTURE`."""
    if first_sent_at > now + FIRST_SENT_FUTURE_SKEW_SECONDS:
        return FIRST_SENT_FUTURE
    if now - first_sent_at > retention_seconds:
        return FIRST_SENT_EXPIRED
    return FIRST_SENT_WITHIN


def retention_cutoff(now: float, retention_seconds: float) -> float:
    """이 시각보다 앞선 최초 전송 시각의 키는 시한을 넘겼다 — 회수의 문턱."""
    return now - retention_seconds


__all__ = [
    "DEFAULT_OPERATION_RETENTION_SECONDS",
    "FIRST_SENT_EXPIRED",
    "FIRST_SENT_FUTURE",
    "FIRST_SENT_FUTURE_SKEW_SECONDS",
    "FIRST_SENT_WITHIN",
    "FirstSentInvalid",
    "RETIREMENT_INTERVAL_SECONDS",
    "first_sent_now",
    "first_sent_text",
    "first_sent_verdict",
    "parse_first_sent",
    "retention_cutoff",
]
