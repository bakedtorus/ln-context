"""ReliabilityLevels — node 하나의 신뢰 수준과 그 확정판 번호를 계산한다.

도메인 정의가 stage마다 선언한 수준(:meth:`~lncontext.body.process_definition.
ProcessDefinition.reliability_level_of`)을 응답이 node를 실을 때 읽는 한 자리다.
수준이 ``unconfirmed`` 인 node에는 그것을 인용한 현행·안 물러난 작업 축 첫 stage
(기본 사슬의 concept — 다층 concept 포함) node 번호들, 곧 **확정판의 번호**를 함께
계산한다. 그 번호들은 저장하지 않고 인용 간선에서 부를 때마다 다시 센다 — 표식을
저장하면 재판단을 막는다.

수준은 stage의 선언에서만 온다: 갈래 모양·도달성·이름에서 추정하지 않는다. 작업 축
첫 stage도 이름이 아니라 전이 표의 계산(:class:`~lncontext.body.stage_work.StageWork`)
이 답한다.

모듈 경계: 이 모듈은 저장소 읽기(:class:`~lncontext.body.body_context.BodyContext`)와
전이 표만 받는다. 응답 조립(:mod:`~lncontextservice.surface.response_wire`)과 본문 조립
(:class:`~lncontext.body.companion.Companion`)이 이것을 명시 인자로 받아 부르고,
이 모듈은 그 둘을 모른다.
"""

from __future__ import annotations

import logging
from typing import List, Optional, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.reliability_mark import ReliabilityMark
from lncontext.interface_text import RELIABILITY_UNCONFIRMED

logger = logging.getLogger(__name__)


class ReliabilityLevels:
    """stage의 선언된 수준 조회 + 미확인 node의 확정판 계산 — 읽기만 한다."""

    def __init__(self, ctx: BodyContext) -> None:
        self._process = ctx.process_definition()
        self._items = ctx.items()
        self._edges = ctx.edges()
        self._projection = ctx.projection()

    # ------------------------------------------------------------ stage

    def level_of_stage(self, stage_tag: Optional[str]) -> Optional[str]:
        """그 stage에 선언된 수준 — stage가 없거나 어휘 밖이면 ``None``.

        어휘 밖 stage는 저장소가 표와 어긋난 자리라 loud 로그를 남기고 수준을
        싣지 않는다(응답 조립을 깨지 않는다 — 그 어긋남은 다른 표면이 거절로 말한다).
        """
        if stage_tag is None:
            return None
        if not self._process.is_known(stage_tag):
            logger.error(
                "reliability level — stage %r is outside the vocabulary; no "
                "level is carried",
                stage_tag,
            )
            return None
        return self._process.reliability_level_of(stage_tag)

    def is_unconfirmed_stage(self, stage_tag: Optional[str]) -> bool:
        return self.level_of_stage(stage_tag) == RELIABILITY_UNCONFIRMED

    def stage_of(self, item_no: int) -> Optional[str]:
        """번호의 stage — 태그를 실은 마지막 판의 칸(삭제된 node도 답한다)."""
        return self._projection.stage_tag_of(item_no)

    # ------------------------------------------------------------ node

    def mark(
        self, item_no: int, stage_tag: Optional[str]
    ) -> Optional[ReliabilityMark]:
        """이 node가 실을 신뢰 값 — 수준이 없으면 ``None``(칸을 싣지 않는다)."""
        level = self.level_of_stage(stage_tag)
        if level is None:
            return None
        if level != RELIABILITY_UNCONFIRMED:
            return ReliabilityMark(level)
        return ReliabilityMark(level, self.adopted_by_nos(item_no))

    def mark_of(self, item_no: int) -> Optional[ReliabilityMark]:
        """stage를 모르는 자리의 꼴 — 번호에서 stage를 읽어 :meth:`mark` 로 간다."""
        return self.mark(item_no, self.stage_of(item_no))

    def adopted_by_nos(self, item_no: int) -> Tuple[int, ...]:
        """이 node를 인용한 현행·안 물러난 결정 stage node 번호들(오름차순).

        인용 간선에서 매번 계산한다. 결정 stage가 표에 없으면 빈 값이다.
        """
        decisions = frozenset(self._process.concept_tags())
        if not decisions:
            return ()
        found: List[int] = []
        for edge in self._edges.citations_to(item_no):
            citer = edge.from_no
            if citer in found:
                continue
            if self._items.current(citer) is None:
                continue
            if self._projection.is_withdrawn(citer):
                continue
            if self._projection.stage_tag_of(citer) not in decisions:
                continue
            found.append(citer)
        return tuple(sorted(found))


__all__ = ["ReliabilityLevels"]
