"""ReviewFrontier — 검토자가 보는 **상위 접점**과 받는 **결정**.

검토자는 개별 항목이 아니라 묶음을 본다. 내주는 것은 관련성이 발견된 가장 얕은
접점부터: 묶음 ID·원본 상위·후보 대상·구성원 수와 층 분포·경계 간선·유사도
요약. 받는 것은 넷 중 하나 — 대상 상위 아래 새 가지로 추가(``add_under``) · 증명된
동일 이력 재사용(``reuse_identical``) · 한정된 자식 묶음으로 분할(``split``) ·
보류(``defer``) — 근거와 함께.

예산은 **영속 집계**다(:class:`~lncontext.recovery.merge_plan.ReviewBudget`): 검토한
묶음 수 B · 분할 깊이 D · 한 번의 분할 폭 F · 공급한 증거 본문량 T. 재호출·페이지·
에이전트 교체·재계획 어느 것도 이 수를 되돌리지 않고, 자동 증액도 없다. 소진은
«검토 완료»가 아니라 미해결 묶음 수와 사유가 있는 보류다.

결정의 검증은 여기서 한다 — 계획기가 결정을 받아 재분류하기 **전에**: 대상 부모의
실재·층 전이·해결된 하위를 가진 묶음의 재배치 금지·동일 이력이 증명되지 않은 재사용
거절·구성원 가운데 대상과 이력이 같은 항목이 섞인 추가 거절(그때는 분할이 길이다).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import Any, Dict, List, Optional, Sequence, Tuple

from lncontext.body.child_cap import SAME_STAGE_CHILDREN_MAX, cap_exempt_stages
from lncontext.recovery.identity import identical_members
from lncontext.recovery.merge_plan import (
    CLASS_IDENTICAL,
    DECISION_ADD_UNDER,
    DECISION_REUSE_IDENTICAL,
    DECISION_SPLIT,
    DECISIONS,
    Bundle,
    Decision,
    MergePlan,
    ReviewBudget,
)
from lncontext.recovery.policy import RecoveryPolicy
from lncontext.recovery.scope_closure import ScopeClosure
from lncontext.recovery.source_snapshot import SourceSnapshot
from lncontext.recovery.target_snapshot import TargetSnapshot

logger = logging.getLogger(__name__)

# 결정 거절의 사유 — 표면이 거절 코드로 옮긴다.
REFUSE_UNKNOWN_BUNDLE = "unknown_bundle"
REFUSE_PLAN_VERSION = "plan_version_mismatch"
REFUSE_NOT_REVIEWABLE = "bundle_not_under_review"
REFUSE_DECISION_UNKNOWN = "decision_unknown"
REFUSE_PARENT_REQUIRED = "target_parent_required"
REFUSE_PARENT_ABSENT = "target_parent_absent"
REFUSE_STAGE_TRANSITION = "stage_transition_invalid"
REFUSE_SUBTREE_HAS_VERDICT = "subtree_has_verdict"
REFUSE_NOT_IDENTICAL = "identity_not_proven"
REFUSE_MEMBER_IDENTICAL = "members_identical_to_target"
REFUSE_SPLIT_WIDTH = "split_width_exceeded"
REFUSE_SPLIT_DEPTH = "split_depth_exceeded"
REFUSE_SPLIT_LEAF = "split_of_single_node"
REFUSE_BUDGET = "review_budget_exhausted"
REFUSE_REASON_REQUIRED = "reason_required"
# 병합 적용과 같은 이름 — 그 부모가 이 계획으로 같은 stage 자식의 상한을 넘는다.
REFUSE_CHILD_CAP = "children_at_cap"


class DecisionRefused(Exception):
    """결정 하나를 받지 않는다 — 사유와 값."""

    def __init__(self, reason: str, values: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.values = dict(values or {})


@dataclass(frozen=True)
class DecisionOutcome:
    """결정을 받은 결과 — 반영됐나(같은 판의 재제출이면 거짓), 예산 소비."""

    bundle_id: str
    applied: bool
    budget: ReviewBudget


class ReviewFrontier:
    """계획 하나 위의 검토 창구 — 접점 제시와 결정 접수."""

    def __init__(
        self,
        plan: MergePlan,
        budget: ReviewBudget,
        snapshot: SourceSnapshot,
        closure: ScopeClosure,
        target: TargetSnapshot,
    ) -> None:
        self._plan = plan
        self._budget = budget
        self._snapshot = snapshot
        self._closure = closure
        self._target = target
        self._policy: RecoveryPolicy = plan.policy

    # ------------------------------------------------------------ 제시

    def exhausted(self) -> bool:
        return self._budget.bundles_reviewed >= self._policy.review_bundles_max

    def frontier(self, limit: int) -> Tuple[Bundle, ...]:
        """결정을 기다리는 묶음들 — 얕은 접점부터 *limit* 개."""
        return self._plan.review_pending()[: max(0, limit)]

    def evidence_of(self, bundle: Bundle, remaining_chars: int) -> Tuple[Dict[str, Any], int]:
        """묶음 하나의 증거 — 상위의 요지·본문과 후보 대상의 요지. 예산 안에서만 본문."""
        top = self._snapshot.current_of(bundle.top_no)
        evidence: Dict[str, Any] = {
            "top_summary_text": "" if top is None else top.gist,
            "top_stage_tag": None if top is None else self._plan.spoken(top.stage_tag),
            "candidates": [],
            "body_state": "omitted",
        }
        spent = 0
        if top is not None and remaining_chars > 0:
            body = top.body[:remaining_chars]
            evidence["top_body_text"] = body
            evidence["body_state"] = "whole" if len(body) == len(top.body) else "prefix"
            spent += len(body)
        for entry in bundle.similarity.get("candidates", []):
            target_no, score = int(entry[0]), float(entry[1])
            node = self._target.node(target_no)
            evidence["candidates"].append(
                {
                    "node_no": target_no,
                    "score": score,
                    "summary_text": "" if node is None else node.gist,
                    "stage_tag": None if node is None else node.stage_tag,
                }
            )
        return evidence, spent

    def charge_evidence(self, chars: int) -> None:
        self._budget.evidence_chars += max(0, chars)

    def remaining_evidence_chars(self) -> int:
        return max(0, self._policy.evidence_chars_max - self._budget.evidence_chars)

    # ------------------------------------------------------------ 결정

    def decide(
        self,
        bundle_id: str,
        plan_version: int,
        decision_tag: str,
        reason_text: str,
        target_parent_no: Optional[int],
        evidence_nos: Sequence[int],
    ) -> DecisionOutcome:
        # 같은 판·같은 묶음의 재제출은 한 번만 반영된다 — 그 판이
        # 이미 지나갔어도 «이미 받았다»가 답이지 «모르는 묶음»이 아니다.
        key = f"{plan_version}:{bundle_id}"
        if key in self._budget.decided:
            logger.info("recovery decision repeated for %s — not counted again", key)
            return DecisionOutcome(bundle_id, False, self._budget)
        bundle = self._plan.bundle(bundle_id)
        if bundle is None:
            raise DecisionRefused(REFUSE_UNKNOWN_BUNDLE, {"bundle_id": bundle_id})
        if plan_version != self._plan.plan_version:
            raise DecisionRefused(
                REFUSE_PLAN_VERSION,
                {"expected": self._plan.plan_version, "actual": plan_version},
            )
        if decision_tag not in DECISIONS:
            raise DecisionRefused(REFUSE_DECISION_UNKNOWN, {"expected": list(DECISIONS), "actual": decision_tag})
        if not reason_text.strip():
            raise DecisionRefused(REFUSE_REASON_REQUIRED)
        if not bundle.needs_decision():
            raise DecisionRefused(
                REFUSE_NOT_REVIEWABLE,
                {"bundle_id": bundle_id, "classification_tag": bundle.classification},
            )
        if self.exhausted():
            raise DecisionRefused(
                REFUSE_BUDGET,
                {"bundles_reviewed": self._budget.bundles_reviewed, "review_bundles_max": self._policy.review_bundles_max},
            )
        if decision_tag == DECISION_ADD_UNDER:
            self._check_add_under(bundle, target_parent_no)
        elif decision_tag == DECISION_REUSE_IDENTICAL:
            if bundle.classification != CLASS_IDENTICAL and not bundle.identical_target_by_no:
                raise DecisionRefused(REFUSE_NOT_IDENTICAL, {"bundle_id": bundle_id})
        elif decision_tag == DECISION_SPLIT:
            self._check_split(bundle)
        decision = Decision(
            decision_tag=decision_tag,
            plan_version=plan_version,
            reason_text=reason_text.strip(),
            target_parent_no=target_parent_no if decision_tag == DECISION_ADD_UNDER else None,
            evidence_nos=tuple(int(one) for one in evidence_nos),
        )
        self._budget.bundles_reviewed += 1
        if decision_tag == DECISION_SPLIT:
            self._budget.deepest_split = max(self._budget.deepest_split, bundle.depth + 1)
        self._budget.decided[key] = decision.as_dict()
        logger.info(
            "recovery decision — %s %s on %s (v%d) · reviewed %d/%d",
            self._plan.recovery_id,
            decision_tag,
            bundle_id,
            plan_version,
            self._budget.bundles_reviewed,
            self._policy.review_bundles_max,
        )
        return DecisionOutcome(bundle_id, True, self._budget)

    def decided_plan(self) -> MergePlan:
        """예산 장부의 결정을 계획의 묶음에 얹은 계획 — 재분류의 입력."""
        return with_budget_decisions(self._plan, self._budget)

    # ------------------------------------------------------------ 검증

    def _check_add_under(self, bundle: Bundle, target_parent_no: Optional[int]) -> None:
        if target_parent_no is None:
            # 부모가 같은 계획에서 편입되는 항목이면 «제 부모의 새 번호 아래»가 뜻이고
            # 번호는 적용이 정한다 — 그때만 부모 없는 add_under 가 선다.
            if self._parent_is_internal(bundle):
                return
            raise DecisionRefused(REFUSE_PARENT_REQUIRED, {"bundle_id": bundle.bundle_id})
        if not self._target.has_node(target_parent_no):
            raise DecisionRefused(REFUSE_PARENT_ABSENT, {"target_parent_no": target_parent_no})
        top_tag = self._top_stage(bundle)
        parent_tag = self._target.stage_tag_of(target_parent_no)
        process = self._target.process_definition()
        if top_tag is None or parent_tag is None or not process.is_known(top_tag) or not process.allows(parent_tag, top_tag):
            raise DecisionRefused(
                REFUSE_STAGE_TRANSITION,
                {
                    "target_parent_no": target_parent_no,
                    "parent_stage_tag": parent_tag,
                    "stage_tag": self._plan.spoken(top_tag),
                    "expected": [self._plan.spoken(one) for one in process.allowed_from(parent_tag)] if parent_tag and process.is_known(parent_tag) else [],
                },
            )
        # 원본 부모의 대응과 다른 자리로 붙이는 것은 재배치다 — 해결된 하위가 있으면
        # 정상 재배치가 불가하므로 우회하지 않는다.
        mapped = self._plan.mapping.target_of(bundle.source_parent_no) if bundle.source_parent_no is not None else None
        if mapped is not None and mapped != target_parent_no and self._has_resolved_member(bundle):
            raise DecisionRefused(
                REFUSE_SUBTREE_HAS_VERDICT,
                {"bundle_id": bundle.bundle_id, "expected": mapped, "actual": target_parent_no},
            )
        # 대상과 이력이 같은 구성원이 섞인 묶음은 추가하면 중복이다 — 분할이 길이다.
        twins = self._members_identical_to_target(bundle)
        if twins:
            raise DecisionRefused(
                REFUSE_MEMBER_IDENTICAL,
                {"bundle_id": bundle.bundle_id, "node_nos": twins},
            )
        self._check_child_cap(bundle, target_parent_no, top_tag)

    def _top_stage(self, bundle: Bundle) -> Optional[str]:
        """묶음 꼭대기의 마지막 stage — 원본 판을 뒤에서부터 읽는다."""
        for revision in reversed(self._snapshot.revisions_of(bundle.top_no)):
            if revision.stage_tag is not None:
                return revision.stage_tag
        return None

    def _check_child_cap(self, bundle: Bundle, target_parent_no: int, top_tag: str) -> None:
        """적용이 셀 상한을 미리 본다 — 대상의 같은 stage 자식에 이 계획이 이미 같은 부모로 정한 묶음을 더한다."""
        process = self._target.process_definition()
        if top_tag in cap_exempt_stages(process):
            return
        existing = self._target.same_stage_children(target_parent_no, top_tag)
        # 앞 판의 결정은 묶음에, 이 판의 결정은 예산 장부에 있다 — 둘을 얹은 계획에서 센다.
        decided = {
            other.bundle_id for other in with_budget_decisions(self._plan, self._budget).bundles
            if other.bundle_id != bundle.bundle_id and other.decision is not None
            and other.decision.decision_tag == DECISION_ADD_UNDER
            and other.decision.target_parent_no == target_parent_no and self._top_stage(other) == top_tag
        }
        after = len(existing) + len(decided) + 1
        if after > SAME_STAGE_CHILDREN_MAX:
            logger.info("recovery decision — %s under %d would make %d %r children (max %d)", bundle.bundle_id,
                        target_parent_no, after, top_tag, SAME_STAGE_CHILDREN_MAX)
            raise DecisionRefused(REFUSE_CHILD_CAP, {
                "bundle_id": bundle.bundle_id, "target_parent_no": target_parent_no,
                "stage_tag": process.name_of(top_tag), "existing": len(existing),
                "decided_bundle_ids": sorted(decided), "after": after,
            })

    def _parent_is_internal(self, bundle: Bundle) -> bool:
        parent = bundle.source_parent_no
        if parent is None:
            return False
        for other in self._plan.bundles:
            if other.bundle_id != bundle.bundle_id and parent in other.member_nos and not other.is_deferred():
                return True
        return False

    def _has_resolved_member(self, bundle: Bundle) -> bool:
        """구성원 가운데 해결(반성 매듭으로 닫힘)된 것이 있는가 — 원본의 판 처분으로 본다."""
        for no in bundle.member_nos:
            for revision in self._snapshot.revisions_of(no):
                if revision.disposition is not None:
                    return True
        return False

    def _members_identical_to_target(self, bundle: Bundle) -> List[int]:
        """이력과 관계까지 대상과 같은 구성원 — 계획기와 같은 판정."""
        return sorted(
            identical_members(self._snapshot, self._target, self._plan.mapping, bundle.member_nos)
        )

    def _check_split(self, bundle: Bundle) -> None:
        children = self._closure.current_children_of(bundle.top_no)
        if not children or len(bundle.member_nos) <= 1:
            raise DecisionRefused(REFUSE_SPLIT_LEAF, {"bundle_id": bundle.bundle_id})
        if bundle.depth + 1 > self._policy.split_depth_max:
            raise DecisionRefused(
                REFUSE_SPLIT_DEPTH,
                {"depth": bundle.depth + 1, "split_depth_max": self._policy.split_depth_max},
            )
        if len(children) > self._policy.split_width_max:
            raise DecisionRefused(
                REFUSE_SPLIT_WIDTH,
                {"width": len(children), "split_width_max": self._policy.split_width_max},
            )


def with_budget_decisions(plan: MergePlan, budget: ReviewBudget) -> MergePlan:
    """예산 장부에 적힌 **이 계획 판**의 결정을 묶음에 얹는다 — 앞 판의 결정은 이미 묶음에 있다."""
    by_bundle: Dict[str, Decision] = {}
    for key, raw in budget.decided.items():
        version, bundle_id = key.split(":", 1)
        if int(version) == plan.plan_version:
            by_bundle[bundle_id] = Decision.from_dict(raw)
    if not by_bundle:
        return plan
    bundles = tuple(
        one if one.bundle_id not in by_bundle else replace(one, decision=by_bundle[one.bundle_id])
        for one in plan.bundles
    )
    return replace(plan, bundles=bundles, decisions={**plan.decisions, **by_bundle})


__all__ = [
    "DecisionOutcome",
    "DecisionRefused",
    "ReviewFrontier",
    "with_budget_decisions",
]
