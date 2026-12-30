"""post_tool_budget — 통합 PostToolUse 한 호출의 시간 예산.

★**값의 정본이 여기 하나다**: 두 호스트의 설치기 표가 적는 호스트 timeout 과
실행부가 단계마다 남은 시간을 재는 상한이 같은 상수를 읽는다. 갈라 적으면 호스트가
먼저 죽이거나 실행부가 헛되이 기다린다.

★**상한이지 보통이 아니다**: 파일 관측만 있는 호출(대부분)은 DB 를 열지 않아
수십 ms 에 끝난다. 이 예산은 요청과 잠금이 **최악에** 얼마까지 기다릴 수
있는가를 정하고, 단계는 «제 상한»과 «전체 잔여» 중 작은 쪽을 받는다.
"""

from __future__ import annotations

import time
from typing import Callable

# 호스트에 적는 훅 timeout(초) — 내부 전체 예산보다 크다(호스트가 먼저 죽이면
# 부분 결과가 «어디까지 갔나» 없이 사라진다).
HOST_TIMEOUT_SECONDS = 15
# 내부 전체 예산 — 세 단계의 합이 아니라 한 호출의 벽시계 상한이다.
TOTAL_BUDGET_SECONDS = 12.0
# 단계별 초기 상한 — 문맥 결속 · 파일 관측 전체 · 상기 상태.
BIND_BUDGET_SECONDS = 2.0
FILES_BUDGET_SECONDS = 5.0
REMINDER_BUDGET_SECONDS = 5.0


class StageClock:
    """단조 시각 하나로 «전체 잔여»와 «단계 잔여»를 답한다 — 시험은 시각을 주입한다."""

    def __init__(self, total_seconds: float = TOTAL_BUDGET_SECONDS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._started = clock()
        self._total = total_seconds

    def elapsed(self) -> float:
        return self._clock() - self._started

    def total_remaining(self) -> float:
        return max(0.0, self._total - self.elapsed())

    def stage(self, stage_budget: float) -> "StageWindow":
        """단계 하나의 창 — 그 단계의 상한과 전체 잔여 중 작은 쪽에서 센다."""
        return StageWindow(self._clock, min(stage_budget, self.total_remaining()))

    def elapsed_ms(self) -> int:
        return int(self.elapsed() * 1000)


class StageWindow:
    """단계 창 — 요청마다 ``remaining`` 을 물어 줄어든 시한을 넘긴다."""

    def __init__(self, clock: Callable[[], float], seconds: float) -> None:
        self._clock = clock
        self._deadline = clock() + max(0.0, seconds)
        self.granted = max(0.0, seconds)

    def remaining(self) -> float:
        return max(0.0, self._deadline - self._clock())

    def expired(self) -> bool:
        return self.remaining() <= 0.0
