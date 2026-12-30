"""TreeStateGate — 표를 읽는 두 표면이 공유하는 **한 자리**.

읽기는 먼저 워터마크를 대조한다. 사건 열 셋의 현재 최댓값이 워터마크와 같으면
표를 믿고, 다르면 오류 로그로 «표가 사건에 뒤졌다»를 좌표 셋과 함께 띄우고 전량
재구축을 **쓰기 문으로** 돌린 뒤 읽는다. 워터마크 행 자체가 없으면 옛 저장소의
상향이고 정보 로그로 알리며 같은 재구축이 돈다.

**읽는 쪽이 쓰기 문을 못 여는 자리**(읽기 전용 연결·형제가 쥔 잠금)라면 재구축
없이 그 한 판만 후위 훑기로 답하고 오류 로그를 띄운다 — 조용히 낡은 표를 읽는
것도, 답을 못 내는 것도 아닌 셋째 길이다(:class:`~lncontext.body.
survey_state_reading.SurveyStateReading`).

★**이 대조와 재구축이 한 자리인 것이 요점이다**(설계 마지막): 계층구조와
TODO 지도가 각자 대조하면 두 벌 중 하나가 낡고, 그 낡음은 «지도만 옛 상태를 본다»는
가장 조용한 형태로 나타난다.

★**트랜잭션을 남의 것 위에 열지 않는다**: 이미 열린 트랜잭션 안이면(설치·op의
안쪽) 그 트랜잭션에 얹어 재구축하고 커밋은 소유자에게 맡긴다. 표는 파생물이라
그 트랜잭션이 되돌아가도 잃을 것이 없다 — 다음 대조가 같은 자리를 다시 연다.
"""

from __future__ import annotations

import logging
import sqlite3

from lncontext.body.body_context import BodyContext
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.survey_state_reading import SurveyStateReading
from lncontext.body.tree_state_reading import TreeStateReading

logger = logging.getLogger(__name__)


class TreeStateRowMissing(Exception):
    """현행 노드에 표의 행이 없다 — 그 자리에서 재구축하라는 신호.

    거절이 아니라 **표면 안쪽의 신호**다: 조회 표면이 이것을 잡아
    :meth:`TreeStateGate.rebuilt` 로 한 번 다시 세우고 그대로 답을 낸다. 행위자
    에게는 이 예외가 보이지 않고, 관측은 loud 로그가 진다.
    """


class TreeStateGate:
    """워터마크 대조 → (믿음 | 재구축 | 대체 훑기) — 두 표면의 공유 seam."""

    def __init__(self, ctx: BodyContext) -> None:
        self._ctx = ctx
        self._table = ctx.tree_state()
        self._projection = ctx.projection()

    def reading(self, surface: str) -> TreeStateReading:
        """이 판이 읽을 상태 원장 — 표를 믿을 수 있으면 표 그대로.

        *surface* 는 로그의 자리다 — 어느 표면이 낡음을 처음 보았는지가 사고의
        재구성에서 첫 좌표가 된다.
        """
        try:
            mark = self._table.watermark()
        except sqlite3.OperationalError as absent:
            # 표 자체가 아직 없다 — 설치를 안 하는 «따라붙는 연결»(훅·배경 색인)
            # 이 상향 전의 저장소에 붙은 자리다. DDL은 쓰기라 여기서 세우지
            # 않고(설치의 자리는 첫 연결 하나), 이 한 판만 훑기로 답한다.
            logger.error(
                "%s — the derived state table is not in the schema "
                "yet (a connection that attached to a store from "
                "before the upgrade): this one call answers by "
                "post-order walk · sqlite: %s",
                surface,
                absent,
            )
            return SurveyStateReading(
                self._projection.tree_survey(ROOT_ITEM_NO)
            )
        end = self._table.event_end()
        if mark == end:
            logger.debug(
                "%s — trusting the derived state table (%s)",
                surface,
                end.coordinates(),
            )
            return self._table
        if mark is None:
            logger.info(
                "%s — the derived state table has no watermark row "
                "(an old store being upgraded): rebuilding it in "
                "full",
                surface,
            )
        else:
            logger.error(
                "%s — the table lags the events: table %s != event "
                "series %s. Rebuilding in full and reading that",
                surface,
                mark.coordinates(),
                end.coordinates(),
            )
        return self._repaired(surface)

    def rebuilt(self, surface: str) -> TreeStateReading:
        """행 결손을 만난 자리의 문 — 묻지 않고 다시 세운다.

        계층구조가 «표에 행이 없는 현행 노드»를 만나면 그것은 구조 위배이고,
        오류 로그는 이미 발견한 쪽이 남겼다. 여기서는 세우는 일만 한다.
        """
        logger.error(
            "%s — met a current node with no row in the table: "
            "rebuilding in full right here",
            surface,
        )
        return self._repaired(surface)

    # ------------------------------------------------------------------ 내부

    def _repaired(self, surface: str) -> TreeStateReading:
        """쓰기 문으로 전량 재구축 — 못 열면 그 한 판만 훑기로 답한다."""
        opened_here = not self._ctx.in_transaction()
        try:
            if opened_here:
                self._ctx.begin_immediate()
            self._table.rebuild()
            if opened_here:
                self._ctx.commit()
        except sqlite3.Error as blocked:
            if opened_here:
                self._ctx.rollback()
            logger.error(
                "%s — the derived state table cannot be rebuilt "
                "(no write door opens): this one call answers by "
                "post-order walk · sqlite: %s",
                surface,
                blocked,
            )
            return SurveyStateReading(
                self._projection.tree_survey(ROOT_ITEM_NO)
            )
        return self._table
