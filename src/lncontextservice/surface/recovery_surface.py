"""RecoverySurface — 복구 병합의 문 다섯.

쓰기 문도 읽기 문도 백업 문도 아닌 넷째 결이다: 계획·조회·결정은 저장소를 **읽기만**
하고 저장소 옆의 복구 디렉터리에 계획과 예산을 쓴다. 적용 하나만 라이터 큐를
지나며(:class:`~lncontext.recovery.merge_op.MergeOp`), 그 뒤의 색인 반영은 들인 번호를 이름한
편입(:meth:`~lncontextservice.surface.index_catchup.IndexCatchup.absorb_written`)이 하고 확인되면
영수증에 ``verified`` 가 놓인다.

★**원본은 이름으로만 부른다**: 원격 요청자가 임의 로컬 경로를 열게 하지 않는다
— 소유자가 콘솔 명령으로 이 저장소 옆에 등록해 둔 출처만 있다.

★**거절은 기존 코드 일곱으로 번역된다**: 형식과 인자의 병은
``FIX_ARGUMENT``, 낡은 계획과 미결 계획은 «다른 문으로»(``USE_OTHER_TOOL`` — 각각
다시 계획하는 문·결정의 문), 대응 충돌·지원 밖 이력·예산 소진은 «못 고침»
(``NOT_RECOVERABLE``), 쓰기 드롭은 «그대로 다시»(``RETRY_SAME``).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.body.notice import Notice
from lncontext.body.refusal import Refusal
from lncontext.interface_text import (
    EXPECTED_REQUIRED,
    NODE_STATE_ABSENT,
    REASON_CHILDREN_AT_CAP,
    REASON_MAPPING_CONFLICT,
    REASON_REVIEW_BUDGET_EXHAUSTED,
    REASON_STALE_PLAN,
    REASON_UNSUPPORTED_HISTORY,
    TOOL_APPLY_RECOVERY_MERGE,
    TOOL_DECIDE_RECOVERY_BUNDLE,
    TOOL_GET_RECOVERY_MERGE,
    TOOL_GET_RECOVERY_ORIGIN,
    TOOL_PLAN_RECOVERY_MERGE,
    TOOL_REHEARSE_RECOVERY_MERGE,
)
from lncontext.recovery.bundle_planner import BundlePlanner
from lncontext.recovery.merge_op import (
    REFUSE_CHILD_CAP,
    REFUSE_MAPPING_CONFLICT,
    REFUSE_NOT_READY,
    REFUSE_PLAN_DIGEST,
    REFUSE_STALE_PLAN,
    REFUSE_UNSUPPORTED_HISTORY,
    KeepStageAnswersOp,
    MarkIndexedOp,
    MergeOp,
    MergeOutcome,
    MergeRefused,
)
from lncontext.recovery.merge_plan import (
    DECISIONS,
    STATE_APPLIED_INDEX_PENDING,
    STATE_VERIFIED,
    Bundle,
    MergePlan,
    RecoveryLedger,
    ReviewBudget,
)
from lncontext.recovery.policy import DEFAULT_POLICY_ID, POLICIES, policy_of
from lncontext.recovery.review_frontier import (
    REFUSE_BUDGET,
    REFUSE_CHILD_CAP as REFUSE_DECIDE_CHILD_CAP,
    REFUSE_DECISION_UNKNOWN,
    REFUSE_MEMBER_IDENTICAL,
    REFUSE_NOT_IDENTICAL,
    REFUSE_NOT_REVIEWABLE,
    REFUSE_PARENT_ABSENT,
    REFUSE_PARENT_REQUIRED,
    REFUSE_PLAN_VERSION,
    REFUSE_REASON_REQUIRED,
    REFUSE_SPLIT_DEPTH,
    REFUSE_SPLIT_LEAF,
    REFUSE_SPLIT_WIDTH,
    REFUSE_STAGE_TRANSITION,
    REFUSE_SUBTREE_HAS_VERDICT,
    REFUSE_UNKNOWN_BUNDLE,
    DecisionRefused,
    ReviewFrontier,
    with_budget_decisions,
)
from lncontext.recovery.scope_closure import ScopeClosure
from lncontext.recovery.source_registry import SourceRegistry, SourceUnknown
from lncontext.recovery.source_snapshot import SourceSnapshot
from lncontext.recovery.target_snapshot import TargetSnapshot
from lncontext.recovery.stage_matching import AnswerRefused, StageAnswer, StageMatch, match_stages, read_answers
from lncontext.body.schema import INDEX_STATE_VERIFIED
from lncontext.body.stage_definition import StageDefinition
from lncontext.body.stage_definition_change import FormerNames
from lncontext.search.text_embedder import TextEmbedder
from lncontext.store.durable_writer import DurableWriter
from lncontextservice.surface.call_attribution import active_caller
from lncontextservice.surface.expiry_watch import ExpiryWatch
from lncontextservice.surface.index_catchup import IndexCatchup
from lncontextservice.surface.request_shape import (
    INTEGER,
    INTEGERS,
    STRING,
    WORDS,
    Field,
    shape_of,
)
from lncontextservice.surface.response_wire import surface_rejection_dict
from lncontextservice.surface.surface_rejection import SurfaceRejection
from lncontextservice.surface.surface_response import answered, refused
from lncontextservice.surface.writer_submission import WriterSubmission

logger = logging.getLogger(__name__)

PLAN = TOOL_PLAN_RECOVERY_MERGE
GET = TOOL_GET_RECOVERY_MERGE
DECIDE = TOOL_DECIDE_RECOVERY_BUNDLE
APPLY = TOOL_APPLY_RECOVERY_MERGE
REHEARSE = TOOL_REHEARSE_RECOVERY_MERGE
ORIGIN = TOOL_GET_RECOVERY_ORIGIN

# 묶음 결정의 거절 사유 → 경우 — 사유마다 대처가 갈린다.
_DECISION_CASES = {
    REFUSE_UNKNOWN_BUNDLE: "decide_bundle_not_waiting",
    REFUSE_NOT_REVIEWABLE: "decide_bundle_not_waiting",
    REFUSE_PLAN_VERSION: "decide_plan_version_mismatch",
    REFUSE_DECISION_UNKNOWN: "decide_decision_unknown",
    REFUSE_REASON_REQUIRED: "decide_reason_required",
    REFUSE_PARENT_REQUIRED: "decide_target_parent_required",
    REFUSE_PARENT_ABSENT: "decide_target_parent_absent",
    REFUSE_STAGE_TRANSITION: "decide_stage_transition_invalid",
    REFUSE_SUBTREE_HAS_VERDICT: "decide_subtree_has_verdict",
    REFUSE_NOT_IDENTICAL: "decide_identity_not_proven",
    REFUSE_MEMBER_IDENTICAL: "decide_members_identical",
    REFUSE_SPLIT_WIDTH: "decide_split_too_wide",
    REFUSE_SPLIT_DEPTH: "decide_split_too_deep",
    REFUSE_SPLIT_LEAF: "decide_split_single_node",
    REFUSE_DECIDE_CHILD_CAP: "decide_children_at_cap",
}

SECTION_SUMMARY = "summary"
SECTION_REVIEW = "review"
SECTION_MAPPING = "mapping"
SECTION_RESULT = "result"
SECTIONS: Tuple[str, ...] = (SECTION_SUMMARY, SECTION_REVIEW, SECTION_MAPPING, SECTION_RESULT)

MAPPING_PAGE = 200
REVIEW_PAGE_DEFAULT = 5
REVIEW_PAGE_MAX = 50

STAGE_ANSWER_ARGUMENT = "stage_answer_by_source_name"

PLAN_SHAPE = shape_of(
    PLAN,
    Field("source_name", STRING, "the source as added by the console command", required=True, non_blank=True, max_chars=200),
    Field("scope_root_nos", INTEGERS, "source node numbers whose subtrees are the scope", required=True, min_items=1),
    Field("policy_id", STRING, "thresholds and budgets to freeze into the plan", vocabulary=tuple(POLICIES)),
    Field(STAGE_ANSWER_ARGUMENT, WORDS, "the person's answers to stage_questions: source stage name to a stage name of this store, or new:<name>"),
)
GET_SHAPE = shape_of(
    GET,
    Field("recovery_id", STRING, "the recovery", required=True, non_blank=True, max_chars=64),
    Field("section_tag", STRING, "summary, review, mapping or result", vocabulary=SECTIONS),
    Field("bundle_max", INTEGER, "review: waiting bundles to show", minimum=1, maximum=REVIEW_PAGE_MAX),
    Field("cursor_no", INTEGER, "mapping: source numbers greater than this", minimum=0, maximum=2**53),
)
DECIDE_SHAPE = shape_of(
    DECIDE,
    Field("recovery_id", STRING, "the recovery", required=True, non_blank=True, max_chars=64),
    Field("plan_version", INTEGER, "the plan version the bundle was shown in", required=True, minimum=1, maximum=2**31),
    Field("bundle_id", STRING, "the bundle", required=True, non_blank=True, max_chars=64),
    Field("decision_tag", STRING, "add_under, reuse_identical, split or defer", required=True, vocabulary=DECISIONS),
    Field("reason_text", STRING, "why", required=True, non_blank=True, max_chars=4000),
    Field("target_parent_no", INTEGER, "add_under: the parent in this store", minimum=0, maximum=2**53),
    Field("evidence_nos", INTEGERS, "nodes of this store weighed"),
)
APPLY_SHAPE = shape_of(
    APPLY,
    Field("recovery_id", STRING, "the recovery", required=True, non_blank=True, max_chars=64),
    Field("plan_digest", STRING, "the digest of the plan to apply", required=True, non_blank=True, max_chars=64),
)
REHEARSE_SHAPE = shape_of(
    REHEARSE,
    Field("recovery_id", STRING, "the recovery", required=True, non_blank=True, max_chars=64),
    Field("plan_digest", STRING, "the digest of the plan to rehearse", required=True, non_blank=True, max_chars=64),
)
ORIGIN_SHAPE = shape_of(
    ORIGIN,
    Field("node_no", INTEGER, "the node of this store", required=True, minimum=0, maximum=2**53),
)


class RecoverySurface:
    """문 다섯 — 형식 검증 · 부품 조립 · 거절 번역 · 응답 봉투."""

    def __init__(
        self,
        database_path: str,
        read_ctx: BodyContext,
        writer: DurableWriter,
        indexer: ItemCorpusIndexer,
        catchup: Optional[IndexCatchup],
        expiry: ExpiryWatch,
        clock: Callable[[], float],
        embedder: Optional[TextEmbedder],
        embedding_generation: str,
    ) -> None:
        store_directory = Path(database_path).resolve().parent
        self._store_directory = store_directory
        self._read_ctx = read_ctx
        self._submission = WriterSubmission(writer)
        self._indexer = indexer
        self._catchup = catchup
        self._expiry = expiry
        self._clock = clock
        self._embedder = embedder
        self._generation = embedding_generation
        self._registry = SourceRegistry(store_directory)
        self._ledger = RecoveryLedger(store_directory)

    # ------------------------------------------------------------ 계획

    def plan_recovery_merge(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        notices = self._notices()
        try:
            request = PLAN_SHAPE.accept(payload)
            name = request.text("source_name")
            roots = request.integers("scope_root_nos")
            policy_id = request.text("policy_id") or DEFAULT_POLICY_ID
            policy = policy_of(policy_id)
            record, snapshot = self._source(PLAN, name)
            closure = self._closure(snapshot, roots)
            faults = snapshot.faults(closure.selected())
            if faults:
                raise SurfaceRejection(
                    PLAN,
                    Refusal(
                        case="unsupported_history_plan",
                        values={
                            "reason_tag": REASON_UNSUPPORTED_HISTORY,
                            "node_no": faults[0].item_no,
                            "detail": " · ".join(f"{one.kind}@{one.item_no}: {one.detail}" for one in faults[:10]),
                        },
                    ),
                )
            prior = self._prior(record.source_id, roots)
            answers = request.words(STAGE_ANSWER_ARGUMENT)
            if answers:
                self._keep_answers(name, snapshot, closure, answers)
            match = self._match(name, snapshot, closure)
            snapshot = snapshot.with_stages(match.ids_by_word)
            target = self._target(record.source_id, match)
            plan = self._planner(snapshot, closure, target, policy, match).plan(record.source_id, name, prior)
            self._ledger.save(plan)
            budget = self._ledger.budget(plan.recovery_id)
            return answered(PLAN, self._plan_dict(plan, budget, with_bundles=True), notices)
        except SurfaceRejection as rejection:
            return refused(PLAN, surface_rejection_dict(rejection), notices)

    def _prior(self, source_id: str, roots: Tuple[int, ...]) -> Optional[MergePlan]:
        from lncontext.recovery.merge_plan import recovery_id_of

        standing = self._ledger.load(recovery_id_of(source_id, roots))
        if standing is None:
            return None
        standing = self._reconciled(standing)
        if standing.derived_state() in (STATE_APPLIED_INDEX_PENDING, STATE_VERIFIED):
            # 적용된 건은 다시 계획하지 않는다 — 같은 원본 범위는 이미 이 저장소에 있다.
            raise SurfaceRejection(
                PLAN,
                Refusal(
                    case="recovery_scope_already_applied",
                    values={
                        "reason_tag": REASON_MAPPING_CONFLICT,
                        "recovery_id": standing.recovery_id,
                        "detail": "this source scope was already applied; read it with get_recovery_merge",
                    },
                ),
            )
        # 앞 계획의 결정을 잇는다 — 예산 장부의 결정도 함께.
        budget = self._ledger.budget(standing.recovery_id)
        return self._with_budget_decisions(standing, budget)

    @staticmethod
    def _with_budget_decisions(plan: MergePlan, budget: ReviewBudget) -> MergePlan:
        return with_budget_decisions(plan, budget)

    def _planner(
        self, snapshot: SourceSnapshot, closure: ScopeClosure, target: TargetSnapshot, policy: Any, match: StageMatch
    ) -> BundlePlanner:
        indexer = self._indexer

        def chunker(gist: str, body: str) -> List[str]:
            return [piece.text() for piece in indexer.pieces_of(gist, body)]

        return BundlePlanner(
            snapshot, closure, target, policy, self._embedder, chunker, self._generation, match
        )

    # ------------------------------------------------------------ stage 맞추기

    def _match(self, source_name: str, snapshot: SourceSnapshot, closure: ScopeClosure) -> StageMatch:
        """범위가 쓰는 stage 를 이 호출의 정의에 맞춘 것 — 쌓인 답을 다시 쓴다."""
        definition = self._definition()
        return match_stages(
            used=snapshot.stages_of(closure.selected()),
            nestings=snapshot.nestings(),
            source=snapshot.definition(),
            target=definition,
            former=self._former(definition),
            base_revision_no=self._read_ctx.definition_revision_no(),
            answers=self._answers(source_name),
        )

    def _definition(self) -> StageDefinition:
        return self._read_ctx.stage_definitions().revision(self._read_ctx.definition_revision_no()).definition

    def _former(self, definition: StageDefinition) -> FormerNames:
        store = self._read_ctx.stage_definitions()
        return FormerNames(
            {**store.former_names(), **{name: one for one, name in definition.names_by_stage_id().items()}},
            {**store.former_role_names(), **{name: one for one, name in definition.names_by_role_id().items()}},
        )

    def _answers(self, source_name: str) -> Dict[str, StageAnswer]:
        return {
            word: StageAnswer(word, stage_id, entry_name)
            for word, (stage_id, entry_name) in self._read_ctx.recovery().stage_answers(source_name).items()
        }

    def _keep_answers(
        self, source_name: str, snapshot: SourceSnapshot, closure: ScopeClosure, given: Mapping[str, str],
    ) -> None:
        """사람의 답을 검사해 남긴다 — 하나라도 틀리면 아무것도 남기지 않는다."""
        try:
            answers = read_answers(
                given, words=snapshot.stages_of(closure.selected()), source=snapshot.definition(),
                target=self._definition(), standing=self._answers(source_name),
            )
        except AnswerRefused as why:
            raise SurfaceRejection(PLAN, Refusal(case="recovery_stage_answer_invalid", values={
                "argument_name": STAGE_ANSWER_ARGUMENT, "expected": list(why.expected), "actual": why.actual,
                "detail": why.detail,
            })) from why
        self._submission.require_writable(PLAN)
        self._submission.run(PLAN, KeepStageAnswersOp(source_name, answers, self._clock(), active_caller() or None))

    def _target(self, source_id: str, match: StageMatch) -> TargetSnapshot:
        target = TargetSnapshot.read(self._read_ctx, source_id)
        return target.with_process(match.definition.process_definition()) if match.adds() else target

    # ------------------------------------------------------------ 조회

    def get_recovery_merge(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        notices = self._notices()
        try:
            request = GET_SHAPE.accept(payload)
            plan = self._loaded(GET, request.text("recovery_id"))
            if plan.derived_state() == STATE_APPLIED_INDEX_PENDING:
                # 색인 단계는 재시도 가능한 별도 단계다 — 조회가 그 재시도다.
                plan = self._index_stage(plan)
            budget = self._ledger.budget(plan.recovery_id)
            section = request.text("section_tag") or SECTION_SUMMARY
            result = self._plan_dict(plan, budget, with_bundles=(section == SECTION_SUMMARY))
            if section == SECTION_REVIEW:
                limit = request.optional_integer("bundle_max") or REVIEW_PAGE_DEFAULT
                result["bundles"] = self._review_rows(plan, budget, limit)
                result["budget"] = budget.consumption(plan.policy)
            elif section == SECTION_MAPPING:
                cursor = request.optional_integer("cursor_no")
                rows, next_cursor = self._mapping_rows(plan, cursor)
                result["mapping_rows"] = rows
                if next_cursor is not None:
                    result["next_cursor_no"] = next_cursor
            elif section == SECTION_RESULT:
                result["receipt"] = self._receipt_dict(plan)
                result["deferred_bundle_count"] = len(plan.deferred_set())
            return answered(GET, result, notices)
        except SurfaceRejection as rejection:
            return refused(GET, surface_rejection_dict(rejection), notices)

    def _review_rows(self, plan: MergePlan, budget: ReviewBudget, limit: int) -> List[Dict[str, Any]]:
        record, snapshot = self._source(GET, plan.source_name)
        snapshot = snapshot.with_stages(plan.stage_ids_by_word)
        closure = ScopeClosure(snapshot, plan.scope_roots)
        target = TargetSnapshot.read(self._read_ctx, plan.source_id)
        frontier = ReviewFrontier(plan, budget, snapshot, closure, target)
        rows: List[Dict[str, Any]] = []
        spent_total = 0
        for bundle in frontier.frontier(limit):
            evidence, spent = frontier.evidence_of(bundle, frontier.remaining_evidence_chars())
            frontier.charge_evidence(spent)
            spent_total += spent
            rows.append({**self._bundle_row(plan, bundle), "evidence": evidence})
        if spent_total:
            self._ledger.save_budget(plan.recovery_id, budget)
        return rows

    def _mapping_rows(self, plan: MergePlan, cursor: Optional[int]) -> Tuple[List[Dict[str, Any]], Optional[int]]:
        entries = sorted(
            (int(no), int(target), str(kind))
            for no, (target, kind) in plan.mapping.as_dict().items()
        )
        if cursor is not None:
            entries = [one for one in entries if one[0] > cursor]
        page = entries[:MAPPING_PAGE]
        rows = [{"source_no": no, "target_no": target, "kind_tag": kind} for no, target, kind in page]
        next_cursor = page[-1][0] if len(entries) > MAPPING_PAGE else None
        return rows, next_cursor

    def _receipt_dict(self, plan: MergePlan) -> Optional[Dict[str, Any]]:
        receipt = self._read_ctx.recovery().receipt_of(plan.recovery_id)
        return None if receipt is None else receipt.as_dict()

    # ------------------------------------------------------------ 결정

    def decide_recovery_bundle(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        notices = self._notices()
        try:
            request = DECIDE_SHAPE.accept(payload)
            recovery_id = request.text("recovery_id")
            plan = self._loaded(DECIDE, recovery_id)
            if plan.derived_state() in (STATE_APPLIED_INDEX_PENDING, STATE_VERIFIED):
                raise SurfaceRejection(
                    DECIDE,
                    Refusal(
                        case="recovery_already_applied",
                        values={"argument_name": "recovery_id", "expected": "a recovery that is not applied yet", "actual": plan.derived_state(), "recovery_id": recovery_id},
                    ),
                )
            budget = self._ledger.budget(recovery_id)
            record, snapshot = self._source(DECIDE, plan.source_name)
            closure = ScopeClosure(snapshot, plan.scope_roots)
            match = self._match(plan.source_name, snapshot, closure)
            snapshot = snapshot.with_stages(match.ids_by_word)
            target = self._target(plan.source_id, match)
            frontier = ReviewFrontier(plan, budget, snapshot, closure, target)
            try:
                outcome = frontier.decide(
                    bundle_id=request.text("bundle_id"),
                    plan_version=request.integer("plan_version"),
                    decision_tag=request.text("decision_tag"),
                    reason_text=request.text("reason_text"),
                    target_parent_no=request.optional_integer("target_parent_no"),
                    evidence_nos=request.integers("evidence_nos"),
                )
            except DecisionRefused as why:
                raise self._decision_rejection(recovery_id, plan, why)
            self._ledger.save_budget(recovery_id, outcome.budget)
            if not outcome.applied:
                return answered(
                    DECIDE,
                    {**self._plan_dict(plan, budget, with_bundles=False), "bundle_id": outcome.bundle_id, "applied_flag": False},
                    notices,
                )
            rebuilt = self._planner(snapshot, closure, target, plan.policy, match).plan(
                plan.source_id, plan.source_name, frontier.decided_plan()
            )
            self._ledger.save(rebuilt)
            return answered(
                DECIDE,
                {**self._plan_dict(rebuilt, outcome.budget, with_bundles=False), "bundle_id": outcome.bundle_id, "applied_flag": True},
                notices,
            )
        except SurfaceRejection as rejection:
            return refused(DECIDE, surface_rejection_dict(rejection), notices)

    def _decision_rejection(self, recovery_id: str, plan: MergePlan, why: DecisionRefused) -> SurfaceRejection:
        values = dict(why.values)
        reason = why.reason
        if reason == REFUSE_BUDGET:
            return SurfaceRejection(
                DECIDE,
                Refusal(
                    case="review_budget_exhausted",
                    values={
                        "reason_tag": REASON_REVIEW_BUDGET_EXHAUSTED,
                        "recovery_id": recovery_id,
                        "detail": f"{values.get('bundles_reviewed')} of {values.get('review_bundles_max')} bundle decisions used",
                    },
                ),
            )
        argument = {
            REFUSE_UNKNOWN_BUNDLE: "bundle_id",
            REFUSE_NOT_REVIEWABLE: "bundle_id",
            REFUSE_PLAN_VERSION: "plan_version",
            REFUSE_DECISION_UNKNOWN: "decision_tag",
            REFUSE_REASON_REQUIRED: "reason_text",
            REFUSE_PARENT_REQUIRED: "target_parent_no",
            REFUSE_PARENT_ABSENT: "target_parent_no",
            REFUSE_STAGE_TRANSITION: "target_parent_no",
            REFUSE_SUBTREE_HAS_VERDICT: "target_parent_no",
            REFUSE_NOT_IDENTICAL: "decision_tag",
            REFUSE_MEMBER_IDENTICAL: "decision_tag",
            REFUSE_SPLIT_WIDTH: "decision_tag",
            REFUSE_SPLIT_DEPTH: "decision_tag",
            REFUSE_SPLIT_LEAF: "decision_tag",
            REFUSE_DECIDE_CHILD_CAP: "target_parent_no",
        }.get(reason, "decision_tag")
        fixed: Dict[str, Any] = {"argument_name": argument, "recovery_id": recovery_id}
        if reason in (REFUSE_UNKNOWN_BUNDLE, REFUSE_NOT_REVIEWABLE):
            fixed["expected"] = [one.bundle_id for one in plan.review_pending()]
            fixed["actual"] = values.get("bundle_id")
        elif reason == REFUSE_PLAN_VERSION:
            fixed["expected"] = values.get("expected")
            fixed["actual"] = values.get("actual")
        elif reason == REFUSE_DECISION_UNKNOWN:
            fixed["expected"] = values.get("expected")
            fixed["actual"] = values.get("actual")
        elif reason == REFUSE_REASON_REQUIRED:
            fixed["expected"] = EXPECTED_REQUIRED
        elif reason == REFUSE_PARENT_REQUIRED:
            fixed["expected"] = EXPECTED_REQUIRED
            fixed["bundle_id"] = values.get("bundle_id")
        elif reason == REFUSE_PARENT_ABSENT:
            fixed["node_no"] = values.get("target_parent_no")
            fixed["node_state"] = NODE_STATE_ABSENT
        elif reason == REFUSE_STAGE_TRANSITION:
            fixed["expected"] = values.get("expected")
            fixed["parent_no"] = values.get("target_parent_no")
            fixed["parent_stage_tag"] = values.get("parent_stage_tag")
            fixed["actual"] = values.get("stage_tag")
            fixed["detail"] = "actual is the stage of the bundle's top node"
        elif reason == REFUSE_SUBTREE_HAS_VERDICT:
            fixed["expected"] = values.get("expected")
            fixed["actual"] = values.get("actual")
            fixed["bundle_id"] = values.get("bundle_id")
            fixed["detail"] = "the bundle carries concluded nodes, so it cannot be relocated away from its source parent's counterpart"
        elif reason == REFUSE_NOT_IDENTICAL:
            fixed["expected"] = ["add_under", "split", "defer"]
            fixed["actual"] = "reuse_identical"
            fixed["bundle_id"] = values.get("bundle_id")
        elif reason == REFUSE_MEMBER_IDENTICAL:
            fixed["expected"] = ["split", "defer"]
            fixed["actual"] = "add_under"
            fixed["bundle_id"] = values.get("bundle_id")
            fixed["detail"] = "members identical to nodes of this store: " + ", ".join(str(no) for no in values.get("node_nos", []))
        elif reason == REFUSE_DECIDE_CHILD_CAP:
            fixed["expected"] = ["split", "defer"]
            fixed["actual"] = "add_under"
            fixed["bundle_id"] = values.get("bundle_id")
            fixed["node_no"] = values.get("target_parent_no")
            decided = values.get("decided_bundle_ids") or []
            fixed["detail"] = (
                f"{values.get('existing')} current {values.get('stage_tag')} children already there"
                + (f", {len(decided)} bundles of this plan already under it ({', '.join(decided)})" if decided else "")
                + f"; {values.get('after')} after this bundle"
            )
        elif reason in (REFUSE_SPLIT_WIDTH, REFUSE_SPLIT_DEPTH, REFUSE_SPLIT_LEAF):
            fixed["expected"] = ["add_under", "defer"]
            fixed["actual"] = "split"
            fixed["detail"] = {
                REFUSE_SPLIT_WIDTH: f"{values.get('width')} children exceed split_width_max {values.get('split_width_max')}",
                REFUSE_SPLIT_DEPTH: f"depth {values.get('depth')} exceeds split_depth_max {values.get('split_depth_max')}",
                REFUSE_SPLIT_LEAF: "a bundle of one node cannot be split",
            }[reason]
        return SurfaceRejection(DECIDE, Refusal(case=_DECISION_CASES[reason], values=fixed))

    # ------------------------------------------------------------ 적용

    def apply_recovery_merge(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        notices = self._notices()
        try:
            request = APPLY_SHAPE.accept(payload)
            plan, outcome = self._merged(APPLY, request.text("recovery_id"), request.text("plan_digest"), rehearse=False)
            state = self._after_apply(plan, outcome)
            result = self._merge_dict(plan, outcome, state)
            result["receipt"]["index_state_tag"] = (
                INDEX_STATE_VERIFIED if state == STATE_VERIFIED else outcome.receipt.index_state
            )
            return answered(APPLY, result, notices)
        except SurfaceRejection as rejection:
            return refused(APPLY, surface_rejection_dict(rejection), notices)

    def rehearse_recovery_merge(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """적용의 예행 — 같은 잠금·같은 검증·같은 눕히기 뒤 rollback. 상태는 안 움직인다."""
        notices = self._notices()
        try:
            request = REHEARSE_SHAPE.accept(payload)
            plan, outcome = self._merged(REHEARSE, request.text("recovery_id"), request.text("plan_digest"), rehearse=True)
            result = self._merge_dict(plan, outcome, plan.derived_state())
            result["rehearsed_flag"] = True
            return answered(REHEARSE, result, notices)
        except SurfaceRejection as rejection:
            return refused(REHEARSE, surface_rejection_dict(rejection), notices)

    def _merged(
        self, surface: str, recovery_id: str, digest: str, rehearse: bool
    ) -> Tuple[MergePlan, MergeOutcome]:
        """적용과 예행이 합류하는 한 자리 — 잠금 앞의 거절과 MergeOp 제출."""
        plan = self._loaded(surface, recovery_id)
        budget = self._ledger.budget(recovery_id)
        plan = self._with_budget_decisions(plan, budget)
        if plan.derived_state() not in (STATE_APPLIED_INDEX_PENDING, STATE_VERIFIED):
            if plan.stage_questions:
                raise SurfaceRejection(
                    surface,
                    Refusal(
                        case="recovery_stage_answers_pending",
                        values={
                            "tool": PLAN,
                            "arguments": {"source_name": plan.source_name, "scope_root_nos": list(plan.scope_roots), "policy_id": plan.policy.policy_id},
                            "expected": [dict(one) for one in plan.stage_questions],
                            "recovery_id": recovery_id,
                        },
                    ),
                )
            if plan.review_pending():
                raise SurfaceRejection(
                    surface,
                    Refusal(
                        case="recovery_decisions_pending",
                        values={
                            "tool": DECIDE,
                            "arguments": {"recovery_id": recovery_id, "plan_version": plan.plan_version},
                            "expected": [one.bundle_id for one in plan.review_pending()],
                            "recovery_id": recovery_id,
                        },
                    ),
                )
            if not plan.apply_set():
                raise SurfaceRejection(
                    surface,
                    Refusal(
                        case="recovery_nothing_to_apply",
                        values={"argument_name": "recovery_id", "expected": "a recovery with something to apply", "actual": plan.derived_state(), "recovery_id": recovery_id},
                    ),
                )
        if digest != plan.digest():
            raise SurfaceRejection(
                surface,
                Refusal(
                    case="plan_digest_mismatch",
                    values={"argument_name": "plan_digest", "expected": plan.digest(), "actual": digest, "recovery_id": recovery_id},
                ),
            )
        record, snapshot = self._source(surface, plan.source_name)
        self._submission.require_writable(surface)
        try:
            outcome = self._submission.run(
                surface,
                MergeOp(plan, digest, snapshot.with_stages(plan.stage_ids_by_word), record.snapshot_digest, self._clock(), self._clock, rehearse=rehearse),
            )
        except MergeRefused as why:
            raise self._merge_rejection(surface, recovery_id, plan, why)
        return plan, outcome

    @staticmethod
    def _merge_dict(plan: MergePlan, outcome: MergeOutcome, state: str) -> Dict[str, Any]:
        imported = outcome.imported_target_nos
        result: Dict[str, Any] = {
            "recovery_id": plan.recovery_id,
            "state_tag": state,
            "receipt": outcome.receipt.as_dict(),
            "imported_node_count": len(imported),
            "deferred_bundle_count": len(plan.deferred_set()),
            "already_applied_flag": outcome.already_applied,
        }
        if imported:
            result["first_new_no"] = min(imported)
            result["last_new_no"] = max(imported)
        return result

    def _after_apply(self, plan: MergePlan, outcome: MergeOutcome) -> str:
        """DB 확정 뒤의 별도 단계 — 색인 따라잡기, 확인되면 영수증에 verified."""
        if outcome.receipt.index_state == INDEX_STATE_VERIFIED:
            self._ledger.save(plan.with_state(STATE_VERIFIED))
            return STATE_VERIFIED
        return self._index_stage(plan.with_state(STATE_APPLIED_INDEX_PENDING)).derived_state()

    def _index_stage(self, plan: MergePlan) -> MergePlan:
        """적용된 건의 색인 확인 — 들인 번호를 앉힌 뒤 전량이 덮였으면 verified.

        적용 직후에도, 응답이 유실된 뒤의 조회에서도 같은 걸음이다. 못 확인하면
        applied_index_pending 으로 남고 다음 조회가 다시 시도한다.
        """
        imported = [target for _, target in plan.mapping.imported()]
        # 적용은 대면을 지나지 않는 대량 쓰기라, 들인 번호를 이름해 색인에 앉힌다(판 열 폴링은 은퇴했다).
        failed = () if self._catchup is None else (*self._catchup.catch_up(), *self._catchup.absorb_written(imported))
        covered = all(self._indexer.covers(no) for no in imported)
        state = STATE_APPLIED_INDEX_PENDING
        if not failed and covered:
            try:
                if self._submission.run(GET, MarkIndexedOp(plan.recovery_id)):
                    state = STATE_VERIFIED
            except SurfaceRejection:
                logger.error(
                    "recovery %s — the index is filled but the receipt could not be marked; "
                    "the next get_recovery_merge retries",
                    plan.recovery_id,
                )
        else:
            logger.error(
                "recovery %s — applied to the store but the index is not confirmed yet "
                "(%d catch-up notices, covered=%s); state stays applied_index_pending",
                plan.recovery_id,
                len(failed),
                covered,
            )
        settled = plan.with_state(state)
        self._ledger.save(settled)
        return settled

    def _reconciled(self, plan: MergePlan) -> MergePlan:
        """영수증이 적용의 정본이다 — 계획 파일의 상태를 그에 맞춘다.

        commit 뒤 계획 파일을 고치기 전에 프로세스가 죽으면 파일은 ready 인데
        저장소에는 영수증이 있다. 그 어긋남을 여기서 loud 로 고치고 저장한다 —
        조회·결정·재계획 어느 진입도 낡은 ready 를 보지 않는다.
        """
        receipt = self._read_ctx.recovery().receipt_of(plan.recovery_id)
        if receipt is None:
            return plan
        state = STATE_VERIFIED if receipt.index_state == INDEX_STATE_VERIFIED else STATE_APPLIED_INDEX_PENDING
        if plan.state == state:
            return plan
        logger.error(
            "recovery %s — the plan file says %r but the store holds a receipt (%s); "
            "the receipt wins and the plan file is corrected",
            plan.recovery_id,
            plan.state,
            receipt.index_state,
        )
        settled = plan.with_state(state)
        self._ledger.save(settled)
        return settled

    def _merge_rejection(self, surface: str, recovery_id: str, plan: MergePlan, why: MergeRefused) -> SurfaceRejection:
        values = dict(why.values)
        if why.reason == REFUSE_STALE_PLAN:
            return SurfaceRejection(
                surface,
                Refusal(
                    case="stale_plan",
                    values={
                        "tool": PLAN,
                        "arguments": {"source_name": plan.source_name, "scope_root_nos": list(plan.scope_roots), "policy_id": plan.policy.policy_id},
                        "reason_tag": REASON_STALE_PLAN,
                        "recovery_id": recovery_id,
                        "detail": str(values.get("detail", "")),
                    },
                ),
            )
        if why.reason == REFUSE_NOT_READY:
            return SurfaceRejection(
                surface,
                Refusal(
                    case="plan_not_ready",
                    values={"tool": DECIDE, "arguments": {"recovery_id": recovery_id, "plan_version": plan.plan_version}, "recovery_id": recovery_id, "detail": f"state {values.get('actual')}"},
                ),
            )
        if why.reason == REFUSE_CHILD_CAP:
            # 실행기의 MergeRefused 는 자리 목록을 싣는다 — 목록이 아니면 멈춘다.
            raw_places = values.get("places")
            if not isinstance(raw_places, list):
                raise TypeError(f"refusal places {raw_places!r} is not a list of places")
            places: List[Dict[str, Any]] = raw_places
            logger.error("recovery apply refused for %s — child cap at %s", recovery_id, places)
            return SurfaceRejection(
                surface,
                Refusal(
                    case="children_at_cap_apply",
                    values={
                        "reason_tag": REASON_CHILDREN_AT_CAP,
                        "recovery_id": recovery_id,
                        "node_nos": [one["parent_no"] for one in places],
                        "detail": "; ".join(
                            f"{one['parent_no']} {one['stage']}: {one['before']} -> {one['after']}" for one in places
                        ),
                    },
                ),
            )
        if why.reason == REFUSE_PLAN_DIGEST:
            return SurfaceRejection(
                surface,
                Refusal(
                    case="plan_digest_mismatch",
                    values={"argument_name": "plan_digest", "expected": values.get("expected"), "actual": values.get("actual"), "recovery_id": recovery_id},
                ),
            )
        reason_tag = {
            REFUSE_MAPPING_CONFLICT: REASON_MAPPING_CONFLICT,
            REFUSE_UNSUPPORTED_HISTORY: REASON_UNSUPPORTED_HISTORY,
        }.get(why.reason, REASON_MAPPING_CONFLICT)
        fixed: Dict[str, Any] = {"reason_tag": reason_tag, "recovery_id": recovery_id, "detail": str(values.get("detail", why.reason))}
        if "node_no" in values:
            fixed["node_no"] = values["node_no"]
        if "node_nos" in values:
            # 실행기의 MergeRefused 는 번호 목록을 싣는다 — 목록이 아니면 list 처럼 멈춘다.
            node_nos = values["node_nos"]
            if not isinstance(node_nos, Iterable):
                raise TypeError(f"refusal node_nos {node_nos!r} is not a list of numbers")
            fixed["node_nos"] = list(node_nos)
        case = (
            "unsupported_history_apply"
            if why.reason == REFUSE_UNSUPPORTED_HISTORY
            else "mapping_conflict_apply"
        )
        return SurfaceRejection(surface, Refusal(case=case, values=fixed))

    # ------------------------------------------------------------ 출처

    def get_recovery_origin(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        notices = self._notices()
        try:
            request = ORIGIN_SHAPE.accept(payload)
            node_no = request.integer("node_no")
            rows = self._read_ctx.recovery().provenance_of_target(node_no)
            names = self._source_names_by_id()
            origins = [
                {**row.as_dict(), "source_name": names.get(row.source_id)}
                for row in rows
            ]
            state = "none"
            if rows:
                state = "imported" if any(row.kind == "imported" for row in rows) else "corresponded"
            return answered(ORIGIN, {"node_no": node_no, "origin_state_tag": state, "origins": origins}, notices)
        except SurfaceRejection as rejection:
            return refused(ORIGIN, surface_rejection_dict(rejection), notices)

    def _source_names_by_id(self) -> Dict[str, str]:
        found: Dict[str, str] = {}
        for name in self._registry.names():
            try:
                found[self._registry.record(name).source_id] = name
            except (SourceUnknown, ValueError, OSError):
                continue
        return found

    # ------------------------------------------------------------ 내부

    def _notices(self) -> Tuple[Notice, ...]:
        catchup = () if self._catchup is None else self._catchup.catch_up()
        return (*catchup, *self._expiry.notices())

    def _source(self, surface: str, name: str) -> Tuple[Any, SourceSnapshot]:
        try:
            return self._registry.snapshot(name)
        except SourceUnknown:
            raise SurfaceRejection(
                surface,
                Refusal(
                    case="source_not_added",
                    values={"argument_name": "source_name", "expected": list(self._registry.names()), "actual": name},
                ),
            ) from None
        except ValueError as bad:
            raise SurfaceRejection(
                surface,
                Refusal(case="source_name_invalid", values={"argument_name": "source_name", "expected": "a plain name", "actual": name, "detail": str(bad)}),
            ) from None

    def _closure(self, snapshot: SourceSnapshot, roots: Tuple[int, ...]) -> ScopeClosure:
        try:
            return ScopeClosure(snapshot, roots)
        except KeyError as missing:
            raise SurfaceRejection(
                PLAN,
                Refusal(
                    case="scope_root_absent",
                    values={"argument_name": "scope_root_nos", "node_no": int(missing.args[0]), "node_state": NODE_STATE_ABSENT, "expected": "a node of the source other than 0"},
                ),
            ) from None

    def _loaded(self, surface: str, recovery_id: str) -> MergePlan:
        try:
            plan = self._ledger.load(recovery_id)
        except ValueError:
            plan = None
        if plan is None:
            raise SurfaceRejection(
                surface,
                Refusal(
                    case="recovery_unknown",
                    values={"argument_name": "recovery_id", "expected": list(self._ledger.recovery_ids()), "actual": recovery_id},
                ),
            )
        return self._reconciled(plan)

    def _plan_dict(self, plan: MergePlan, budget: ReviewBudget, with_bundles: bool) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "recovery_id": plan.recovery_id,
            "plan_version": plan.plan_version,
            "plan_digest": plan.digest(),
            "state_tag": plan.derived_state(),
            "source_id": plan.source_id,
            "source_name": plan.source_name,
            "counts": plan.counts(),
            "budget": budget.consumption(plan.policy),
        }
        if plan.definition_change:
            result["definition_change"] = dict(plan.definition_change)
        if plan.stage_questions:
            result["stage_questions"] = [dict(one) for one in plan.stage_questions]
        if with_bundles:
            result["bundles"] = [self._bundle_row(plan, one) for one in plan.bundles]
        return result

    @staticmethod
    def _bundle_row(plan: MergePlan, bundle: Bundle) -> Dict[str, Any]:
        row: Dict[str, Any] = {
            "bundle_id": bundle.bundle_id,
            "top_no": bundle.top_no,
            "member_count": len(bundle.member_nos),
            "depth": bundle.depth,
            "classification_tag": bundle.classification,
            "reason_tag": bundle.reason_tag,
            "stage_counts": {plan.spoken(one): count for one, count in bundle.stage_counts.items()},
            "boundary_count": len(bundle.boundary),
            "similarity": {
                key: bundle.similarity[key]
                for key in ("top_max", "member_max", "related_count", "candidates")
                if key in bundle.similarity
            },
        }
        if bundle.decision is not None:
            row["decision_tag"] = bundle.decision.decision_tag
        if bundle.detail:
            row["detail"] = bundle.detail
        if bundle.stage_differences:
            row["stage_differences"] = [dict(one) for one in bundle.stage_differences]
        return row


__all__ = [
    "APPLY_SHAPE",
    "DECIDE_SHAPE",
    "GET_SHAPE",
    "ORIGIN_SHAPE",
    "PLAN_SHAPE",
    "REHEARSE_SHAPE",
    "RecoverySurface",
]
