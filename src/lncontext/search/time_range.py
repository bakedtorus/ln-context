"""TimeRange — recall 후보를 포착시점으로 거르는 시간 창.

시점을 recall의 **탐색 차원**으로 연다: recall이 (파티션, **시점범위**)로 그
시간창 안의 기억만 소환("어제 오후 이 주제로 뭐 했나"류). 벡터가 이미 포착시점을
실으므로 이 창은 그 시각을 거르는 **코어 술어**다 —
present-exclusion의 opaque 키 skip과 달리, 시간은 벡터 스토어가 이미 아는
축이라 값객체로 코어에 둔다.

경계는 **열림 허용**: ``start``만 주면 하한(그 이후 전부)·``end``만 주면 상한·
둘 다 None이면 **무한**(필터 없음=기존 동작 불변). 양끝은 **포함**(닫힌 구간) —
사람이 말하는 시간창("오후"·"어제")이 자연히 포함이라, 경계 op을 안 자른다.

상태는 private, 개념적 행동(:meth:`contains`)으로만 접근(Tell-Don't).
"""

from __future__ import annotations

from typing import Optional


class TimeRange:
    """포착시점 창 — 하한/상한(epoch·None=열림)으로 후보를 거른다."""

    def __init__(
        self,
        start: Optional[float] = None,
        end: Optional[float] = None,
    ) -> None:
        self._start = start
        self._end = end

    def contains(self, captured_at: float) -> bool:
        """*captured_at*이 이 창 안인가 — 열린 경계는 그쪽 무한, 양끝 포함.

        무한 창(둘 다 None)은 항상 True라 필터가 없는 것과 같다(기본·기존 동작
        불변). 하한만 있으면 그 이후 전부, 상한만 있으면 그 이전 전부.
        """
        if self._start is not None and captured_at < self._start:
            return False
        if self._end is not None and captured_at > self._end:
            return False
        return True
