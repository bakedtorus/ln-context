"""PinpointView — 핀포인트 창구.

번호 묶음 → 삼분 응답. 세 규율이 이 표면의 전부다:

1. **상한 초과는 자르지 않고 loud 거절** — 자르면 «물어본 번호 중 어느 것이
   빠졌나»가 조용해진다. 상한은 §13.1의 산식(⌊예산_tok ÷ 889⌋)이 정하는데 예산
   정책이 아직 없어 **인자**로 받는다(자리표를 이 층이 지어내지 않는다).
2. **중복은 접고 접은 수를 명시**한다.
3. **삼분** — 현행(상태 전부) ⊥ 삭제됨(내용 없음·이력 안내) ⊥ 존재하지 않음
   (취소·만료는 사유 노출·예약중은 접기).

★**검색 비용 0**: 이 창구는 :class:`~lncontext.body.corpus_indexer.
ItemCorpusIndexer` 를 부르지 않는다. **물러난 항목의 핀포인트도 정상 응답이다** —
여기서 거절하면 검색에서 빠진 몸체의 도달 수단이 사라진다.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from typing import Dict, Iterable, Mapping, Optional, Sequence, Set, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.companion import Companion
from lncontext.body.link_neighbours import LinkNeighbours
from lncontext.body.node_states import NodeStates
from lncontext.body.pinpoint_entry import (
    ABSENT,
    DELETED,
    PRESENT,
    PinpointEntry,
)
from lncontext.body.pinpoint_report import PinpointReport
from lncontext.body.read_rejection import ReadRejection
from lncontext.body.write_checks import fix_argument
from lncontext.body.reflection_axis import AxisCarriage
from lncontext.body.response_bodies import LifetimeLedger, ResponseBodies
from lncontext.body.reservation_ledger import (
    STATE_OPEN,
    STATE_UNKNOWN,
)
from lncontext.verbatim.quotation_budget import QuotationBudget
from lncontext.interface_text import (
    ABSENCE_COMMITTED_WITHOUT_REVISIONS,
    ABSENCE_DRAFT_CANCELLED,
    ABSENCE_DRAFT_EXPIRED,
    ABSENCE_DRAFTED,
    ABSENCE_NEVER_ISSUED,
    TOOL_GET_CHANGELOG_OF_NODE,
    TOOL_GET_NODES,
    TOOL_RETRIEVE_NODES,
)

logger = logging.getLogger(__name__)

SURFACE = TOOL_GET_NODES
# 거절이 가리키는 «고칠 자리» — 번호 묶음을 나르는 인자의 이름.
NUMBERS_ARGUMENT = "node_nos"
# 삭제된 노드에서 이어 갈 문 — 내용은 이력열람만이 답한다.
HISTORY_DOOR = TOOL_GET_CHANGELOG_OF_NODE
# 번호에 구멍이 난 자리가 실제로 놓인 상태 — 예약 원장의 어휘를 응답의
# 어휘로 옮기는 표다. 열린 예약은 «초안이 서 있다»까지만 말하고 그 내용은 안
# 드러낸다(2스텝 계약이 예약의 외부 가시성을 아직 정하지 않았다).
_ABSENCE_STATES = {
    STATE_UNKNOWN: ABSENCE_NEVER_ISSUED,
    STATE_OPEN: ABSENCE_DRAFTED,
    "cancelled": ABSENCE_DRAFT_CANCELLED,
    "expired": ABSENCE_DRAFT_EXPIRED,
    "committed": ABSENCE_COMMITTED_WITHOUT_REVISIONS,
}


class PinpointView:
    """번호 묶음 → 삼분. 상태는 Companion이 얹고 이 층은 갈래만 정한다."""

    def __init__(
        self, ctx: BodyContext, companion: Companion, bundle_cap: int,
        lifetime: Optional[LifetimeLedger] = None,
    ) -> None:
        """*bundle_cap* 은 §13.1의 자리표(산식은 있으나 예산 정책 대기)다.

        *lifetime* 은 **축에만** 쓴다 — 물은 번호의 본문은 아래 근거대로 이 장부로 접지 않는다.
        """
        self._ctx = ctx
        self._lifetime = lifetime
        self._items = ctx.items()
        self._edges = ctx.edges()
        self._reservations = ctx.reservations()
        self._companion = companion
        self._bundle_cap = bundle_cap
        self._node_states = NodeStates(ctx)

    def build(
        self, numbers: Sequence[int], budget: QuotationBudget
    ) -> PinpointReport:
        """묶음 하나의 답 — 요청 순서 보존·중복 접기·상한 초과는 거절."""
        asked = tuple(numbers)
        unique = tuple(dict.fromkeys(asked))
        self._require_within_cap(asked, unique)
        # 이 응답에 이미 실은 본문의 장부(되먹임 2026-08-14) — 묶음 안의
        # 한 항목이 남의 인용으로 이미 실렸으면 제 자리에서 다시 싣지 않는다.
        #
        # ★**수명 장부는 안 문다**: 번호로 여는 문은 접힘의 사유가 가리키는
        # **회수 문**이라, 거기까지 접으면 안내가 막다른 길이 된다. 그래서 이
        # 자리의 장부는 언제나 이 응답 하나짜리다.
        within = ResponseBodies()
        # 닫음 node 의 축 — 이 문맥에 이미 전문으로 나간 축은 번호만 선다.
        axes = AxisCarriage(self._ctx, self._lifetime)
        # 이웃 번호는 묶음 한 벌로 읽는다 — 종류마다 질의 하나.
        neighbours = self._edges.link_neighbours_of(unique)
        # 이웃 번호의 상태도 묶음 한 벌로 한 번 읽는다 — 응답이 node index로 그린다.
        states = self._node_states.of(sorted(self._neighbour_numbers(neighbours.values())))
        # 현행 판의 구조화 명세도 묶음 한 벌로 한 번 읽는다 — 명세 없는 node 는 빠진다.
        specs = self._items.current_structured_specs(unique)
        answers: Dict[int, PinpointEntry] = {}
        for item_no in unique:
            answer = self._answer(
                item_no,
                budget,
                asked.count(item_no),
                within,
                neighbours[item_no],
                states,
                axes,
            )
            if answer.kind == PRESENT and item_no in specs:
                answer = replace(answer, structured_spec=specs[item_no])
            answers[item_no] = answer
        if self._lifetime is not None:
            # 이 문이 낸 전문도 이 문맥에 나간 것이다 — 뒤의 축의 판정만 이것을 본다.
            for item_no, ordinal in within.whole_bodies():
                self._lifetime.record_read(item_no, ordinal)
        report = PinpointReport(
            entries=tuple(answers[item_no] for item_no in unique),
            asked=len(asked),
            folded=len(asked) - len(unique),
            carried=axes.carried(),
        )
        logger.debug(
            "pinpoint — asked %d · answered %d · folded %d · "
            "current %d · deleted %d · absent %d",
            report.asked,
            len(report.entries),
            report.folded,
            report.count_of(PRESENT),
            report.count_of(DELETED),
            report.count_of(ABSENT),
        )
        return report

    # ------------------------------------------------------------------ 내부

    @staticmethod
    def _neighbour_numbers(found: Iterable[LinkNeighbours]) -> Set[int]:
        numbers: Set[int] = set()
        for one in found:
            numbers.update(one.cited_nos, one.citing_nos, one.related_nos, one.child_nos, one.predecessor_nos)
        return numbers

    def _require_within_cap(
        self, asked: Tuple[int, ...], unique: Tuple[int, ...]
    ) -> None:
        if len(unique) <= self._bundle_cap:
            return
        raise ReadRejection(
            SURFACE,
            fix_argument(
                "node_nos_over_cap",
                NUMBERS_ARGUMENT,
                expected={"max_items": self._bundle_cap},
                actual=len(unique),
            ),
        )

    def _answer(
        self,
        item_no: int,
        budget: QuotationBudget,
        asked_times: int,
        within: ResponseBodies,
        neighbours: LinkNeighbours,
        states: Mapping[int, Optional[str]],
        axes: AxisCarriage,
    ) -> PinpointEntry:
        head = self._items.head(item_no)
        if head is None:
            return self._absent(item_no, asked_times)
        if head.is_deletion():
            return PinpointEntry(
                item_no=item_no,
                kind=DELETED,
                next_tool=HISTORY_DOOR,
                asked_times=asked_times,
            )
        return PinpointEntry(
            item_no=item_no,
            kind=PRESENT,
            companion=self._companion.assemble_stateful(
                item_no, budget, neighbours, within=within, neighbour_states=states, axes=axes
            ),
            asked_times=asked_times,
        )

    def _absent(self, item_no: int, asked_times: int) -> PinpointEntry:
        """번호 구멍의 사유 — 예약 원장의 상태에서 읽는다.

        취소 사유 코드까지 노출하려면 원장에 «취소 사건의 페이로드» 창구가
        필요한데 그 자리가 계승 공개면에 없다(보고 대상) — 지어내지 않고 상태
        이름까지만 말한다.
        """
        state = self._reservations.state(item_no)
        if state not in _ABSENCE_STATES:
            # 예약 상태 어휘가 늘었는데 이 표면이 못 따라온 자리 — 조용히
            # 덮지 않고 크게 말한 뒤 원시 상태값을 그대로 싣는다(rule 13).
            logger.error(
                "draft state outside the vocabulary: %r — no absence state "
                "is assigned to that gap in the numbering",
                state,
            )
        absence_state = _ABSENCE_STATES.get(state, state)
        if state == "committed":
            logger.error(
                "structural violation — draft %d is committed but has no "
                "revision column",
                item_no,
            )
        return PinpointEntry(
            item_no=item_no,
            kind=ABSENT,
            absence_state=absence_state,
            next_tool=TOOL_RETRIEVE_NODES,
            asked_times=asked_times,
        )
