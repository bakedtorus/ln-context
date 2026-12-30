"""period_clause — 시각 창 두 끝을 SQL의 ``WHERE`` 조각으로.

시각 축의 문(:mod:`~lncontext.body.recency_view`)이 판 열과 이행 열 **둘**을 같은
창으로 자르는데, 두 열은 시각 칸의 이름이 다르다(``captured_at`` ⊥ ``at``). 그
차이만 인자로 받고 나머지 규칙은 여기 한 벌에 둔다 — 창의 규칙이 두 자리에 적히면
어느 한쪽이 배타가 되는 날 그 열의 경계 행만 조용히 빠진다.

★**반개구간이다**(``>=`` · ``<``): 아래 끝은 포함하고 위 끝은 **배타**다. 표면이
넘겨 주는 두 값이 이미 «그 눈금 칸의 시작»과 «그 다음 눈금»이라(:mod:`~lncontext.
surface.wire_time`), 위 끝을 ``<=`` 로 두면 다음 칸의 첫 순간이 함께 선다. 한쪽만
주면 그쪽만 닫히고, 둘 다 안 주면 조각이 **빈 문자열**이라 질의가 종전과 한 글자도
다르지 않다.

★**뜬 뒤에 거르지 않는다**: 창을 질의에 실어야 «창 안에 있으나 최근 N개 밖»인
행이 답에 든다. 파이썬에서 거르면 그런 행이 통째로 사라져, 있는 것을 «없다»고
답하게 된다.
"""

from __future__ import annotations

from typing import List, Optional, Tuple


def period_clause(
    column: str, after: Optional[float], before: Optional[float]
) -> Tuple[str, Tuple[float, ...]]:
    """*column* 을 ``[after, before)`` 로 자르는 조각과 그 파라미터.

    조각은 앞에 공백 하나를 달고 나온다 — 부르는 쪽이 질의 문자열에 그대로 이어
    붙일 수 있게 하기 위해서다. 창이 없으면 조각도 파라미터도 비어 있다.
    """
    conditions: List[str] = []
    bounds: List[float] = []
    if after is not None:
        conditions.append(f"{column} >= ?")
        bounds.append(after)
    if before is not None:
        conditions.append(f"{column} < ?")
        bounds.append(before)
    if not conditions:
        return "", ()
    return " WHERE " + " AND ".join(conditions), tuple(bounds)
