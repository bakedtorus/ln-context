"""SurveyStateReading — 표를 못 고치는 자리의 **대체 상태 원장**.

«읽는 쪽이 쓰기 문을 못 여는 자리라면 재구축 없이 그 한 판만 후위 훑기로 답하고
오류 로그를 띄운다». 그 «그 한 판»의 실물이 이 객체다 — 한 번의
:meth:`~lncontext.body.projection.Projection.tree_survey` 를 표와 같은 문
(:class:`~lncontext.body.tree_state_reading.TreeStateReading`)으로 감싸, 조회
표면이 «표가 있을 때»와 «없을 때»의 코드를 두 벌 갖지 않게 한다.

★**이것은 캐시가 아니라 한 판의 봉투다** — 두 번 쓰면 그만큼 낡는다. 만드는
자리도 하나뿐이다(:class:`~lncontext.body.tree_state_gate.TreeStateGate`).

★훑기는 상한 없이 프로젝트 루트에서 도므로 :data:`~lncontext.body.tree_status.
UNKNOWN` 이 나오지 않는다. 그래도 나오면 그것은 계산의 결함이라 행 값객체가
loud raise 한다(:class:`~lncontext.body.tree_state_row.TreeStateRow`) — 조용히
받아 «미상»을 표면에 흘리지 않는다.
"""

from __future__ import annotations

import logging
from typing import Dict, Optional, Sequence, Tuple

from lncontext.body.tree_state_row import TreeStateRow
from lncontext.body.tree_survey import TreeSurvey

logger = logging.getLogger(__name__)


class SurveyStateReading:
    """후위 훑기 한 판을 상태 원장의 문으로 — 표의 대역이지 표가 아니다."""

    def __init__(self, survey: TreeSurvey) -> None:
        self._rows: Dict[int, TreeStateRow] = {
            state.item_no: TreeStateRow(
                item_no=state.item_no,
                state=state.state,
                close_no=state.close_no,
                is_open_leaf=state.is_open_leaf,
                child_knot_count=state.child_knot_count,
                successor_no=state.successor_no,
                close_basis=state.close_basis,
            )
            for state in survey.each()
        }
        logger.debug(
            "substitute state ledger — root %d, %d walked nodes "
            "used in place of the table",
            survey.origin(),
            len(self._rows),
        )

    def row_of(self, item_no: int) -> Optional[TreeStateRow]:
        """그 번호의 상태 행 — 훑은 범위 밖이면 ``None``."""
        return self._rows.get(item_no)

    def rows_of(self, numbers: Sequence[int]) -> Dict[int, TreeStateRow]:
        """여러 번호의 행 — 이 원장은 이미 메모리라 사전 조회 그대로다."""
        return {
            number: self._rows[number]
            for number in numbers
            if number in self._rows
        }

    def open_leaf_rows(self) -> Tuple[TreeStateRow, ...]:
        """열린 잎 전량 — 번호순(표의 차례와 같은 규칙)."""
        return tuple(
            self._rows[number]
            for number in sorted(self._rows)
            if self._rows[number].is_open_leaf
        )

    def each(self) -> Tuple[TreeStateRow, ...]:
        """훑은 행 전량 — 번호순."""
        return tuple(self._rows[number] for number in sorted(self._rows))

    def is_fallback(self) -> bool:
        """언제나 참 — 이 원장이 쓰이는 것 자체가 degrade의 관측이다."""
        return True
