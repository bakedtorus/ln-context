"""등록의 문 — 예약을 확정으로 눕히기 전의 판정.

지키는 것: 예약이 열려 있는가와 그 확정 재료가 이 수명에 있는가 · 층 어휘와 전이
표 · 파생 상위의 실재 · 인용 대상의 실재 · 응답이 제시 집합 안인가 · 표류가 문턱
안인가 · 처분의 어휘와 자리 · 병립(보완)의 성립 조건.

★**응대 패턴이 코드를 정한다**: 같은 «예약이 열려 있지 않다»도 이미
확정된 번호면 «다른 문으로 가라»(그 번호는 이미 node다)이고, 취소·만료·불명이면
«처음부터 다시 열어라»다 — 조건이 아니라 **다음 행동**이 갈리는 자리라 코드가
갈린다.

★**히트 응답의 관계 어휘는 여기 없다**: 저장소와 무관하게 닫힌 정적 어휘라
선언이 광고하고 선언이 거절한다(:class:`~lncontextservice.surface.request_shape.Field`).
"""

from __future__ import annotations

import logging
from typing import Dict, List, Optional, Tuple

from lncontext.body.hit_response import RELATED, REPLACES
from lncontext.body.item_store import ItemStore
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.refusal import Refusal
from lncontext.body.register_request import RegisterRequest
from lncontext.body.reservation_ledger import (
    ReservationLedger,
    STATE_OPEN,
    STATE_UNKNOWN,
)
from lncontext.body.reserved_drafts import ReservedDrafts
from lncontext.body.write_checks import WriteChecks, dedup, fix_argument
from lncontext.body.write_thresholds import REGISTRATION_DRIFT_THRESHOLD
from lncontext.body.decision_fit_validation import decision_fit_refusals
from lncontext.body.decision_relevance_validation import decision_relevance_refusals
from lncontext.interface_text import (
    DRAFT_STATE_COMMITTED,
    DRAFT_STATE_DISCARDED,
    DRAFT_STATE_EXPIRED,
    DRAFT_STATE_OPEN,
    DRAFT_STATE_UNKNOWN,
    EXPECTED_NON_ROOT,
    ROOT_NODE_NO,
    TOOL_COMMIT_DRAFT,
    TOOL_MODIFY_AND_COMMIT_DRAFT,
    TOOL_MODIFY_AND_COMMIT_DRAFT_AS_VERDICT,
    TOOL_SUPERSEDE_NODE_BY_NEWER_LEAF,
)

logger = logging.getLogger(__name__)

# 인자 이름 — 거절이 가리키는 «고칠 자리».
DRAFT_ARGUMENT = "draft_no"
STAGE_TAG_ARGUMENT = "stage_name"
PARENT_ARGUMENT = "parent_no"
CITED_ARGUMENT = "cited_nos"
RELATION_ARGUMENT = "relation_tag_by_no"
COMPLEMENT_ARGUMENT = "sibling_complement_nos"
VERDICT_ARGUMENT = "verdict_tag"

# 원장의 상태 낱말 → 응답이 싣는 초안 상태 토큰. 원장은 «취소»를 ``cancelled``
# 로 적고 인터페이스는 문의 이름(``discard_draft``)을 따라 ``discarded`` 로
# 말한다 — 저장의 낱말과 인터페이스의 낱말은 다른 축이다.
_DRAFT_STATES: Dict[str, str] = {
    STATE_UNKNOWN: DRAFT_STATE_UNKNOWN,
    "committed": DRAFT_STATE_COMMITTED,
    "cancelled": DRAFT_STATE_DISCARDED,
    "expired": DRAFT_STATE_EXPIRED,
}

SUPERSEDE_TOOL = TOOL_SUPERSEDE_NODE_BY_NEWER_LEAF
MODIFY_AND_COMMIT_TOOL = TOOL_MODIFY_AND_COMMIT_DRAFT
MODIFY_AND_COMMIT_AS_VERDICT_TOOL = TOOL_MODIFY_AND_COMMIT_DRAFT_AS_VERDICT
COMMIT_TOOL = TOOL_COMMIT_DRAFT


def draft_state_of(state: str) -> str:
    """원장 상태 하나를 인터페이스의 초안 상태 토큰으로."""
    return _DRAFT_STATES.get(state, DRAFT_STATE_UNKNOWN)


def draft_not_open_refusal(draft_no: int, state: str) -> Refusal:
    """열려 있지 않은 예약 — **응대가 상태에 따라 갈린다**.

    이미 확정된 번호는 초안이 아니라 **node**라 다시 열 것이 없다: 그 자리를
    물리려면 대체의 문으로 간다. 나머지 셋(불명·취소됨·만료됨)은 그 번호로는
    아무것도 못 하므로 새 초안을 연다.
    """
    draft_state = draft_state_of(state)
    if draft_state == DRAFT_STATE_COMMITTED:
        return Refusal(
            case="draft_committed",
            values={
                "tool": SUPERSEDE_TOOL,
                "arguments": {"node_no": draft_no},
                "draft_no": draft_no,
                "draft_state": draft_state,
            },
        )
    return Refusal(
        case="draft_not_open",
        values={"draft_no": draft_no, "draft_state": draft_state},
    )


