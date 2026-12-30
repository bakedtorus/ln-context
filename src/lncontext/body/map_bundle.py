"""MapBundle — 지도 한 편이 덮는 **묶음 하나**.

★**묶음 축은 한 벌뿐이다**: 압축기의 묶음 단위와 응답 조립의 묶음 축이
:class:`~lncontext.body.gist_ladder.GistLadder` 의 **층 1** 그대로다. 이 모듈은 그
사다리를 부르고 각 노드에 «지금의 내용 주소»를 붙여 내줄 뿐, 제 묶기를 갖지 않는다
— 두 소비처가 각자 묶으면 «같은 묶음»이라는 계약이 주장으로만 남는다.

★**층 1만 이번 대상이다**: 더 위 층(노드를 다시 접은 것)은 산문의 재료가 아직
아니다. 여기서 층을 넓히지 않는 이유는 그것이 설계 결정의 자리이기 때문이다.

★**부를 때마다 선다**: 사다리가 계산 뷰라 이 묶음도 저장되지 않는다 — 신선도는
지켜야 할 규율이 아니라 계산의 성질이고, 캐시 쪽만이 낡을 수 있다(그 판정이
:attr:`MapBundle.content_address`).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.gist_ladder import GistLadder, ladder_members
from lncontext.body.ladder_member import LadderMember
from lncontext.body.searchable_corpus import SearchableCorpus
from lncontext.maps.map_address import content_address

logger = logging.getLogger(__name__)

FIRST_LEVEL = 1


@dataclass(frozen=True)
class MapBundle:
    """사다리 층 1의 노드 하나 + 그 재료의 내용 주소."""

    key: str
    parent_no: Optional[int]
    parent_gist: str
    members: Tuple[LadderMember, ...]
    content_address: str

    def numbers(self) -> Tuple[int, ...]:
        """이 묶음이 덮는 항목 번호들 — 출생 순 그대로."""
        return tuple(member.item_no for member in self.members)


def first_level_bundles(ctx: BodyContext) -> Tuple[MapBundle, ...]:
    """검색 가능 현행 → 층 1 묶음 전량(사다리의 차례 그대로).

    **소비처 둘이 부르는 진입점**이다 — 응답 조립(신선도 판정·수요 신호)과 압축기
    (생성 재료). 재료를 뜨는 자리가 하나라, 둘이 보는 묶음이 갈릴 길이 없다.
    """
    members = ladder_members(ctx)
    by_number: Dict[int, LadderMember] = {
        member.item_no: member for member in members
    }
    rows = SearchableCorpus(ctx).rows()
    bundles: List[MapBundle] = []
    for node in GistLadder().assemble(members):
        if node.level != FIRST_LEVEL:
            continue
        picked = tuple(
            by_number[item_no]
            for item_no in node.covered
            if item_no in by_number
        )
        missing = [
            item_no for item_no in node.covered if item_no not in rows
        ]
        if missing or len(picked) != len(node.covered):
            # 사다리를 세운 재료와 판 서수를 읽는 재료가 갈렸다 — 그 사이에 쓰기가
            # 들어온 자리다. 조용히 반쪽 묶음을 만들면 «주소는 같은데 구성원이
            # 다른» 항이 생기므로 이 묶음만 통째로 뺀다(loud).
            logger.error(
                "map bundle %r has split material — of the cover %s "
                "the revision could not be read for %s",
                node.key,
                node.covered,
                missing,
            )
            continue
        bundles.append(
            MapBundle(
                key=node.key,
                parent_no=picked[0].parent_no,
                parent_gist=picked[0].parent_gist,
                members=picked,
                content_address=content_address(
                    (item_no, rows[item_no].ordinal)
                    for item_no in node.covered
                ),
            )
        )
    logger.debug(
        "map bundles — %d level-1 nodes (%d atoms)",
        len(bundles),
        len(members),
    )
    return tuple(bundles)
