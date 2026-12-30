"""Companion — 히트/번호 → 항목 한 벌.

정본의 배역: «히트/번호 → 항목 한 벌 조립. **한 배역이 두 꼴** — 가벼운 꼴(recall)
⊥ 상태 꼴(핀포인트). 상태는 가벼운 꼴 **위에 얹는다**(꼴 일치가 구조로 참)».
그래서 :meth:`assemble_stateful` 은 :meth:`assemble_light` 를 부른 뒤 상태를 얹는다
— 두 꼴이 각자 조립하면 같은 항목이 창구에 따라 달리 보이기 시작한다.

★**검색 비용 0**: 이 배역은 :class:`~lncontext.body.corpus_indexer.
ItemCorpusIndexer` 를 부르지 않는다. 상태 여섯도 인용 발췌도 전부 **키 조회 한
겹의 저장 사실**이라, 핀포인트가 결정론적이고 강등이 없다.

★**조용한 빈 문자열 금지**: 인용 발췌는 6상태 값이고(:class:`~lncontext.
body.companion_citation.CompanionCitation`), 본문도 예산에 잘리면 그 사실을 note로
말한다. 예산이 다한 히트는 목록에서 빠지지 않고 **번호만** 남는다.

★**«절» 어휘를 그대로 쓰지 않는다**: 계승 A12의 크기 표기는 파일의 *절*을 세는
말이라(«절 N자 중 앞 M자») 0.3의 항목 **본문**에는 맞지 않는다. 상태 기계
(:class:`SectionQuotation`)는 그대로 쓰고 문면만 이 층의 어휘로 짓는다.
"""

from __future__ import annotations

import logging
from typing import List, Mapping, Optional, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.citation_edge import CitationEdge
from lncontext.body.companion_citation import (
    BEYOND_BUDGET,
    CITED,
    FOLDED_DUPLICATE,
    NOT_FOUND,
    PLACELESS,
    REVISION_MISSING,
    TARGET_DELETED,
    CompanionCitation,
)
from lncontext.body.companion_state import CompanionState
from lncontext.body.item_companion import ItemCompanion
from lncontext.body.link_neighbours import LinkNeighbours
from lncontext.body.notice import Notice
from lncontext.body.reflection_axis import AxisCarriage, ReflectionAxis
from lncontext.body.reliability_levels import ReliabilityLevels
from lncontext.body.reliability_mark import ReliabilityMark
from lncontext.body.response_bodies import ResponseBodies
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.interface_text import (
    NODE_STATE_DELETED,
    NOTICE_CITATIONS_TRUNCATED,
    PARENT_ROOT,
    TOOL_GET_LINKS_AROUND_NODES,
)
from lncontext.render.section_quotation import SectionQuotation
from lncontext.verbatim.quotation_budget import QuotationBudget

logger = logging.getLogger(__name__)

# 부모 한 줄의 두 특례 — 옛 꼴은 「(루트)」·「(삭제된 부모)」라는 **문장**을 요지
# 자리에 세웠는데, 그러면 받는 쪽이 그 문면을 요지로 읽는다. 지금은 요지 자리를
# 비우고 부모의 상태를 값으로 말한다(:meth:`parent_state`).
ROOT_PARENT_STATE = PARENT_ROOT
DELETED_PARENT_STATE = NODE_STATE_DELETED


