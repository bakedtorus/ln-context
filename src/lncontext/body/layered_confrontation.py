"""계층 대면 — 초안 stage의 계획대로 위·옆·유사도(·열린 reflection) 칸을 모은다.

계획(:mod:`~lncontext.body.confrontation_plan`)이 칸과 그 차례를, 이웃(:class:`~lncontext.body.
tree_neighbourhood.TreeNeighbourhood`)이 위·옆 칸을, 좁힌 유사도 검색이 유사도 칸을 낸다. 이
모듈은 조합만 한다: 한 번호는 한 칸에만 서고(위·옆에 든 번호는 유사도에서 빠진다), 제시 번호
집합은 칸들의 합집합이다.

열린 reflection 칸은 concept 계획에만 있다. 종단 stage로 좁힌 검색의 히트 가운데 파생 상태 표가
open이라 한 것만 남긴다 — verdict·후속·legacy로 닫힌 reflection은 표에서 resolved라 빠진다.

모듈 경계: 계획 함수·이웃·좁힌 검색·표의 행 조회를 명시 인자로 받고, 유사도 대면 모듈을
import하지 않는다. 이 모듈을 빼면 :class:`~lncontext.body.staged_confrontation.
StagedConfrontation` 은 지금의 유사도 대면으로 돌아간다.
"""

from __future__ import annotations

import logging
from typing import Callable, List, Optional, Protocol, Sequence, Set, Tuple

from lncontext.body.closing_mark import RowReader
from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.confrontation_plan import (
    SECTION_ANCESTOR,
    SECTION_OPEN_REFLECTION,
    SECTION_SIBLING,
    SECTION_SIMILAR,
    ConfrontationPlan,
)
from lncontext.body.confrontation_result import ConfrontationResult
from lncontext.body.role_table import UNDECLARED, RoleSet
from lncontext.body.tree_neighbourhood import TreeNeighbourhood
from lncontext.body.tree_status import OPEN

logger = logging.getLogger(__name__)

PlanFor = Callable[[str], Optional[ConfrontationPlan]]


class ScopedSearch(Protocol):
    """stage 집합으로 좁힌 유사도 검색 하나."""

    def search_in(
        self,
        gist: str,
        body: str,
        stage_tag: str,
        parent_ref: Optional[int],
        stage_tags: Sequence[str],
        role_ids: Sequence[str] = (),
    ) -> ConfrontationResult: ...


class LayeredConfrontation:
    """계획이 있는 초안 stage의 대면 — 칸을 계획의 차례로 싣는다."""

    def __init__(
        self,
        plan_for: PlanFor,
        neighbourhood: TreeNeighbourhood,
        similarity: ScopedSearch,
        read_row: RowReader,
    ) -> None:
        self._plan_for = plan_for
        self._neighbourhood = neighbourhood
        self._similarity = similarity
        self._read_row = read_row

    def covers(self, stage_tag: str) -> bool:
        """이 stage의 초안에 계획이 있는가."""
        return self._plan_for(stage_tag) is not None

    def search(
        self,
        gist: str,
        body: str,
        stage_tag: str,
        parent_ref: Optional[int],
        roles: RoleSet = UNDECLARED,
    ) -> ConfrontationResult:
        plan = self._plan_for(stage_tag)
        if plan is None:
            raise ValueError(
                f"no confrontation plan for stage {stage_tag!r} — the staged seam "
                "should have routed this draft elsewhere"
            )
        # 유사도 칸만 쥔 역할의 대면 stage 로 좁힌다 — 위와 옆은 그 트리의 자리다.
        plan = plan.within(roles)
        around = self._neighbourhood.around(parent_ref, stage_tag)
        taken: Set[int] = {hit.item_no for hit in (*around.ancestors, *around.siblings)}
        reading = self._similarity.search_in(
            gist, body, stage_tag, parent_ref, plan.similar_stage_tags or (stage_tag,), roles.role_ids
        )
        similar = tuple(hit for hit in reading.hits if hit.item_no not in taken)
        taken.update(hit.item_no for hit in similar)
        open_reflections = self._open_reflections(
            gist, body, stage_tag, parent_ref, plan, taken, roles
        )
        by_name = {
            SECTION_ANCESTOR: around.ancestors,
            SECTION_SIBLING: around.siblings,
            SECTION_SIMILAR: similar,
            SECTION_OPEN_REFLECTION: open_reflections,
        }
        sections = tuple((name, by_name[name]) for name in plan.order)
        logger.debug(
            "layered confrontation — stage %r · parent %r · %s",
            stage_tag,
            parent_ref,
            ", ".join(f"{name} {len(hits)}" for name, hits in sections),
        )
        return ConfrontationResult(
            hits=similar,
            above_threshold=reading.above_threshold,
            scope=reading.scope,
            boundary=reading.boundary,
            notices=reading.notices,
            sections=sections,
            bodied_nos=around.bodied_nos,
        )

    def _open_reflections(
        self,
        gist: str,
        body: str,
        stage_tag: str,
        parent_ref: Optional[int],
        plan: ConfrontationPlan,
        taken: Set[int],
        roles: RoleSet,
    ) -> Tuple[ConfrontationHit, ...]:
        """종단 stage로 좁힌 검색에서 표가 open이라 한 reflection만."""
        if not plan.open_reflection_stage_tags:
            return ()
        reading = self._similarity.search_in(
            gist, body, stage_tag, parent_ref, plan.open_reflection_stage_tags, roles.role_ids
        )
        kept: List[ConfrontationHit] = []
        for hit in reading.hits:
            if hit.item_no in taken:
                continue
            row = self._read_row(hit.item_no)
            if row is None:
                logger.error(
                    "open reflection section — the derived state table has no row for "
                    "node %d; it is left out",
                    hit.item_no,
                )
                continue
            if row.state == OPEN:
                kept.append(hit)
        logger.debug(
            "open reflection section — search %d, open %d",
            len(reading.hits),
            len(kept),
        )
        return tuple(kept)


__all__ = ["LayeredConfrontation", "PlanFor", "ScopedSearch"]
