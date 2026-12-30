"""일의 판단 원장을 쓰는 op 넷.

덮임 신고 · 우선순위 · 먼저 할 것(걸기·풀기) · 처분. 모두 다른 쓰기 폼처럼
``BEGIN IMMEDIATE`` 안의 **한 트랜잭션**이다: 검증 → 사건 → (처분만) 파생 상태 표의 그
사슬 되세우기 → commit. 어느 자리에서든 실패하면 전부 되돌아간다.

★**처분만 상태 표에 닿는다**: 처분은 작업 축 node를 자기 번호로 닫으므로 그 node부터
조상 사슬을 같은 트랜잭션에서 되세운다. 덮임·우선순위·먼저 할 것은 tree_state 행에 들지
않는다(판단과 파생 상태를 한 칸에 겹치지 않는다). 그래도 워터마크는 그대로
맞다 — 워터마크의 눈금은 상태를 바꾸는 사건 열만 센다.

★**재호출은 무변경 성공이다**: 같은 덮임 신고가 이미 그 부모의 마지막 신고면, 같은 쌍이
이미 걸려 있는데 또 걸면, 걸려 있지 않은 쌍을 풀면, 같은 처분이 이미 섰으면 아무것도
안 쓰고 성공하며 결과의 ``changed`` 가 거짓이다.

이 op들은 문 이름을 모른다 — 문이 *surface* 로 제 이름을 넘긴다. 영수증과
거절의 «어느 문»은 그 이름이 진다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import List, Optional, Sequence, Set, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.disposition_conditions import (
    DispositionConditions,
    standing_disposition,
)
from lncontext.body.refusal import Refusal
from lncontext.body.request_form import FormRequest
from lncontext.body.work_computation import active_deferral_edges
from lncontext.body.work_ledger_validation import (
    WorkLedgerValidation,
    is_same_disposition,
)
from lncontext.body.work_material import read_work_material
from lncontext.body.write_checks import fix_argument
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import (
    DECISION_RELEVANCE_UNMET,
    DEFERRAL_ADD,
    DEFERRAL_REMOVE,
    PRIORITY_LATER,
    REASON_NODE_NOT_CURRENT,
    WORK_DISPOSITION_LEGACY,
    WORK_DISPOSITION_TAKEOVER,
)
from lncontext.store.durable_context import DurableContext

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WorkLedgerOutcome:
    """원장 쓰기 하나의 결과 — 무엇에 대해·이번에 눕혔는가·눕힌 순번들."""

    node_no: int
    changed: bool
    seqs: Tuple[int, ...] = ()
    # 덮임 신고만 — 덮인 쪽(신고 주체의 지금 부모).
    covered_no: Optional[int] = None
    # 처분만 — 처분 뒤 그 node의 닫힘 근거.
    close_basis: Optional[str] = None
    # 먼저 할 것만 — 이번에 걸거나 푼 first 번호들.
    first_nos: Tuple[int, ...] = ()


class _WorkLedgerOp:
    """op 넷의 공통 몸 — 폼 열기·검증 실패의 거절·되돌리기."""

    def __init__(
        self, surface: str, now: float, *, receipt: Optional[FormRequest] = None
    ) -> None:
        self._surface = surface
        self._now = now
        self._receipt = receipt

    def is_mutation(self) -> bool:
        return True

    def apply(self, ctx: DurableContext) -> WorkLedgerOutcome:
        body_ctx = BodyContext.of(ctx)
        form = body_ctx.request_form(self._receipt, self._surface)
        try:
            outcome = self._write(body_ctx)
            form.commit(node_nos=())
            return outcome
        except WriteRejection as error:
            form.refuse(error)
            raise
        except BaseException:
            body_ctx.rollback()
            raise

    def _validation(self, body_ctx: BodyContext) -> WorkLedgerValidation:
        return WorkLedgerValidation(
            body_ctx.process_definition(), body_ctx.projection()
        )

    def _refuse_if(self, faults: Sequence[Refusal]) -> None:
        if faults:
            raise WriteRejection(self._surface, tuple(faults))

    def _write(self, body_ctx: BodyContext) -> WorkLedgerOutcome:
        raise NotImplementedError


class ClaimCoverageOp(_WorkLedgerOp):
    """*claimant_no* 가 자기 지금 부모를 덮었다는 신고 하나."""

    def __init__(
        self,
        surface: str,
        claimant_no: int,
        scope_tag: str,
        remaining_nos: Sequence[int],
        now: float,
        *,
        receipt: Optional[FormRequest] = None,
    ) -> None:
        super().__init__(surface, now, receipt=receipt)
        self._claimant = claimant_no
        self._scope = scope_tag
        self._remaining = tuple(remaining_nos)

    def _write(self, body_ctx: BodyContext) -> WorkLedgerOutcome:
        self._refuse_if(
            self._validation(body_ctx).validate_coverage_claim(
                self._claimant, self._scope, self._remaining
            )
        )
        covered = body_ctx.projection().current_parent_of(self._claimant)
        assert covered is not None  # 현행 작업 축 node는 부모가 있다(검증이 걸렀다).
        ledgers = body_ctx.work_ledgers()
        last = [one for one in ledgers.coverage_claims() if one.covered_no == covered]
        if last and (
            last[-1].claimant_no,
            last[-1].scope_tag,
            last[-1].remaining_nos,
        ) == (self._claimant, self._scope, self._remaining):
            logger.debug(
                "coverage claim — %d already is the last claim on %d (no change)",
                self._claimant,
                covered,
            )
            return WorkLedgerOutcome(self._claimant, False, covered_no=covered)
        seq = ledgers.append_coverage_claim(
            covered, self._claimant, self._scope, self._remaining, self._now
        )
        logger.info(
            "coverage claim — node %d covers %d (%s · remaining %s)",
            self._claimant,
            covered,
            self._scope,
            self._remaining,
        )
        return WorkLedgerOutcome(self._claimant, True, (seq,), covered_no=covered)


class SetPriorityOp(_WorkLedgerOp):
    """node 하나에 우선순위를 건다 — 지금 값과 같아도 사건은 눕는다(마지막 사건이 값이다)."""

    def __init__(
        self,
        surface: str,
        node_no: int,
        priority_tag: str,
        now: float,
        *,
        receipt: Optional[FormRequest] = None,
    ) -> None:
        super().__init__(surface, now, receipt=receipt)
        self._node = node_no
        self._priority = priority_tag
        # later 를 건 node 가 «결정이 빠지거나 어긋났다»고 적힌 reflection 이면 그 결정 — 문이 고지로 싣는다.
        self.deferred_unmet = False
        self.deferred_unmet_decision_no: Optional[int] = None

    def _write(self, body_ctx: BodyContext) -> WorkLedgerOutcome:
        self._refuse_if(
            self._validation(body_ctx).validate_priority(self._node, self._priority)
        )
        if self._priority == PRIORITY_LATER:
            relevance = body_ctx.reservations().decision_relevance_of(self._node)
            if relevance is not None and relevance[0] == DECISION_RELEVANCE_UNMET:
                self.deferred_unmet = True
                self.deferred_unmet_decision_no = relevance[1]
                logger.warning(
                    "node %d says decision %s is missing or departed from, and it was set later — deferring a "
                    "decision is the person's", self._node, relevance[1],
                )
        seq = body_ctx.work_ledgers().append_priority(self._node, self._priority, self._now)
        # A later set on an open reflection takes it out of its parent's closing, so the chain above it
        # is folded again in this transaction.
        body_ctx.tree_state().refresh_chains([self._node])
        logger.info("priority — node %d is now %s", self._node, self._priority)
        return WorkLedgerOutcome(self._node, True, (seq,))


class DeferralOp(_WorkLedgerOp):
    """*waiting_no* 를 *first_nos* 가 끝난 뒤로 미룬다(add) ⊥ 그 미룸을 푼다(remove)."""

    def __init__(
        self,
        surface: str,
        waiting_no: int,
        first_nos: Sequence[int],
        action_tag: str,
        now: float,
        *,
        receipt: Optional[FormRequest] = None,
    ) -> None:
        super().__init__(surface, now, receipt=receipt)
        if action_tag not in (DEFERRAL_ADD, DEFERRAL_REMOVE):
            raise ValueError(f"deferral action outside the vocabulary: {action_tag!r}")
        self._waiting = waiting_no
        self._firsts = tuple(dict.fromkeys(first_nos))
        self._action = action_tag

    def _write(self, body_ctx: BodyContext) -> WorkLedgerOutcome:
        validation = self._validation(body_ctx)
        material = read_work_material(
            body_ctx.process_definition(),
            body_ctx.items(),
            body_ctx.edges(),
            body_ctx.tree_state(),
            body_ctx.work_ledgers(),
        )
        edges: Set[Tuple[int, int]] = set(
            active_deferral_edges(material.ledgers.deferrals, material.nodes)
        )
        faults: List[Refusal] = []
        pending: List[int] = []
        for first in self._firsts:
            pair = (self._waiting, first)
            if self._action == DEFERRAL_ADD:
                found = validation.validate_deferral_add(
                    self._waiting, first, edges, material.nodes
                )
                if not found and pair not in edges:
                    edges.add(pair)  # 같은 호출의 다음 first가 이 간선을 본다.
                    pending.append(first)
            else:
                found = validation.validate_deferral_remove(self._waiting, first)
                if not found and pair in edges:
                    pending.append(first)
            faults.extend(found)
        self._refuse_if(faults)
        ledgers = body_ctx.work_ledgers()
        seqs = tuple(
            ledgers.append_deferral(self._waiting, first, self._action, self._now)
            for first in pending
        )
        if seqs:
            logger.info(
                "deferral — node %d %s %s",
                self._waiting,
                "waits for" if self._action == DEFERRAL_ADD else "no longer waits for",
                pending,
            )
        return WorkLedgerOutcome(
            self._waiting, bool(seqs), seqs, first_nos=tuple(pending)
        )


class DisposeNodeOp(_WorkLedgerOp):
    """처분 하나(legacy ⊥ takeover) — 그 node부터 조상 사슬을 같은 트랜잭션에서 되세운다.

    세대·열림·인용 같은 처분의 조건은 설계의 문이 이 op 앞에서 진다. 이 op는
    처분의 형태와 «한 node에 하나»만 본다.
    """

    def __init__(
        self,
        surface: str,
        node_no: int,
        disposition_tag: str,
        reason_text: Optional[str],
        successor_no: Optional[int],
        now: float,
        *,
        receipt: Optional[FormRequest] = None,
    ) -> None:
        super().__init__(surface, now, receipt=receipt)
        self._node = node_no
        self._tag = disposition_tag
        self._reason = reason_text
        self._successor = successor_no

    def _write(self, body_ctx: BodyContext) -> WorkLedgerOutcome:
        ledgers = body_ctx.work_ledgers()
        existing = standing_disposition(body_ctx, self._node, self._successor)
        self._refuse_if(
            self._validation(body_ctx).validate_disposition(
                self._node, self._tag, self._reason, self._successor, existing
            )
        )
        projection = body_ctx.projection()
        if existing is not None and is_same_disposition(
            existing, self._tag, self._successor
        ):
            return WorkLedgerOutcome(
                self._node, False, close_basis=projection.close_basis_of(self._node)
            )
        seq = ledgers.append_disposition(
            self._node, self._tag, self._reason, self._successor, self._now
        )
        body_ctx.tree_state().refresh_chains([self._node])
        logger.info(
            "work disposition — node %d · %s · successor %s",
            self._node,
            self._tag,
            self._successor,
        )
        return WorkLedgerOutcome(
            self._node,
            True,
            (seq,),
            close_basis=projection.close_basis_of(self._node),
        )


class _ConditionedDispositionOp(_WorkLedgerOp):
    """처분 문 둘의 공통 몸 — 같은 처분이면 무변경, 다른 처분이면 거절, 아니면 조건 판정 뒤 처분.

    처분이 이미 있는지가 조건보다 먼저다: 처분된 node의 재호출은 «대기가
    없다»가 아니라 «이미 그 처분이 섰다»로 답해야 한다.
    """

    def __init__(
        self,
        surface: str,
        node_no: int,
        disposition_tag: str,
        reason_text: Optional[str],
        successor_no: Optional[int],
        now: float,
        *,
        receipt: Optional[FormRequest] = None,
        argument: str = "node_no",
    ) -> None:
        super().__init__(surface, now, receipt=receipt)
        self._node = node_no
        self._tag = disposition_tag
        self._reason = reason_text
        self._successor = successor_no
        self._argument = argument

    def _write(self, body_ctx: BodyContext) -> WorkLedgerOutcome:
        ledgers = body_ctx.work_ledgers()
        projection = body_ctx.projection()
        existing = standing_disposition(body_ctx, self._node, self._successor)
        if existing is not None:
            if is_same_disposition(existing, self._tag, self._successor):
                logger.debug(
                    "work disposition — node %d already carries %s (no change)",
                    self._node, self._tag,
                )
                return WorkLedgerOutcome(
                    self._node, False, close_basis=projection.close_basis_of(self._node)
                )
            self._refuse_if(
                self._validation(body_ctx).validate_disposition(
                    self._node, self._tag, self._reason, self._successor, existing
                )
            )
        self._refuse_if(self._conditions(body_ctx, DispositionConditions(body_ctx)))
        seq = ledgers.append_disposition(
            self._node, self._tag, self._reason, self._successor, self._now
        )
        body_ctx.tree_state().refresh_chains([self._node])
        logger.info(
            "work disposition — node %d · %s · successor %s",
            self._node, self._tag, self._successor,
        )
        return WorkLedgerOutcome(
            self._node, True, (seq,), close_basis=projection.close_basis_of(self._node)
        )

    def _conditions(
        self, body_ctx: BodyContext, conditions: DispositionConditions
    ) -> Sequence[Refusal]:
        raise NotImplementedError


class LegacyCloseOp(_ConditionedDispositionOp):
    """legacy 세대 안의 열린 작업 축 node 하나를 사유와 함께 닫는다."""

    def __init__(
        self, surface: str, node_no: int, reason_text: str, now: float,
        *, receipt: Optional[FormRequest] = None,
    ) -> None:
        super().__init__(
            surface, node_no, WORK_DISPOSITION_LEGACY, reason_text, None, now,
            receipt=receipt,
        )

    def _conditions(
        self, body_ctx: BodyContext, conditions: DispositionConditions
    ) -> Sequence[Refusal]:
        return conditions.legacy_close_refusals(self._node, self._reason)


class TakeoverMarkOp(_ConditionedDispositionOp):
    """이미 누운 인용에 이어받기를 단다 — *successor_no* 가 인용한 *target_no* 를 이어받는다."""

    def __init__(
        self, surface: str, successor_no: int, target_no: int, now: float,
        *, receipt: Optional[FormRequest] = None,
    ) -> None:
        super().__init__(
            surface, target_no, WORK_DISPOSITION_TAKEOVER, None, successor_no, now,
            receipt=receipt, argument="cited_no",
        )

    def _conditions(
        self, body_ctx: BodyContext, conditions: DispositionConditions
    ) -> Sequence[Refusal]:
        successor = self._successor
        assert successor is not None
        projection = body_ctx.projection()
        if projection.current_of(successor) is None or projection.successor_of(successor) is not None:
            return (fix_argument("node_not_current", "node_no", reason_tag=REASON_NODE_NOT_CURRENT, node_no=successor, expected="a current node"),)
        cites = any(
            edge.to_no == self._node for edge in body_ctx.edges().citations_from(successor)
        )
        return conditions.takeover_refusals(
            successor,
            projection.stage_tag_of(successor),
            projection.current_parent_of(successor),
            self._node,
            cites,
            "cited_no",
        )

