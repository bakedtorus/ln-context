"""계층 대면의 위·옆 칸 — 초안이 tree에서 어디에 서는가.

아래로 갈수록 그냥 비슷한 대상보다 «내 위에 무엇이 있고 내 옆에 무엇이 있는가»가 중요하다.
위 칸은 부모부터 세대 바로 아래까지의 조상이고 가까운 것부터 싣는다. 옆 칸은 부모의 검색 가능
현행 자식 가운데 초안과 같은 stage인 것을 번호 차례로 싣는다. 위 칸 가운데 본문을 입힐 것은
바로 위 부모와 가장 가까운 concept 조상 둘뿐이다 — 설계·구현이 해석을 미끄러뜨리지 않게
결정의 문면을 곁에 둔다.

모듈 경계: 파생 간선과 투영만 읽고 임베더·색인·유사도 대면을 부르지 않는다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import FrozenSet, List, Optional, Set, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.interface_text import ORIGIN_ANCESTOR, ORIGIN_SIBLING

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Neighbourhood:
    """위 칸·옆 칸과, 위 칸 가운데 본문을 입힐 번호들."""

    ancestors: Tuple[ConfrontationHit, ...]
    siblings: Tuple[ConfrontationHit, ...]
    bodied_nos: FrozenSet[int]


class TreeNeighbourhood:
    """부모 번호와 초안 stage로 위·옆 칸을 짓는다."""

    def __init__(self, ctx: BodyContext) -> None:
        self._process = ctx.process_definition()
        self._edges = ctx.edges()
        self._projection = ctx.projection()

    def around(self, parent_no: Optional[int], stage_tag: str) -> Neighbourhood:
        if parent_no is None or parent_no == ROOT_ITEM_NO:
            return Neighbourhood(ancestors=(), siblings=(), bodied_nos=frozenset())
        ancestors = self._ancestors(parent_no)
        siblings = tuple(
            hit
            for child in sorted(self._edges.children_current(parent_no))
            for hit in (self._hit(child, ORIGIN_SIBLING),)
            if hit is not None and hit.stage_tag == stage_tag
        )
        bodied = {ancestors[0].item_no} if ancestors else set()
        concepts = self._process.concept_tags()
        concept = next((hit for hit in ancestors if hit.stage_tag in concepts), None)
        if concept is not None:
            bodied.add(concept.item_no)
        logger.debug(
            "tree neighbourhood — parent %d · %d ancestors · %d same-stage siblings · "
            "bodies for %s",
            parent_no,
            len(ancestors),
            len(siblings),
            sorted(bodied),
        )
        return Neighbourhood(ancestors=ancestors, siblings=siblings, bodied_nos=frozenset(bodied))

    def _ancestors(self, parent_no: int) -> Tuple[ConfrontationHit, ...]:
        """부모부터 위로, 세대를 만나면 그 앞에서 멈춘다(세대와 루트는 싣지 않는다).

        순환이면 간선 저장소가 error로 남긴다 — 여기서는 두 번째 방문 앞에서 멈춰 그 자리까지만
        싣는다.
        """
        found: List[ConfrontationHit] = []
        visited: Set[int] = set()
        generations = self._process.generation_tags()
        for node in (parent_no, *self._edges.ancestors_current(parent_no)):
            if node == ROOT_ITEM_NO or self._projection.stage_tag_of(node) in generations:
                break
            if node in visited:
                logger.error(
                    "tree neighbourhood — node %d comes back in the ancestor chain of %d; the "
                    "ancestor section stops there",
                    node,
                    parent_no,
                )
                break
            visited.add(node)
            hit = self._hit(node, ORIGIN_ANCESTOR)
            if hit is not None:
                found.append(hit)
        return tuple(found)

    def _hit(self, item_no: int, origin: str) -> Optional[ConfrontationHit]:
        """물러났거나 현행 판이 없는 node는 서지 않는다(검색 모집단과 같은 규칙)."""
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
            similarity_ground=origin,
        )


__all__ = ["Neighbourhood", "TreeNeighbourhood"]
