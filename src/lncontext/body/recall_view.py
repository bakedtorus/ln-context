"""RecallView — 질의 recall 창구.

정본 §7의 일곱 걸음을 그대로 잇는다: 형식 검증 → **ScopeFilter 파싱**(층 어휘는
ProcessDefinition 대조) → 후보 모으기·문턱·리랭크 → **히트마다 Companion 가벼운
꼴** → 0건 경계의 진술 → 콜드·강등 라벨.

이 표면이 지는 것은 **차례와 거절**뿐이다: 검색 한 벌은
:class:`~lncontext.body.confrontation.CorpusConfrontation` 이(대면과 공유),
항목 조립은 :class:`~lncontext.body.companion.Companion` 이 진다. 자기 셈을 가지면
대면과 recall의 답이 조용히 갈린다.

★**상태 상세를 싣지 않는 가벼운 문이다**(머리): 찾은 뒤 다루기로 정했을 때의
정보(부모 쌍·대체됨·수정 이력)는 핀포인트의 몫이다. 한 홉을 넘겨 확장하지 않는
것도 같은 규율 — 더 필요하면 번호로 한 번 더 물으면 되고 그 비용은 0이다.

★**꼬리에는 조망 카드가 선다**: 전문 층이 예산을
다 쓰고 남은 히트가 있으면 그것을 현재 부모별로 묶어 «부모 요지 + 구성원들의
요지·번호» 한 장씩으로 싣는다. 묶기와 예산은
:class:`~lncontext.body.overview_card_layer.OverviewCardLayer` 한 벌이 지고 —
예약 대면도 같은 벌을 쓴다 — 이 창구는 **꼬리를 고르는 일**만 한다.

★**카드도 못 담은 자리에는 지도 산문이 선다**: 카드가 데려가지 못한
꼬리를 사다리 층 1 묶음으로 접고, 그 묶음의 **신선한** 캐시 항을 순위순·편 단위
탐욕으로 싣는다. 낳는 일은 본체 밖(압축기)이라 이 경로는 **읽기만** 하고, 캐시가
없거나 낡은 자리는 수요로 남는다 —
:class:`~lncontext.body.map_prose_layer.MapProseLayer` 한 벌이 그 몫 전부를 지고
예약 대면도 같은 벌을 쓴다.

★**오타를 «0건»으로 위장하지 않는다**: 층 명칭이 어휘 밖이면
``R-LAYER-VOCAB`` 로 loud 거절하고 허용 명칭 전량을 싣는다. 스코프를 무시한 전량
검색 폴백은 이 창구에서 가장 나쁜 실패다(답이 넓어져 «찾았다»로 보인다).

★**이 창구는 수명 장부를 함께 문다**: 내용을 내보내는 문이라 «이번 수명에 이미 준
판»은 여기서도 접히고, 전문을 실은 것은 여기서도 적힌다 — 판정·기록·문면은 예약
대면과 **같은 부품**이 지고(:class:`~lncontext.body.response_bodies.ResponseBodies`
+ 상위 장부), 이 창구가 지는 것은 그 판정을 **예산 앞에** 세우는 차례뿐이다. 접힌
몫은 뒤 순위의 전문이 채운다.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import AbstractSet, List, Optional, Sequence, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.companion import Companion
from lncontext.body.confrontation import CorpusConfrontation, RetrieveCounts
from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.item_companion import ItemCompanion
from lncontext.body.map_prose import MapProse
from lncontext.body.map_prose_layer import MapProseLayer
from lncontext.body.overview_card import OverviewCard
from lncontext.body.overview_card_layer import OverviewCardLayer
from lncontext.body.recall_report import RecallReport
from lncontext.body.reflection_axis import AxisCarriage
from lncontext.body.reliability_levels import ReliabilityLevels
from lncontext.body.response_bodies import LifetimeLedger, ResponseBodies
from lncontext.body.role_table import UNDECLARED, RoleSet
from lncontext.body.scope_filter import ScopeFilter
from lncontext.search.time_range import TimeRange
from lncontext.verbatim.quotation_budget import QuotationBudget
from lncontext.interface_text import TOOL_RETRIEVE_NODES

logger = logging.getLogger(__name__)

SURFACE = TOOL_RETRIEVE_NODES
_ALL_TIME = TimeRange()


class RecallView:
    """질의·스코프·예산 → 히트 한 벌 + 경계의 진술."""

    def __init__(
        self,
        ctx: BodyContext,
        confrontation: CorpusConfrontation,
        companion: Companion,
        levels: ReliabilityLevels,
        lifetime: Optional[LifetimeLedger] = None,
        maps: Optional[MapProseLayer] = None,
    ) -> None:
        """*lifetime* 을 안 주면 이 창구는 «이번 수명»을 모른다.

        끄는 인자가 아니라 **장부가 없는 무대**의 정상 형태다(단발 조립·시험) —
        수명의 뜻은 프로세스가 쥐므로 그 벌을 조립이 물려준다. 이름으로만 받는
        것도 층 때문이다: 본체가 표면 타입을 알면 방향이 뒤집힌다.

        *maps* 를 안 주면 **산문 층이 아예 없다** — 캐시·수요의
        자리가 저장소 옆이라 그 자리를 아는 조립이 한 벌을 세워 넘긴다. 없는 것은
        실패가 아니라 해상도 하나가 빠진 것이고, 응답의 꼴은 그대로다.

        *levels* 는 stage의 신뢰 수준 조회다 — unconfirmed 수준의
        히트는 본문 층에 오르지 않고 따로 묶인다.
        """
        self._ctx = ctx
        self._levels = levels
        self._process = ctx.process_definition()
        self._confrontation = confrontation
        self._companion = companion
        self._cards = OverviewCardLayer(companion)
        self._maps = maps
        self._lifetime = lifetime

    def build(
        self,
        query: str,
        budget: QuotationBudget,
        stage_tags: Optional[Sequence[str]] = None,
        under: Optional[int] = None,
        period: TimeRange = _ALL_TIME,
        after_time: Optional[str] = None,
        before_time: Optional[str] = None,
        *,
        card_total: int,
        counts: RetrieveCounts,
        roles: RoleSet = UNDECLARED,
    ) -> RecallReport:
        """recall 한 판. 스코프 축 셋은 **구조화된 인자**로 받는다.

        문자열 스코프의 토큰 문법은 정본이 정하지 않았다(설계 공백 —
        :mod:`~lncontext.body.scope_filter` 도크) — 그래서 여기서 문법을 지어내지
        않고, 파싱이 정해지면 그 자리 하나만 앞에 붙는다.

        *budget* 은 한 응답이 나눠 쓰는 인용·본문 예산이다(«각 표면 예산
        상한» = 잔여 자리표라 값은 부르는 쪽이 정한다). 예산이 다해도 히트는
        목록에서 빠지지 않는다 — 번호만 남고 그 사실이 말로 나간다.

        *card_total* 은 그 «번호만» 자리를 메우는 **조망 카드**의 글자 총량이고
        (전문 예산과 **독립인 별도 자리표**), 기본값을 두지
        않는다: 자리표를 이 자리에서 지어내면 정본의 값이 말없이 대체된다.
        0이면 카드 층이 없다 — 그건 «없음»을 자리표가 말한 것이라 침묵이
        아니다(응답의 꼴이 카드 이전과 정확히 같아진다).

        *roles* 는 부른 호출자의 역할이다 — *stage_tags* 를 직접 주지 않은 검색은 그 대면 stage 안에서
        찾고, 주었으면 역할과 상관없이 그대로 찾는다.

        *counts* 는 retrieve의 수 셋이다 — 기본값은 표면 설정이 쥐므로 여기서 짓지 않는다.
        """
        scope = self._scope(
            stage_tags, under, period, after_time, before_time, roles
        )
        reading = self._confrontation.retrieve(query, scope, counts)
        # 장부 둘 — 범위만 다르고 적는 대상은 같다. 이쪽(응답 장부)은 «이번
        # 응답에 이미 실었는가»라 한 항목이 제 순위와 남의 인용으로 겹쳐 서는
        # 것을 막고, 실은 사실은 수명 장부로 전파되어 이 응답 밖까지
        # 산다.
        within = ResponseBodies(lifetime=self._lifetime)
        # 검색은 찾는 문이라 축을 싣지 않는다 — 축이 이 문맥에 다 나간 닫음 node 만 본문을 낸다.
        axes = AxisCarriage(self._ctx, self._lifetime, gives=False)
        hits: List[ItemCompanion] = []
        already: List[int] = []
        # 꼬리 = **전문 층이 다 쓰고 남은 히트**. 장부가 접은
        # 자리는 여기 안 든다 — 그건 이미 준 것이라 어느 해상도에도 다시 오르지
        # 않는다(그 갈림은 ItemCompanion.beyond_budget이 진다).
        tail: List[ConfrontationHit] = []
        # unconfirmed 수준의 히트 — 본문 층에서 빼 순위 그대로 따로
        # 싣는다. 본문을 안 싣는 자리라 장부도 예산도 건드리지 않고, 본문 예산은
        # 나머지 히트가 전부 쓴다.
        unconfirmed: List[ConfrontationHit] = []
        for hit in reading.hits:
            if self._levels.is_unconfirmed_stage(hit.stage_tag):
                unconfirmed.append(hit)
                continue
            if self._given_before(hit.item_no):
                already.append(hit.item_no)
                continue
            dressed = self._companion.assemble_light(
                hit.item_no,
                budget,
                origin=hit.similarity_ground,
                within=within,
                axes=axes,
            )
            hits.append(dressed)
            if dressed.beyond_budget:
                tail.append(hit)
        cards = self._cards.build(tail, card_total)
        maps = self._mapped(tail, cards)
        report = RecallReport(
            reading=reading,
            hits=tuple(hits),
            cards=cards,
            already=tuple(already),
            maps=maps,
            unconfirmed=tuple(unconfirmed),
            waiting=axes.held(),
        )
        logger.debug(
            "retrieve_nodes — query %d chars, population %d, hits %d, "
            "unconfirmed %d, folded %d, tail %d, cards %d, maps %d, "
            "degradation %r",
            len(query),
            reading.population,
            len(hits),
            len(unconfirmed),
            len(already),
            len(tail),
            len(cards),
            len(maps),
            reading.degradation,
        )
        if not hits and not unconfirmed:
            logger.info(
                "retrieve_nodes returned 0 hits — boundary %r",
                report.boundary(),
            )
        return report

    # ------------------------------------------------------------------ 내부

    def near(
        self, query: str, stage_tags: AbstractSet[str], *, cosine_floor: float, candidates: int, limit: int,
    ) -> Tuple[ConfrontationHit, ...]:
        """턴 앞의 회상이 싣는 히트 — 문턱을 넘고 이번 수명에 아직 안 준 것만 *limit* 까지.

        장부는 읽기만 한다. 이 문이 발췌를 실었다고 «전문을 줬다»고 적으면 뒤의 검색이 본문을 접는다. 결정의 사슬을
        닫는 node는 그 축이 이미 나갔을 때만 본문을 싣고, 아니면 요지만 싣는다.
        """
        carriage = AxisCarriage(self._ctx, lifetime=self._lifetime, gives=False)
        hits: List[ConfrontationHit] = []
        for hit in self._confrontation.warm_hits(
            query, stage_tags, cosine_floor=cosine_floor, candidates=candidates
        ):
            if self._was_shown(hit.item_no):
                continue
            hits.append(hit if carriage.admits(hit.item_no) else replace(hit, excerpt=""))
            if len(hits) >= limit:
                break
        return tuple(hits)

    def _was_shown(self, item_no: int) -> bool:
        """이 판을 검색이나 번호로 이미 건넸는가 — 잘린 앞부분도 건넨 것이다."""
        meta = self._ctx.items().revision_meta(item_no)
        if self._lifetime is None or meta is None:
            return False
        ordinal = meta.revision_count
        return self._lifetime.remembers(item_no, ordinal) or self._lifetime.remembers_whole(item_no, ordinal)

    def _mapped(
        self,
        tail: Sequence[ConfrontationHit],
        cards: Sequence[OverviewCard],
    ) -> Tuple[MapProse, ...]:
        """카드 **뒤**의 층 — 카드가 데려간 자리는 산문의 대상이 아니다.

        차례가 곧 해상도의 사다리다: 전문 → 카드 → 산문 → 번호. 카드가 이미
        요지까지 실은 자리에 산문을 또 세우면 같은 사실이 두 해상도로 나간다.
        """
        if self._maps is None:
            return ()
        carded = {
            item_no for card in cards for item_no in card.numbers()
        }
        return self._maps.build(
            [hit for hit in tail if hit.item_no not in carded]
        )

    def _given_before(self, item_no: int) -> bool:
        """이 판의 전문을 이번 수명에 이미 줬는가 — **예산 앞에** 서는 판정.

        참이면 그 히트는 줄을 세우지 않고 번호만 모인다 — 요지·자리·출처 표식까지
        전부 이미 준 것이라, 본문만 빼고 나머지를 히트 수만큼 곱하면 그 줄이
        나르는 정보가 0이다. 판정이 예산 뒤에 서면 «안 실었는데 잔액은 줄어든»
        자리가 되어 아낀 몫이 뒤 순위에 안 돌아간다.

        현행이 아니게 된 번호(제시와 조립 사이의 경합)는 **접지 않는다** — 좌표가
        없어 판정할 것이 없고, 그 사실은 조립이 loud로 진다.
        """
        if self._lifetime is None:
            return False
        coordinate = self._companion.delivery_coordinate(item_no)
        if coordinate is None:
            return False
        ordinal, _whole = coordinate
        return self._lifetime.remembers(item_no, ordinal)

    def _scope(
        self,
        stage_tags: Optional[Sequence[str]],
        under: Optional[int],
        period: TimeRange,
        after_time: Optional[str],
        before_time: Optional[str],
        roles: RoleSet,
    ) -> Optional[ScopeFilter]:
        """축이 하나도 없으면 스코프 객체를 만들지 않는다(모집단 전량)."""
        role_ids: Sequence[str] = ()
        if stage_tags is None and roles.is_declared():
            stage_tags, role_ids = roles.confronts, roles.role_ids
        if stage_tags is None and under is None and period is _ALL_TIME:
            return None
        return ScopeFilter(
            self._process,
            SURFACE,
            stage_tags=stage_tags,
            under=under,
            period=period,
            after_time=after_time,
            before_time=before_time,
            role_ids=role_ids,
        )