class Companion:
    """한 배역 두 꼴 — 가벼운 꼴을 짓고, 핀포인트면 그 위에 상태를 얹는다."""

    def __init__(
        self, ctx: BodyContext, citation_cap: int, levels: ReliabilityLevels
    ) -> None:
        """*citation_cap* 은 §13.1의 **잔여 자리표**(인용 동반 상한 — 프록시 실패로
        미측정)라 기본값을 지어내지 않는다. 상한을 넘으면 자른 사실을 고지한다.

        *levels* 는 stage의 신뢰 수준 조회다 — 조립한 node와 인용된
        node에 수준을 싣고, unconfirmed 수준의 인용은 본문 없이 싣는다.
        """
        self._levels = levels
        self._items = ctx.items()
        self._edges = ctx.edges()
        self._projection = ctx.projection()
        self._citation_cap = citation_cap
        # 결정이 있는 chain 의 닫음 node 는 그 축과 함께만 본문이 나간다.
        self._axis = ReflectionAxis(ctx)

    # ------------------------------------------------------------ 가벼운 꼴

    def assemble_light(
        self,
        item_no: int,
        budget: QuotationBudget,
        origin: str = "",
        within: Optional[ResponseBodies] = None,
        axes: Optional[AxisCarriage] = None,
    ) -> ItemCompanion:
        """recall이 히트마다 받는 꼴 — 상태는 싣지 않는다.

        *budget* 은 **한 응답이 나눠 쓰는 잔액**이다(계승 A5·A12) — 앞 순위가
        길면 뒤 순위는 번호만 남고, 그 사실이 note로 나간다. *origin* 은 출처
        표식(축어·벡터·벡터↓)이고 recall이 히트에서 실어 준다.

        *within* 은 **이 응답에 이미 실은 본문**의 장부다(:class:`~lncontext.
        body.response_bodies.ResponseBodies`). 안 주면 중복을 안 본다 — 시험과
        단발 조립의 정상 형태다. 판정은 예산보다 **먼저** 서고, 전문을 실었을
        때만 적힌다(그 차례의 근거는 장부 모듈의 도크).

        *axes* 는 이 응답이 나르는 축이다. 결정이 있는 chain 의 닫음 node 는 그 축이 나가야 본문이
        나가므로, 안 주면 그 본문을 미룬다 — 축을 모르는 자리가 반성만 내보내는 길이 없다.
        """
        current = self._items.current(item_no)
        if current is None:
            raise RuntimeError(
                f"cannot assemble the light form: node {item_no} is not "
                "current. The three-way lookup answer has to split that off "
                "before calling here."
            )
        ordinal = self._ordinal_of(item_no)
        # 현행 판은 이미 읽었다 — 접힘·예산 밖에서도 그 길이를 버리지 않는다.
        # 읽지 않은 길이를 채우러 저장소를 더 읽지는 않는다.
        whole_chars = len(current.body)
        stage_tag = self._projection.stage_tag_of(item_no)
        reliability = self._levels.mark(item_no, stage_tag)
        if within is not None and within.remembers(item_no, ordinal):
            return ItemCompanion.folded(
                item_no,
                within.carriage(item_no, ordinal, known_chars=whole_chars),
                stage_tag=stage_tag,
                reliability=reliability,
            )
        if self._axis.is_closing_of_decisions(item_no) and (axes is None or not axes.admits(item_no, within)):
            parent = self._projection.current_parent_of(item_no)
            return ItemCompanion.waiting_for_axis(
                item_no,
                gist=current.gist,
                whole_chars=whole_chars,
                ordinal=ordinal,
                stage_tag=stage_tag,
                current_parent=parent,
                parent_gist=self.parent_gist(parent),
                parent_state=self.parent_state(parent),
                origin=origin,
                reliability=reliability,
            )
        if budget.allowance() == 0:
            logger.debug(
                "budget exhausted — node %d carries its number only "
                "(revision %d, %d chars)",
                item_no,
                ordinal,
                whole_chars,
            )
            return ItemCompanion.number_only(
                item_no,
                whole_chars=whole_chars,
                ordinal=ordinal,
                stage_tag=stage_tag,
                reliability=reliability,
            )
        parent = self._projection.current_parent_of(item_no)
        # ★차례가 규율이다: **본문이 먼저** 예산을 쓰고 한 홉 동반이 그 나머지를
        # 쓴다(의 칸 차례). 뒤집으면 동반이 주인공의 몫을 먹는다.
        excerpt = self._excerpt(current.body, budget)
        # 실은 판은 전문이든 예산이 자른 앞부분이든 준 것이다 — 다시 실어도 같은 앞부분이다.
        # 응답 장부의 «이 응답에 있다»는 전문일 때만 서므로, 번호로 연 get_nodes 는 그 node 를 접지 않는다.
        if within is not None and excerpt.text():
            within.record(
                item_no,
                ordinal,
                carrier=item_no,
                whole_chars=len(current.body),
                whole_shown=len(excerpt.text()) >= len(current.body),
            )
        citations, notices = self._citations(item_no, budget, within)
        return ItemCompanion(
            item_no=item_no,
            gist=current.gist,
            body=excerpt,
            stage_tag=stage_tag,
            current_parent=parent,
            parent_gist=self.parent_gist(parent),
            parent_state=self.parent_state(parent),
            citations=citations,
            origin=origin,
            notices=notices,
            reliability=reliability,
        )

    # -------------------------------------------------------- 배달 전 좌표

    def _ordinal_of(self, item_no: int) -> int:
        """현재 판 서수 — 개정 메타가 없으면 첫 판이다(키 조회 한 겹)."""
        meta = self._items.revision_meta(item_no)
        return 1 if meta is None else meta.revision_count

    def delivery_coordinate(self, item_no: int) -> Optional[Tuple[int, int]]:
        """(현재 판 서수, 본문 글자 수) — 현행이 아니면 ``None``.

        «이 본문을 이번 수명에 이미 건넸는가»(:class:`~lncontextservice.surface.
        delivered_bodies.DeliveredBodies`)의 판정은 :meth:`assemble_light` **앞**에
        서야 한다 — 뒤에 서면 이미 예산을 먹은 뒤라 «안 실었는데 잔액은 줄어든»
        자리가 되고, 생략으로 아끼려던 몫이 뒤 히트에 안 돌아간다.

        ★**여전히 키 조회 한 겹이다**: 판 열의 머리와 개정 메타 둘 다 번호
        하나로 닿는 저장 사실이라 검색 비용 0·결정론·강등 없음이 유지된다.
        """
        current = self._items.current(item_no)
        if current is None:
            return None
        return self._ordinal_of(item_no), len(current.body)

    # ------------------------------------------------------------- 상태 꼴

    def assemble_stateful(
        self,
        item_no: int,
        budget: QuotationBudget,
        neighbours: LinkNeighbours,
        within: Optional[ResponseBodies] = None,
        neighbour_states: Optional[Mapping[int, Optional[str]]] = None,
        axes: Optional[AxisCarriage] = None,
        origin: str = "",
    ) -> ItemCompanion:
        """핀포인트와 초안 대면 히트가 받는 꼴 — 가벼운 꼴 **위에** 상태 전부를 얹는다.

        *origin* 은 가벼운 꼴의 출처 표식이다 — 대면 히트가 검색이 안 근거를 실어 준다.

        *neighbours* 는 부르는 쪽이 번호 묶음 한 벌로 읽어 건넨다(:meth:`~lncontext.body.edge_store.EdgeStore.link_neighbours_of`). 항목마다
        여기서 읽으면 묶음 크기 × 종류 수만큼 질의가 선다. *neighbour_states* 도 같은 묶음
        한 벌로 읽은 이웃 번호의 트리 상태다.
        """
        base = self.assemble_light(item_no, budget, origin=origin, within=within, axes=axes)
        pair = self._edges.derivation_of(item_no)
        migrations = self._edges.migrations_of(item_no)
        superseded = self._edges.superseded_by(item_no)
        meta = self._items.revision_meta(item_no)
        current = self._items.current(item_no)
        state = CompanionState(
            born_parent=None if pair is None else pair.born_parent,
            current_parent=None if pair is None else pair.current_parent,
            # 근거 쌍은 **재배치면 없다**(근거가 간선이 아니다). 접는
            # 규칙은 MigrationEvent 한 벌이 지고(반쪽은 거기서 loud error),
            # 여기는 그 답을 그대로 얹는다 — 두 소비자가 각자 접으면 갈린다.
            migration_ground=(
                None if not migrations else migrations[-1].ground_pair()
            ),
            successor_no=None if superseded is None else superseded.from_no,
            supersession_knot=(
                None if superseded is None else superseded.ground_knot
            ),
            revision_count=1 if meta is None else meta.revision_count,
            latest_captured_at=(
                None if meta is None else meta.latest_captured_at
            ),
            latest_knot_ref=None if meta is None else meta.latest_knot_ref,
            disposition=None if current is None else current.disposition,
            complements=self._complements(item_no),
            followup_nos=self._projection.followup_nos_of(item_no),
            neighbours=neighbours,
            neighbour_states=dict(neighbour_states or {}),
        )
        if state.is_withdrawn() and state.supersession_knot is None:
            # 대체 간선은 근거 매듭 보유가 CHECK다 — 없으면 저장이 이미 이상하다.
            logger.error(
                "structural violation — the supersession edge of node %d "
                "carries no ground verdict node",
                item_no,
            )
        return base.with_state(state)

    # -------------------------------------------------------------- 부모 한 줄

    def parent_gist(self, parent: Optional[int]) -> str:
        """부모의 요지 — 루트이거나 삭제된 부모면 빈 문자열이다.

        조망 카드 층(:mod:`~lncontext.body.overview_card_layer`)도 이것을 부른다.
        두 자리에서 지으면 같은 부모가 히트 줄과 카드에서 다른 얼굴을 갖는다.

        ★**요지 자리에 요지 아닌 것을 넣지 않는다**: 옛 꼴은 이 자리에
        「(루트)」 같은 표기를 세웠는데, 그러면 받는 쪽이 그것을 부모의 요지로 읽고
        요지를 세는 계산에도 든다. 그 사실은 :meth:`parent_state` 가 값으로 답한다.
        """
        if parent is None:
            return ""
        if parent == ROOT_ITEM_NO:
            return ""
        current = self._items.current(parent)
        return "" if current is None else current.gist

    def parent_state(self, parent: Optional[int]) -> Optional[str]:
        """부모가 «요지를 가질 수 없는» 자리인가 — 루트 ⊥ 삭제됨 ⊥ 해당 없음."""
        if parent is None:
            return None
        if parent == ROOT_ITEM_NO:
            return ROOT_PARENT_STATE
        if self._items.current(parent) is None:
            return DELETED_PARENT_STATE
        return None

    # ------------------------------------------------------------------ 내부

    def _excerpt(self, body: str, budget: QuotationBudget) -> SectionQuotation:
        allowance = budget.allowance()
        taken = body[:allowance]
        budget.spend(len(taken))
        return SectionQuotation.quoted(taken, len(body))

    def _citations(
        self,
        item_no: int,
        budget: QuotationBudget,
        within: Optional[ResponseBodies] = None,
    ) -> Tuple[Tuple[CompanionCitation, ...], Tuple[Notice, ...]]:
        edges = self._edges.citations_from(item_no)
        notices: List[Notice] = []
        if len(edges) > self._citation_cap:
            logger.warning(
                "citations truncated — node %d has %d citation edges, "
                "carrying %d",
                item_no,
                len(edges),
                self._citation_cap,
            )
            # 회수 경로는 같은 본문 조회가 아니라 관계 조회다 —
            # 같은 상한에 다시 걸리는 문을 가리키면 안내가 제자리를 돈다. 인용의
            # 방향은 간선 행의 이름 그대로 «이 번호가 from 쪽»으로 싣는다.
            notices.append(
                Notice(
                    kind=NOTICE_CITATIONS_TRUNCATED,
                    values={
                        "citations_shown": self._citation_cap,
                        "citations_total": len(edges),
                        "from_no": item_no,
                        "next_tool": TOOL_GET_LINKS_AROUND_NODES,
                    },
                )
            )
        quoted = tuple(
            self._quote(edge, budget, within)
            for edge in edges[: self._citation_cap]
        )
        return quoted, tuple(notices)

    def _quote(
        self,
        edge: CitationEdge,
        budget: QuotationBudget,
        within: Optional[ResponseBodies] = None,
    ) -> CompanionCitation:
        """7상태 — **판정 차례가 규율이다**.

        **신뢰 수준이 맨 앞에 선다**: 인용된 node가 현행이고 그
        stage가 unconfirmed 수준이면 예산과 무관하게 본문을 펴지 않고 요지·stage·
        수준·확정판 번호만 싣는다 — 예산도 장부도 건드리지 않는다. 그 판정을 위해
        인용된 node의 stage를 먼저 읽고, 그 stage와 수준은 모든 인용 줄에 함께 실린다.

        그 다음 **응답 장부**다: 이미 이 응답에 실린 판이면 예산을 건드리지 않는다
        — 예산 뒤에 서면 «안 실었는데 잔액은 줄어든» 자리가 되어 아낀 몫이 뒤
        인용에 안 돌아간다. 실재 확인이 필요 없는 이유는 장부에 있다는 것이 곧 이
        응답에서 이미 실렸다는 사실이기 때문이다.

        그 다음 예산을 본다. 이어서 대상의 실재 → 삭제 → 그때-판 좌표 → 그때-판
        실재 순이고, 각 자리가 서로 다른 사유를 낸다(뭉치면 «못 찾음» 하나가 넷을
        덮는다).
        """
        stage_tag = self._levels.stage_of(edge.to_no)
        reliability = self._levels.mark(edge.to_no, stage_tag)
        if reliability is not None and reliability.is_unconfirmed():
            current = self._items.current(edge.to_no)
            if current is not None:
                logger.debug(
                    "citation %d->%d — target is unconfirmed; carried without "
                    "body (adopted by %s)",
                    edge.from_no,
                    edge.to_no,
                    reliability.adopted_by_nos,
                )
                return CompanionCitation(
                    target_no=edge.to_no,
                    target_ordinal=edge.target_ordinal,
                    state=CITED,
                    quotation=SectionQuotation.silent(),
                    stage_tag=stage_tag,
                    reliability=reliability,
                    gist=current.gist,
                )
        if self._axis.is_closing_of_decisions(edge.to_no):
            # 인용으로 딸려 나가는 닫음 node 는 요지뿐이다 — 본문은 그 축과 함께 번호로 읽는다.
            closing = self._items.current(edge.to_no)
            if closing is not None:
                return CompanionCitation(
                    target_no=edge.to_no,
                    target_ordinal=edge.target_ordinal,
                    state=CITED,
                    quotation=SectionQuotation.silent(),
                    stage_tag=stage_tag,
                    reliability=reliability,
                    gist=closing.gist,
                )
        if within is not None and within.remembers(
            edge.to_no, edge.target_ordinal
        ):
            return CompanionCitation(
                target_no=edge.to_no,
                target_ordinal=edge.target_ordinal,
                state=FOLDED_DUPLICATE,
                quotation=within.carriage(
                    edge.to_no, edge.target_ordinal
                ),
                stage_tag=stage_tag,
                reliability=reliability,
            )
        if budget.allowance() == 0:
            return CompanionCitation(
                target_no=edge.to_no,
                target_ordinal=edge.target_ordinal,
                state=BEYOND_BUDGET,
                quotation=SectionQuotation.beyond_budget(),
                stage_tag=stage_tag,
                reliability=reliability,
            )
        head = self._items.head(edge.to_no)
        if head is None:
            logger.error(
                "structural violation — citation target %d has no revision "
                "series (R9 was bypassed)",
                edge.to_no,
            )
            return self._unfound(edge, NOT_FOUND, stage_tag, reliability)
        if head.is_deletion():
            return self._unfound(edge, TARGET_DELETED, stage_tag, reliability)
        if edge.target_ordinal < 1:
            logger.error(
                "structural violation — citation edge %d->%d carries no "
                "revision coordinate",
                edge.from_no,
                edge.to_no,
            )
            return self._unfound(edge, PLACELESS, stage_tag, reliability)
        moment = self._items.revision_at(edge.to_no, edge.target_ordinal)
        if moment is None:
            return self._unfound(
                edge, REVISION_MISSING, stage_tag, reliability
            )
        allowance = budget.allowance()
        taken = moment.body[:allowance]
        budget.spend(len(taken))
        # 인용이 실은 그때-판도 잘렸든 아니든 준 것으로 적는다.
        if within is not None and taken:
            within.record(
                edge.to_no,
                edge.target_ordinal,
                carrier=edge.from_no,
                whole_chars=len(moment.body),
                whole_shown=len(taken) >= len(moment.body),
            )
        return CompanionCitation(
            target_no=edge.to_no,
            target_ordinal=edge.target_ordinal,
            state=CITED,
            quotation=SectionQuotation.quoted(taken, len(moment.body)),
            stage_tag=stage_tag,
            reliability=reliability,
        )

    @staticmethod
    def _unfound(
        edge: CitationEdge,
        state: str,
        stage_tag: Optional[str],
        reliability: Optional[ReliabilityMark],
    ) -> CompanionCitation:
        """실을 것이 없던 인용 — **사유는 상태 칸 하나**가 말한다."""
        return CompanionCitation(
            target_no=edge.to_no,
            target_ordinal=edge.target_ordinal,
            state=state,
            quotation=SectionQuotation.silent(),
            stage_tag=stage_tag,
            reliability=reliability,
        )

    def _complements(self, item_no: int) -> Tuple[int, ...]:
        """보완 형제 — 간선의 **반대 끝**들(양방향 조회의 결과를 접는다)."""
        found: List[int] = []
        for edge in self._edges.complements_of(item_no):
            other = edge.to_no if edge.from_no == item_no else edge.from_no
            if other not in found:
                found.append(other)
        return tuple(found)
