"""TreeConfrontation — 결론 stage의 초안 대면은 트리 안으로 닫힌다.

concept·설계·구현을 쓸 때의 대면은 기존의 비슷한 것을 다시 쓸 수 있는지 보게
하는 것이라 유사도로 한다(:class:`~lncontext.body.confrontation.CorpusConfrontation`).
결론(integration·reflection)은 그 트리 안에서 닫힌 평가이고, 그 사전조사는 트리를
읽는 조회가 따로 진다. 그래서 결론의 대면은 부모의 현행 자식 — 같은 자리에 이미
선 결론 — 만 보인다. 같은 integration에 리뷰를 두 번 쓰는 실수가 그 목록에서
잡힌다.

이 모듈은 임베더·색인·축어 창구를 부르지 않고, 유사도 대면 모듈을 import하지
않는다(모듈 경계). 결과는 ``cards_only`` 로 실려 본문 없이 조망 카드로만 입혀진다.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import List, Optional, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.confrontation_result import ConfrontationResult
from lncontext.body.notice import Notice
from lncontext.body.reviewer_upstream import reviewer_upstream
from lncontext.body.search_scope import Scope
from lncontext.body.stage_work import StageWork
from lncontext.body.upstream_reading import UpstreamReading
from lncontext.interface_text import NOTICE_PARENT_CHAIN, ORIGIN_ANCESTOR, ORIGIN_CITED, ORIGIN_SIBLING

logger = logging.getLogger(__name__)


class TreeConfrontation:
    """부모의 검색 가능 현행 자식만 대면에 싣는 Confrontation."""

    def __init__(self, ctx: BodyContext) -> None:
        self._edges = ctx.edges()
        self._projection = ctx.projection()
        self._reading = UpstreamReading(ctx)
        # 리뷰어 stage(종단)의 초안은 리뷰 대상의 한 걸음 상류도 싣는다.
        self._process = ctx.process_definition()

    def search(
        self,
        gist: str,
        body: str,
        stage_tag: str,
        parent_ref: Optional[int],
    ) -> ConfrontationResult:
        """질의 재료(요지·본문)는 보지 않는다 — 대면할 것은 자리가 정한다."""
        hits: List[ConfrontationHit] = []
        if parent_ref is not None:
            for child in sorted(self._edges.children_current(parent_ref)):
                hit = self._hit(child)
                if hit is not None:
                    hits.append(hit)
        scope = Scope(under_no=parent_ref)
        result = ConfrontationResult(
            hits=tuple(hits),
            above_threshold=0,
            scope=scope,
            boundary={
                "population": len(hits),
                "above_threshold_count": 0,
                "is_everything_flag": True,
                "scope": scope.as_dict(),
            },
            notices=self._chain_notice(parent_ref),
            cards_only=True,
        )
        if parent_ref is not None and stage_tag in StageWork(self._process).terminal_stages():
            result = self._with_upstream(result, parent_ref)
        logger.debug(
            "tree confrontation — stage %r · parent %r · %d current children shown",
            stage_tag,
            parent_ref,
            len(hits),
        )
        return result

    def _hit(self, item_no: int) -> Optional[ConfrontationHit]:
        """물러났거나 현행 판이 없는 자식은 대면에 서지 않는다(검색 모집단과 같은 규칙)."""
        if self._projection.is_withdrawn(item_no):
            return None
        current = self._projection.current_of(item_no)
        if current is None:
            return None
        return ConfrontationHit(
            item_no=item_no,
            gist=current.gist,
            excerpt="",
            stage_tag=self._projection.stage_tag_of(item_no),
            current_parent=self._projection.current_parent_of(item_no),
            similarity_ground=ORIGIN_SIBLING,
        )

    def _with_upstream(self, result: ConfrontationResult, reviewed_no: int) -> ConfrontationResult:
        """리뷰 대상의 한 걸음 상류를 칸 둘로 싣는다 — 관계 답의 대상(hits) 밖이다."""
        upstream = reviewer_upstream(reviewed_no, self._reading.material(), StageWork(self._process).first_work_stage())
        if upstream is None:
            return result
        axis = tuple(hit for hit in (self._node_hit(no, ORIGIN_ANCESTOR) for no in upstream.axis) if hit)
        cited = tuple(hit for hit in (self._node_hit(no, ORIGIN_CITED) for no in upstream.cited) if hit)
        shown = {hit.item_no for hit in axis + cited}
        return replace(result, upstream_axis=axis, upstream_cited=cited,
                       upstream_concepts=frozenset(upstream.concepts & shown))

    def _node_hit(self, item_no: int, ground: str) -> Optional[ConfrontationHit]:
        """상류 칸의 히트 — 물러난 node도 선다(후계는 선정이 따로 세운다); 현행 판이 없으면 서지 않는다."""
        current = self._projection.current_of(item_no)
        if current is None:
            return None
        return ConfrontationHit(
            item_no=item_no,
            gist=current.gist,
            excerpt="",
            stage_tag=self._projection.stage_tag_of(item_no),
            current_parent=self._projection.current_parent_of(item_no),
            similarity_ground=ground,
        )

    def _chain_notice(self, parent_ref: Optional[int]) -> Tuple[Notice, ...]:
        """부모의 사슬 위치 — 유사도 대면과 같은 꼴(뿌리에서 부모까지의 번호 열)."""
        if parent_ref is None:
            return ()
        chain = self._edges.ancestors_current(parent_ref)
        walk = [*reversed(chain), parent_ref]
        return (Notice(kind=NOTICE_PARENT_CHAIN, values={"parent_chain": walk}),)