class RegistrationValidation:
    """등록 검증 — 판정만 한다."""

    def __init__(
        self,
        checks: WriteChecks,
        process_definition: ProcessDefinition,
        item_store: ItemStore,
        reservation_ledger: ReservationLedger,
        reserved_drafts: ReservedDrafts,
    ) -> None:
        self._checks = checks
        self._process = process_definition
        self._items = item_store
        self._ledger = reservation_ledger
        # 확정 재료의 자리 — 저장된 사실이 아니라 이 서버 수명의 메모리다.
        # 검증이 이걸 보는 자리는 둘뿐이다: as_reserved의 재료 유무와 표류의
        # 기준 본문.
        self._drafts = reserved_drafts

    def validate_registration(
        self, request: RegisterRequest
    ) -> Tuple[Refusal, ...]:
        """등록 검증 — 전수 수집.

        ★**«예약본 그대로 확정»은 전수 수집의 예외 둘을 만든다**: 그 요청은 확정
        내용을 예약 쪽에 두고 오므로, 그 재료에 닿지 못하면 **판정할 것 자체가
        없다**. 못 닿는 사유가 둘이라 응대도 둘이다 — 예약이 열려 있지 않거나,
        예약은 살아 있는데 본문을 든 프로세스가 다른 프로세스(또는 재기동 전의
        나)이거나.
        """
        refusals: List[Refusal] = []
        state = self._ledger.state(request.reservation_no)
        if state != STATE_OPEN:
            refusals.append(
                draft_not_open_refusal(request.reservation_no, state)
            )
            if request.as_reserved:
                logger.debug(
                    "registration check — draft %d · state %s · commit as "
                    "drafted, so only the state is reported (the other "
                    "checks have no material)",
                    request.reservation_no,
                    state,
                )
                return tuple(refusals)
        if (
            request.as_reserved
            and self._drafts.of(request.reservation_no) is None
        ):
            # 여기 닿았다는 것은 예약이 **열려 있다**는 뜻이다 — 없는 것은 이
            # 프로세스의 초안뿐이라 상태 거절과 같은 말을 하면 거짓이 된다.
            return (self._draft_body_absent_refusal(request),)
        stage = self._checks.stage_tag_refusal(
            STAGE_TAG_ARGUMENT, request.stage_tag
        )
        if stage is not None:
            refusals.append(stage)
        parent_no, parent_refusals = self._registration_parent(request)
        refusals.extend(parent_refusals)
        if parent_no is not None:
            # 종속: 부모가 확정돼야 전이를 묻는다.
            transition = self._checks.transition_refusal(
                parent_no, request.stage_tag, STAGE_TAG_ARGUMENT
            )
            if transition is not None:
                refusals.append(transition)
            elif stage is None and self._declared_replacement(request) is None:
                # 자식 상한 — 초안 뒤에 형제가 더해졌을 수 있어 확정 때
                # 다시 본다. 이 초안은 아직 자식이 아니다. 밝힌 대체는 자식 수를 늘리지
                # 않으므로 지나치고(그 판정은 RegisterOp가 한다), 밝히지 않았어도 이 확정이
                # 가벼운 길로 물리는 node는 셈에서 뺀다.
                # 초안이 데려갈 자식은 확정 뒤 이 부모의 자식이 아니므로 셈에서 뺀다.
                adopted = self._ledger.declared_adoption(request.reservation_no) or {}
                cap = self._checks.child_cap_refusal(
                    parent_no,
                    request.stage_tag,
                    PARENT_ARGUMENT,
                    moving_no=request.supersedes_own_recent_no,
                    excluded_nos=frozenset(adopted),
                )
                if cap is not None:
                    refusals.append(cap)
        refusals.extend(self._citation_refusals(request))
        if state == STATE_OPEN:
            # 종속: 제시 집합은 열린 예약의 사실이다. 예약이 없거나 닫혔으면
            # «본 적 없는 번호»가 아니라 «예약이 없음»이 병이다.
            refusals.extend(self._presented_refusals(request))
            # 리뷰어 초안의 상류 concept 적합 답 — 판정은 잎 모듈이 진다.
            upstream = self._ledger.upstream_concepts(request.reservation_no)
            refusals.extend(decision_fit_refusals(
                upstream, request.decision_fits, request.disposition is not None, request.reservation_no,
            ))
            # 열린 reflection 의 결정 관련도 — 판정은 잎 모듈이 진다.
            refusals.extend(decision_relevance_refusals(
                upstream, request.decision_relevance_tag, request.relevance_decision_no,
                request.disposition is not None, request.reservation_no,
            ))
            refusals.extend(self._drift_refusals(request))
        refusals.extend(self._disposition_refusals(request))
        refusals.extend(self._complement_refusals(request, parent_no))
        logger.debug(
            "registration check — draft %d · state %s · violations %s",
            request.reservation_no,
            state,
            [one.code for one in refusals],
        )
        return tuple(refusals)

    def _declared_replacement(self, request: RegisterRequest) -> Optional[int]:
        """초안이 밝힌 대체 node — 예약 장부의 opened 페이로드가 답한다."""
        return self._ledger.declared_replacement(request.reservation_no)

    @staticmethod
    def _draft_body_absent_refusal(request: RegisterRequest) -> Refusal:
        """열린 예약인데 초안 본문이 이 수명에 없다 — **내용을 실어 다른 문으로**.

        확정 재료는 저장되는 사실이 아니라 **여는 프로세스의 메모리**다. 그래서
        서버가 다시 뜨거나 형제 프로세스가 연 예약이면 이 자리가 빈다. 예약은
        살아 있으므로 다시 열 것이 아니라, 내용을 함께 보내는 문으로 간다.

        그 문은 요청이 온 문의 짝이다 — verdict 문에서 왔으면 verdict를 다는 짝으로 보내야
        응답만 따라도 chain이 닫힌다. 판정의 재료는 verdict 불가 stage 거절과 같은 요청 칸(처분)이다.
        """
        return Refusal(
            case="draft_body_absent",
            values={
                "tool": (
                    MODIFY_AND_COMMIT_AS_VERDICT_TOOL
                    if request.disposition is not None
                    else MODIFY_AND_COMMIT_TOOL
                ),
                "arguments": {"draft_no": request.reservation_no},
                "draft_no": request.reservation_no,
                "draft_state": DRAFT_STATE_OPEN,
            },
        )

    def _registration_parent(
        self, request: RegisterRequest
    ) -> Tuple[Optional[int], Tuple[Refusal, ...]]:
        """파생 상위의 실재·현행 — 돌려주는 번호는 «이 항목이 설 부모»다."""
        absence = self._checks.parent_absence_refusal(
            request.derivation_ref, PARENT_ARGUMENT
        )
        if absence is not None:
            return None, (absence,)
        return request.derivation_ref, ()

    def _citation_refusals(
        self, request: RegisterRequest
    ) -> Tuple[Refusal, ...]:
        """인용 대상 실재.

        «관련» 응답으로 눕는 인용도 같은 문을 지난다. 삭제된 항목을 새로
        인용하는 것은 금지되지 않았으므로(끝점 표식이 그 사실을 나른다) 여기서
        막지 않고, 존재하지 않는 번호만 막는다.
        """
        refusals: List[Refusal] = []
        for target in dedup(
            request.citation_targets() + request.responded(RELATED)
            + request.responded(REPLACES)
        ):
            if self._items.head(target) is None:
                refusals.append(
                    self._checks.absence_refusal(target, CITED_ARGUMENT)
                    or fix_argument("cited_never_issued", CITED_ARGUMENT, node_no=target, expected="an issued node number")
                )
        return tuple(refusals)

    def _presented_refusals(
        self, request: RegisterRequest
    ) -> Tuple[Refusal, ...]:
        """히트 응답 ⊆ 제시 집합 — 본 적 없는 번호에 답할 수 없다.

        보인 번호에 모두 답하라는 요구는 없다(설계가 설계의 전수 관계 답을 끝냈다) — 확정
        문은 히트 응답을 받지 않으므로 표면에서 오는 요청은 언제나 비어 있다.
        """
        presented = self._ledger.presented_numbers(request.reservation_no)
        unseen = tuple(
            sorted(
                item_no
                for item_no in request.hit_responses
                if item_no not in presented
            )
        )
        refusals: List[Refusal] = []
        if unseen:
            refusals.append(
                fix_argument(
                    "relation_answer_unseen",
                    RELATION_ARGUMENT,
                    expected=sorted(presented),
                    actual=list(unseen),
                )
            )
        # 대면 replaces 답으로 물리는 길은 걷혔다 — 그 답을 받아 조용히 인용으로만
        # 눕히지 않는다. 대체는 replaces_no+replacement_reason_no나 supersedes_own_recent_no가 진다.
        replaced = request.responded(REPLACES)
        if replaced:
            logger.warning("commit refused — draft %d answers replaces for %s; that path is retired",
                           request.reservation_no, list(replaced))
            refusals.append(fix_argument("replaces_answer_retired", RELATION_ARGUMENT,
                                         expected="replaces_no with replacement_reason_no, or "
                                                  "supersedes_own_recent_no", actual=list(replaced)))
        return tuple(refusals)

    def _drift_refusals(
        self, request: RegisterRequest
    ) -> Tuple[Refusal, ...]:
        """등록 표류 — **벌이 아니라 한 바퀴 더 도는 문이다**.

        대면을 읽고 다듬는 것은 정상 흐름이므로 예약은 살려 두고, 확정 내용으로
        재대면한 결과를 거절에 동반한다(그 재대면은 op의 몫 — 여기는 판정만).
        같은 호출을 그대로 다시 부르면 지나므로 응대는 ``RETRY_SAME`` 이다:
        op이 거절과 함께 제출 본문을 새 기준으로 앉힌다.

        ★**기준 본문의 출처는 초안 장부다** — 원장이 아니다. 초안이 없으면
        «표류가 0이다»도 «문턱을 넘었다»도 말할 수 없다: 잴 기준이 없는 것이라
        문턱 초과와 같은 응대로 답한다(재대면 동반·예약 생존).
        """
        if not self._process.stage_confronts(request.stage_tag):
            return ()
        draft = self._drafts.of(request.reservation_no)
        if draft is None:
            return (
                Refusal(
                    case="draft_body_absent_retry",
                    values={"draft_no": request.reservation_no},
                ),
            )
        if draft.body == request.body:
            return ()  # 바이트 동일 = 표류 0(계량 불요).
        if request.drift is None or request.drift <= (
            REGISTRATION_DRIFT_THRESHOLD
        ):
            # 계량이 없는 자리는 표면이 본문 동일을 이미 걸렀을 때뿐이다 —
            # 배선 사고이지 사용자 입력의 병이 아니라 거절할 것이 없다.
            return ()
        return (
            Refusal(
                case="drift_over_threshold",
                values={
                    "draft_no": request.reservation_no,
                    "drift": round(request.drift, 3),
                    "threshold": REGISTRATION_DRIFT_THRESHOLD,
                },
            ),
        )

    def _disposition_refusals(
        self, request: RegisterRequest
    ) -> Tuple[Refusal, ...]:
        """처분의 어휘·태그 정합·매듭의 파생 대상.

        처분 없는 반성 계열 항목은 **정상**이다 — 시험 기록이고, 닫지 않는다.
        """
        if request.disposition is None:
            return ()
        refusals: List[Refusal] = []
        # 새 판은 **쓰기 어휘**만 받는다 — 옛 changed 는 저장 어휘에만
        # 남아 읽기·복원·병합을 지난다.
        vocabulary = self._process.disposition_write_vocabulary()
        if request.disposition not in vocabulary:
            refusals.append(
                fix_argument(
                    "verdict_tag_outside_vocabulary",
                    VERDICT_ARGUMENT,
                    expected=list(vocabulary),
                    actual=request.disposition,
                )
            )
        if self._process.is_known(
            request.stage_tag
        ) and not self._process.allows_disposition(request.stage_tag):
            # 응대는 «판정 없는 짝 문으로 가라»다 — 인자를 고치는 일이 아니라
            # 부를 문이 갈린다(그 층에는 처분 칸이 아예 없다).
            refusals.append(
                Refusal(
                    case="stage_cannot_carry_verdict",
                    values={
                        "tool": (
                            COMMIT_TOOL
                            if request.as_reserved
                            else MODIFY_AND_COMMIT_TOOL
                        ),
                        "arguments": {
                            "draft_no": request.reservation_no
                        },
                        "stage_tag": request.stage_tag,
                        "expected": list(self._process.disposition_tags()),
                    },
                )
            )
        # 매듭은 제 조상 사슬을 덮으므로 루트 바로 아래에서는 닫을 것이 없다.
        if request.derivation_ref == ROOT_NODE_NO:
            refusals.append(
                fix_argument(
                    "verdict_parent_is_root",
                    PARENT_ARGUMENT,
                    expected=EXPECTED_NON_ROOT,
                    actual=ROOT_NODE_NO,
                )
            )
        return tuple(refusals)

    def _complement_refusals(
        self, request: RegisterRequest, parent_no: Optional[int]
    ) -> Tuple[Refusal, ...]:
        """병립(보완)의 성립 조건 — 같은 층 태그 ∧ 같은 현재 부모.

        ★**대면에 뜬 형제든 손으로 지목한 형제든 같은 문을 지난다**: 보완 응답과
        명시 병립 지정은 같은 간선을 눕히므로 조건이 갈리면 «어느 길로 왔는가»가
        관계의 성립을 정하게 된다.
        """
        refusals: List[Refusal] = []
        for target in request.complement_targets():
            refusal = self._checks.parallel_target_refusal(
                target,
                request.stage_tag,
                parent_no,
                COMPLEMENT_ARGUMENT,
            )
            if refusal is not None:
                refusals.append(refusal)
        return tuple(refusals)
