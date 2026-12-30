"""confrontation_dressing — 대면 히트에 **예산 안에서** 내용을 입히는 한 자리.

전문 · 조망 카드 · 지도 산문의 세 겹과 그 사이의 장부 규율이 여기 한 벌로 산다
(Companion). 이 층을 무는 표면은 대면이
실리는 두 문(예약·등록)뿐이고, 무엇이 실리고 무엇이 번호로만 나가는지의 판정은
전부 :meth:`ConfrontationDressing.dress` 안에서 끝난다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from lncontext.body.companion import Companion
from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.confrontation_plan import SECTION_ANCESTOR, SECTION_SIMILAR, SECTION_UPSTREAM
from lncontext.body.confrontation_result import ConfrontationResult
from lncontext.body.item_companion import ItemCompanion
from lncontext.body.link_neighbours import LinkNeighbours
from lncontext.body.map_prose import MapProse
from lncontext.body.map_prose_layer import MapProseLayer
from lncontext.body.overview_card import OverviewCard
from lncontext.body.overview_card_layer import OverviewCardLayer
from lncontext.body.reliability_levels import ReliabilityLevels
from lncontext.body.response_bodies import ResponseBodies
from lncontextservice.surface.delivered_bodies import DeliveredBodies
from lncontextservice.surface.surface_settings import SurfaceSettings
from lncontext.verbatim.quotation_budget import QuotationBudget

# 상류 축 본문 한 편의 몫 — 본문 상한보다 넉넉해 실제로는 자르지 않는다.
UPSTREAM_BODY_ALLOWANCE = 1_000_000

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SectionRow:
    """계층 대면의 위·옆·열린 reflection 칸의 내용 줄 하나 — 본문은 위 칸의
    둘만 입는다. 위치는 번호 열(parent_chain·sibling_nos·open_reflection_nos)이 나르므로, 예산에
    밀린 node는 줄이 없다."""

    hit: ConfrontationHit
    companion: Optional[ItemCompanion] = None


DressedHits = Tuple[
    Dict[int, ItemCompanion],
    Tuple[int, ...],
    Tuple[OverviewCard, ...],
    Tuple[MapProse, ...],
    Tuple[ConfrontationHit, ...],
]


class ConfrontationDressing:
    """대면 결과 하나 → 입힌 것 넷(전문 · 이미 준 번호 · 카드 · 산문)."""

    def __init__(
        self,
        companion: Companion,
        settings: SurfaceSettings,
        delivered: DeliveredBodies,
        levels: ReliabilityLevels,
        maps: Optional[MapProseLayer] = None,
    ) -> None:
        self._companion = companion
        # unconfirmed 수준의 히트를 본문 층에서 가르는 조회.
        self._levels = levels
        self._settings = settings
        self._delivered = delivered
        # 조망 카드 층은 recall과 **같은 한 벌**이다 — 각자 묶으면
        # 같은 꼬리가 창구에 따라 달리 보인다.
        self._cards = OverviewCardLayer(companion)
        # 지도 산문 층도 recall과 **같은 한 벌**이다. 여기서 세우지
        # 않고 받는 이유는 자리 때문이다 — 캐시·수요 파일은 저장소 옆에 살고, 그
        # 자리를 아는 것은 조립이다. 안 주면 산문 층이 없다(응답 꼴 불변).
        self._maps = maps

    def dress(
        self, result: ConfrontationResult
    ) -> Tuple[
        Dict[int, ItemCompanion],
        Tuple[int, ...],
        Tuple[OverviewCard, ...],
        Tuple[MapProse, ...],
        Tuple[ConfrontationHit, ...],
    ]:
        """대면 히트에 **예산 안에서** 본문·부모·인용을 입힌다(Companion).

        발췌의 예산 정책이 두 벌이 되지 않게 :class:`Companion` 한 벌을 그대로
        쓴다 — 여기서 ``body[:n]`` 을 직접 자르면 같은 정책이 두 루트가 된다.
        현행이 아닌 번호(경합으로 그 사이 삭제·대체)는 입히지 못하고 그 사실이
        loud 로그로 남는다 — 조용히 빈 본문이 되지 않는다.

        ★**이번 수명에 이미 건넨 판은 내용을 표기하지 않는다**(:class:`~lncontext.
        surface.delivered_bodies.DeliveredBodies`). 무엇이 대면에 실릴지는 검색
        한 벌이 정하고 **그 번호는 전량 나간다** — 줄이는 것은 이미
        준 것의 **재표기**뿐이다.

        ★**돌려주는 둘째 값이 그 번호들이다.** 이들은 히트 줄을 세우지 않는다 —
        요지·층 태그·부모·출처 표식·사유 문면까지 전부 이미 준 것이고, 그것을
        히트 수만큼 곱하면 본문을 뺀 의미가 없어진다(2026-08-14 실측: 본문을
        뺀 응답이 여전히 회당 5,533자였고 그중 실질 내용은 0이었다). 목록에서
        조용히 빠지는 것이 아니라 **봉투가 번호로 말한다** — 그 번호의
        내용은 이번 수명에 이미 이 행위자의 컨텍스트에 있다.

        차례가 규율이다:

        1. **장부 판정이 예산보다 먼저다** — 뒤에 서면 이미 잔액을 먹은 뒤라,
           생략으로 아낀 몫이 뒤 히트에 안 돌아간다(아끼는 것이 목적의 절반이다).
        2. **실은 것은 적는다** — 전문이든 예산이 자른 앞부분이든 실린 판은 준 것이다.
           다시 실어도 같은 앞부분이고, 번호로 여는 get_nodes 는 수명 장부를 보지 않아
           접힌 node 도 그 문에서는 예산 안에서 실린다. 예산이 다해 번호만 남은 히트는 아무것도 안 실었으므로 적지 않는다.

        ★**적는 일은 여기가 아니라 응답 장부가 진다**: 내보내는
        자리가 조립 한 곳이라 거기서 두 장부에 함께 적어야 경로가 안 새고, 실제로
        여기서 히트 경로만 적던 동안 **인용으로 나간 본문이 수명 장부에 안 적혀**
        다음 대면에 다시 실렸다.

        ★**돌려주는 셋째 값이 조망 카드다**: 전문
        층이 예산을 다 쓰고 **남은 히트**를 현재 부모별로 묶어 «부모 요지 +
        구성원들의 요지·번호»로 싣는다. 꼬리에 드는 것은 예산이 밀어낸 자리뿐이라
        — 장부가 접은 번호는 이 루프에서 이미 빠져 나갔다 — 수명 장부 규율이 카드
        층에서도 그대로 선다. 묶기·예산은 recall과 **같은 한 벌**이 진다.

        ★**돌려주는 넷째 값이 지도 산문이다**: 카드도 못 데려간
        자리를 사다리 층 1 묶음의 **안내판**으로 싣는다. 그 산문은 이 응답이 낳는
        것이 아니라 압축기가 캐시에 눕힌 것을 읽는 것이고, 신선하지 않으면 안
        실린다 — 그 자리는 수요로 남는다. 여기서도 «장부 판정이 예산보다 먼저»가
        그대로인데, 무는 장부가 항목이 아니라 **산문 키**의 것이라 두 장부는 서로를
        오염시키지 않는다.

        ★**돌려주는 다섯째 값이 unconfirmed 수준의 히트다**: 그 히트는
        본문을 입히지 않고 순위 그대로 따로 나간다 — 장부·예산을 건드리지 않으므로
        본문 예산은 나머지 히트가 전부 쓴다. 번호는 여전히 제시 집합에 든다(그
        집합은 검색 한 벌의 것이라 여기서 줄지 않는다).
        """
        if result.cards_only:
            return self._cards_only(result)
        return self._dress_hits(
            result.hits,
            self._settings.budget(),
            ResponseBodies(lifetime=self._delivered),
        )

    def dress_sections(
        self, result: ConfrontationResult
    ) -> Tuple[DressedHits, Dict[str, Tuple[SectionRow, ...]]]:
        """계층 대면 — 칸의 차례대로 **한 본문 예산**을 쓰고, tree 칸의 내용 줄을 낸다.

        위 칸은 부모와 가장 가까운 concept 조상(``bodied_nos``)만 본문을 입고, 이번 수명에 건넨
        판이면 줄 없이 이미 보인 번호로 간다. 나머지 위 칸 줄과 옆·열린 reflection 칸 줄은 요지
        줄이고 카드 예산을 함께 쓴다. 넘친 node는 줄이 없다 — 위치는 칸의 번호 열(응답의
        parent_chain·sibling_nos·open_reflection_nos)이 나른다. 유사도 칸은 남은 예산으로
        :meth:`dress` 와 같은 길을 돈다. 칸이 없는 결과면 :meth:`dress` 그대로다.
        """
        dressed_hits, rows = self._dress_layered(result)
        if not result.upstream_hits():
            return dressed_hits, rows
        upstream_rows, upstream_folded = self._dress_upstream(result)
        dressed, already, cards, maps, unconfirmed = dressed_hits
        return (dressed, (*upstream_folded, *already), cards, maps, unconfirmed), {
            **rows, SECTION_UPSTREAM: upstream_rows,
        }

    def _dress_upstream(self, result: ConfrontationResult) -> Tuple[Tuple[SectionRow, ...], Tuple[int, ...]]:
        """리뷰어 초안의 상류 칸 — 축은 본문, 인용은 요지 줄이다.

        축 본문은 인용 예산에 들지 않고 잘리지 않는다(사용자: «상위 직속노드 본문 포함»). 이번 수명에 같은
        판의 본문을 이미 보냈으면 줄 없이 이미 보인 번호로 간다(«본문 중복제출만 생략»). 인용 node는
        예산 없이 요지 줄로 선다 — 번호와 요지가 그 칸의 내용 전부라 자를 것이 없다.
        """
        unlimited = QuotationBudget(per_quote=UPSTREAM_BODY_ALLOWANCE, total=UPSTREAM_BODY_ALLOWANCE * 64)
        within = ResponseBodies(lifetime=self._delivered)
        rows: List[SectionRow] = []
        folded: List[int] = []
        for hit in result.upstream_axis:
            row = self._bodied_row(hit, unlimited, within)
            if row is None:
                folded.append(hit.item_no)
            else:
                rows.append(row)
        rows.extend(SectionRow(hit=hit) for hit in result.upstream_cited)
        logger.debug(
            "reviewer upstream dressed — axis %d (bodies %d, folded %d), cited %d",
            len(result.upstream_axis), len(result.upstream_axis) - len(folded), len(folded),
            len(result.upstream_cited),
        )
        return tuple(rows), tuple(folded)

    def _dress_layered(
        self, result: ConfrontationResult
    ) -> Tuple[DressedHits, Dict[str, Tuple[SectionRow, ...]]]:
        if not result.sections:
            return self.dress(result), {}
        budget = self._settings.budget()
        within = ResponseBodies(lifetime=self._delivered)
        summaries = self._settings.card_total()
        similar: DressedHits = ({}, (), (), (), ())
        folded: List[int] = []
        over_budget = 0
        rows: Dict[str, Tuple[SectionRow, ...]] = {}
        for name, hits in result.sections:
            if name == SECTION_SIMILAR:
                similar = self._dress_hits(hits, budget, within)
                continue
            section: List[SectionRow] = []
            folded_before = len(folded)
            for hit in hits:
                if name == SECTION_ANCESTOR and hit.item_no in result.bodied_nos:
                    row = self._bodied_row(hit, budget, within)
                    if row is None:
                        folded.append(hit.item_no)
                    else:
                        section.append(row)
                    continue
                if summaries < len(hit.gist):
                    # 예산을 넘은 줄은 짓지 않는다 — 번호는 위치 열에 남는다.
                    over_budget += 1
                    continue
                summaries -= len(hit.gist)
                section.append(SectionRow(hit=hit))
            rows[name] = tuple(section)
            logger.debug(
                "layered section %s — positions %d, rows %d, folded %d",
                name,
                len(hits),
                len(section),
                len(folded) - folded_before,
            )
        dressed, already, cards, maps, unconfirmed = similar
        logger.debug(
            "layered confrontation dressed — %s; %d folded bodies, %d rows past the card budget",
            ", ".join(f"{name} {len(section)}" for name, section in rows.items()),
            len(folded),
            over_budget,
        )
        return (dressed, (*folded, *already), cards, maps, unconfirmed), rows

    def _bodied_row(
        self, hit: ConfrontationHit, budget: QuotationBudget, within: ResponseBodies
    ) -> Optional[SectionRow]:
        """본문을 입을 위 칸 줄 — 이번 수명에 건넸으면 ``None`` (번호로 접힌다)."""
        coordinate = self._companion.delivery_coordinate(hit.item_no)
        if coordinate is None:
            logger.error(
                "no body could be attached to ancestor %d — it stopped being current "
                "between the search and now",
                hit.item_no,
            )
            return SectionRow(hit=hit)
        ordinal, _whole = coordinate
        if self._delivered.remembers(hit.item_no, ordinal):
            return None
        companion = self._companion.assemble_light(
            hit.item_no, budget, origin=hit.similarity_ground, within=within
        )
        return SectionRow(hit=hit, companion=companion)

    def _dress_hits(
        self,
        hits: Sequence[ConfrontationHit],
        budget: QuotationBudget,
        within: ResponseBodies,
    ) -> DressedHits:
        """히트들에 예산 안에서 본문을 입힌다 — :meth:`dress` 의 본문(아래 차례 그대로)."""
        # 수명 장부 ⊥ 응답 장부 — 범위가 다를 뿐 적는 대상은 같다.
        # 이쪽은 «이번 응답에 이미 실었는가»라 히트끼리 서로를 인용할 때의 겹침을
        # 잡고(수명 장부가 못 보는 자리 — 첫 실림 **안**에서 나는 겹침이다),
        # 실은 사실은 lifetime으로 전파되어 다음 대면까지 산다.
        dressed: Dict[int, ItemCompanion] = {}
        already: List[int] = []
        tail: List[ConfrontationHit] = []
        unconfirmed: List[ConfrontationHit] = []
        for hit in hits:
            if self._levels.is_unconfirmed_stage(hit.stage_tag):
                unconfirmed.append(hit)
                continue
            coordinate = self._companion.delivery_coordinate(hit.item_no)
            if coordinate is None:
                logger.error(
                    "no body could be attached to hit %d — it stopped being "
                    "current between the search and now; ask get_nodes for "
                    "its state",
                    hit.item_no,
                )
                continue
            ordinal, _whole = coordinate
            if self._delivered.remembers(hit.item_no, ordinal):
                already.append(hit.item_no)
                continue
            # 대면 히트는 상태 메타를 싣고 연결번호 배열은 싣지 않는다 — 그려지지 않을
            # 이웃 번호를 읽는 질의를 세우지 않으려고 빈 이웃을 건넨다. 그리는 쪽은 include_links=False 다.
            companion = self._companion.assemble_stateful(
                hit.item_no,
                budget,
                LinkNeighbours(),
                within=within,
                origin=hit.similarity_ground,
            )
            dressed[hit.item_no] = companion
            if companion.beyond_budget:
                tail.append(hit)
        cards = self._cards.build(tail, self._settings.card_total())
        carded = {item_no for card in cards for item_no in card.numbers()}
        maps = (
            ()
            if self._maps is None
            else self._maps.build(
                [hit for hit in tail if hit.item_no not in carded]
            )
        )
        logger.debug(
            "confrontation dressed — %d hits, %d dressed, %d unconfirmed, "
            "%d folded, %d cards, %d maps",
            len(hits),
            len(dressed),
            len(unconfirmed),
            len(already),
            len(cards),
            len(maps),
        )
        return dressed, tuple(already), cards, maps, tuple(unconfirmed)

    def _cards_only(
        self, result: ConfrontationResult
    ) -> Tuple[
        Dict[int, ItemCompanion],
        Tuple[int, ...],
        Tuple[OverviewCard, ...],
        Tuple[MapProse, ...],
        Tuple[ConfrontationHit, ...],
    ]:
        """트리 대면 — 본문을 입히지 않고 히트 전부를 조망 카드로 싣는다.

        결론을 쓰는 쪽은 그 트리를 이미 읽었으므로 본문을 다시 실을 까닭이 없다.
        본문을 싣지 않으니 수명 장부도 지도 산문도 쓰지 않는다. 카드 예산을 넘은
        히트는 본문 없는 히트 줄로 남는다(번호는 제시 집합에 그대로 든다).
        """
        cards = self._cards.build(list(result.hits), self._settings.card_total())
        logger.debug(
            "tree confrontation dressed as cards — %d hits, %d cards",
            len(result.hits),
            len(cards),
        )
        return {}, (), cards, (), ()
