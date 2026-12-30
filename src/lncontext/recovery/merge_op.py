"""MergeOp — 확정된 계획을 **한 트랜잭션**으로 적용한다.

라이터 큐에 담기는 전용 op 다. 라이터가 ``BEGIN IMMEDIATE`` 로 쓰기 잠금을 선두에
잡은 뒤 이 op 이 하는 일은 차례로:

1. **재검증** — 영수증(같은 건·같은 계획이면 그 결과를 돌려주고 끝 · 같은 건·다른
   계획이면 거절) · 대상 지문(사건 열 끝·번호 공간이 계획과 같은가 → 아니면
   ``stale_plan`` · 대상 무변경) · 원본 digest(등록부의 지금 원본이 계획의 원본인가) ·
   편입 항목의 층 태그·처분이 대상 어휘 안인가 · 편입할 원본 번호가 이미 출처
   대응에 없는가(``mapping_conflict``).
2. **눕히기** — 원본 birth 순으로 판 전량(번호·근거 매듭은 대응표로 번역, 본문·요지·
   digest·판 서수·처분·사유·시각·작성자는 그대로) → 파생(생성·현재 부모 번역) →
   인용(그때-판 서수 보존) → 인용의 역할 사건(역할·시각 보존) →
   병립(속성·근거 번역) → 이행 사건(사유·시각 보존) →
   검토자가 고른 상위로의 재배치(별도 이행 사건) → 출처 대응 → 영수증(색인 대기).
3. **파생 상태 표** — 편입 항목의 사슬을 되세운다(많으면 전량 재구축).
4. **자식 상한** — 이 병합으로 자식을 얻은 기존 node 마다, 얻은 자식의 stage 마다 결과로 센다.
   그 자리가 상한(8)을 넘으면 ``children_at_cap`` 이다. 병합 전에 이미 넘던 자리라도 이 병합이
   늘리지 않았으면 거절하지 않는다.
5. commit. 어느 검증이든 실패하면 전부 rollback 이고 대상은 그대로다.

예약 원장은 옮기지 않는다 — 원본의 열린 초안은 대상에서 활성화되지 않고 원본
보관물에 비활성으로 남는다. 색인은 이 op 밖의 별도 단계다.

★**예행**(*rehearse*): 같은 op 이 같은 잠금 아래 같은 재검증과 같은 눕히기를 끝까지
돌리고 **commit 대신 rollback** 한다. 거절은 실제와 똑같이 나가고, 결과(계수·새
번호 범위)는 실제로 눕혀 본 것에서 나온다 — 대상에는 아무것도 남지 않는다.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.recovery_store import (
    INDEX_STATE_PENDING,
    ProvenanceRow,
    ReceiptRow,
)
from lncontext.body.schema import (
    COVERAGE_CLAIM_EVENT_TABLE,
    WORK_DEFERRAL_EVENT_TABLE,
    WORK_DISPOSITION_EVENT_TABLE,
    WORK_PRIORITY_EVENT_TABLE,
    INDEX_STATE_VERIFIED,
    PROVENANCE_CORRESPONDED,
    PROVENANCE_IMPORTED,
)
from lncontext.body.stage_definition import definition_from_text
from lncontext.body.stage_definition_apply import lay_definition
from lncontext.body.write_checks import WriteChecks
from lncontext.body.migration_event import CAUSE_RELOCATION
from lncontext.recovery.merge_plan import (
    STATE_READY,
    MergePlan,
)
from lncontext.recovery.source_snapshot import SourceSnapshot
from lncontext.recovery.stage_matching import StageAnswer
from lncontext.store.durable_context import DurableContext

logger = logging.getLogger(__name__)

# 적용 거절의 사유 — 표면이 거절 코드로 옮긴다.
REFUSE_STALE_PLAN = "stale_plan"
REFUSE_MAPPING_CONFLICT = "mapping_conflict"
REFUSE_UNSUPPORTED_HISTORY = "unsupported_history"
REFUSE_NOT_READY = "plan_not_ready"
REFUSE_PLAN_DIGEST = "plan_digest_mismatch"
REFUSE_CHILD_CAP = "children_at_cap"


class MergeRefused(Exception):
    """적용을 하지 않았다 — 사유와 값. 대상은 그대로다."""

    def __init__(self, reason: str, values: Optional[Dict[str, object]] = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.values = dict(values or {})


@dataclass(frozen=True)
class MergeOutcome:
    """적용의 결과 — 새로 적용했든 이미 적용돼 있었든 영수증 하나."""

    receipt: ReceiptRow
    already_applied: bool
    imported_target_nos: Tuple[int, ...]
    # 예행이었나 — 참이면 영수증은 «눕혀 봤더니 이랬다»이고 대상에는 남지 않았다.
    rehearsed: bool = False


class MergeOp:
    """계획 하나를 적용하는 라이터 op — 검증과 쓰기가 같은 트랜잭션이다."""

    def __init__(
        self,
        plan: MergePlan,
        expected_digest: str,
        snapshot: SourceSnapshot,
        registered_digest: str,
        now: float,
        clock: Callable[[], float] = time.time,
        rehearse: bool = False,
    ) -> None:
        self._plan = plan
        self._expected_digest = expected_digest
        self._snapshot = snapshot
        self._registered_digest = registered_digest
        self._now = now
        self._clock = clock
        self._rehearse = rehearse

    def is_mutation(self) -> bool:
        return True

    # ------------------------------------------------------------ 적용

    def apply(self, ctx: DurableContext) -> MergeOutcome:
        body = BodyContext.of(ctx)
        started = self._clock()
        try:
            outcome = self._apply(body)
            if self._rehearse:
                body.rollback()
                body.follow_definition()
                outcome = MergeOutcome(
                    outcome.receipt, outcome.already_applied, outcome.imported_target_nos, rehearsed=True
                )
            else:
                body.commit()
        except BaseException:
            body.rollback()
            # 되감긴 판에 앉아 있으면 다음 쓰기가 없는 정의로 판정된다.
            body.follow_definition()
            raise
        logger.info(
            "recovery merge %s — %s · %d nodes · %.3fs",
            self._plan.recovery_id,
            "rehearsed (rolled back)" if outcome.rehearsed
            else "already applied" if outcome.already_applied else "applied",
            outcome.receipt.node_count,
            self._clock() - started,
        )
        return outcome

    def _apply(self, body: BodyContext) -> MergeOutcome:
        plan = self._plan
        recovery = body.recovery()
        digest = plan.digest()
        if digest != self._expected_digest:
            raise MergeRefused(REFUSE_PLAN_DIGEST, {"expected": digest, "actual": self._expected_digest})
        standing = recovery.receipt_of(plan.recovery_id)
        if standing is not None:
            if standing.plan_digest == digest:
                return MergeOutcome(standing, True, self._imported_targets())
            raise MergeRefused(
                REFUSE_MAPPING_CONFLICT,
                {"recovery_id": plan.recovery_id, "detail": "another plan of this recovery was already applied"},
            )
        if plan.derived_state() != STATE_READY:
            raise MergeRefused(REFUSE_NOT_READY, {"expected": STATE_READY, "actual": plan.derived_state()})
        if self._snapshot.digest() != plan.snapshot_digest or self._registered_digest != plan.snapshot_digest:
            raise MergeRefused(
                REFUSE_STALE_PLAN,
                {"detail": "the registered source snapshot is not the one the plan was built on"},
            )
        fingerprint = recovery.fingerprint()
        if fingerprint != plan.target_fingerprint:
            raise MergeRefused(
                REFUSE_STALE_PLAN,
                {"detail": "the target store changed after the plan was built", "expected": plan.target_fingerprint.as_dict(), "actual": fingerprint.as_dict()},
            )
        imported = plan.mapping.imported()
        if imported and imported[0][1] <= fingerprint.largest_number:
            raise MergeRefused(REFUSE_STALE_PLAN, {"detail": "the number space moved past the plan's first new number"})
        self._lay_definition(body)
        self._check_vocabulary(body, imported)
        self._check_provenance(body, imported)
        counts = self._lay(body, imported)
        self._lay_provenance(body, imported)
        receipt = ReceiptRow(
            recovery_id=plan.recovery_id,
            plan_digest=digest,
            source_id=plan.source_id,
            mapping_digest=plan.mapping.digest(),
            node_count=len(imported),
            revision_count=counts["revisions"],
            citation_count=counts["citations"],
            parallel_count=counts["parallels"],
            migration_count=counts["migrations"],
            applied_at=self._now,
            index_state=INDEX_STATE_PENDING,
        )
        recovery.add_receipt(receipt)
        new_numbers = [target for _, target in imported]
        # 파생 상태 표는 전량 재구축이다 — 사슬 되세우기는 «영향 노드 하나»의 문이고,
        # 여기서는 가지 통째가 한 번에 서므로 아래에서 위로 세워도 아직 없는 형제
        # 행이 구조 위배 로그를 낸다. 전량은 그 계산 하나로 조용히 정확하다.
        if new_numbers:
            body.tree_state().rebuild()
        self._check_child_caps(body, fingerprint.largest_number, new_numbers)
        return MergeOutcome(receipt, False, tuple(new_numbers))

    @staticmethod
    def _check_child_caps(body: BodyContext, largest_before: int, new_numbers: Sequence[int]) -> None:
        """병합이 기존 node 아래 늘린 같은 stage 자식이 상한을 넘었으면 거절한다 — 커밋 전, 결과로 센다."""
        process = body.process_definition()
        projection = body.projection()
        edges = body.edges()
        gained: Dict[Tuple[int, str], List[int]] = {}
        for number in new_numbers:
            pair = edges.derivation_of(number)
            tag = projection.stage_tag_of(number)
            if pair is None or pair.current_parent is None or tag is None:
                continue
            if pair.current_parent <= largest_before:
                gained.setdefault((pair.current_parent, tag), []).append(number)
        checks = WriteChecks(process, projection, body.items(), edges)
        places: List[Dict[str, Any]] = []
        for (parent_no, tag), added in sorted(gained.items()):
            after = checks.same_stage_children(parent_no, tag)
            counted = [one for one in added if one in after]
            # 병합이 그 자리의 수를 늘렸을 때만 — 늘린 자식 하나를 «옮겨 오는 것»으로 두고 나머지를 센다.
            if not counted or checks.child_cap_refusal(parent_no, tag, "plan_digest", moving_no=counted[0]) is None:
                continue
            places.append({"parent_no": parent_no, "stage": process.name_of(tag),
                           "before": len(after) - len(counted), "after": len(after)})
        if places:
            logger.error("recovery merge — %d parents would hold more children of one stage than a parent may: %s",
                         len(places), places)
            raise MergeRefused(REFUSE_CHILD_CAP, {"places": places})

    def _lay_definition(self, body: BodyContext) -> None:
        """계획이 더하는 정의의 판 — node 와 같은 트랜잭션이다. 바탕 판이 달라졌으면 낡은 계획이다."""
        plan = self._plan
        standing = body.stage_definitions().latest_no()
        if standing != plan.definition_revision_no:
            raise MergeRefused(
                REFUSE_STALE_PLAN,
                {"detail": f"the stage definition stands at revision {standing}, not at the plan's {plan.definition_revision_no}"},
            )
        if plan.definition_text:
            lay_definition(
                body, definition_from_text(plan.definition_text), plan.definition_revision_no, self._now,
                f"recovery merge {plan.recovery_id}",
            )

    # ------------------------------------------------------------ 검증

    def _check_vocabulary(self, body: BodyContext, imported: Tuple[Tuple[int, int], ...]) -> None:
        process = body.process_definition()
        for source_no, _ in imported:
            for revision in self._snapshot.revisions_of(source_no):
                if revision.stage_tag is not None and not process.is_known(revision.stage_tag):
                    raise MergeRefused(
                        REFUSE_UNSUPPORTED_HISTORY,
                        {"node_no": source_no, "detail": f"stage tag {revision.stage_tag!r} is outside the target vocabulary"},
                    )
                if revision.disposition is not None and revision.disposition not in process.disposition_vocabulary():
                    raise MergeRefused(
                        REFUSE_UNSUPPORTED_HISTORY,
                        {"node_no": source_no, "detail": f"verdict {revision.disposition!r} is outside the target vocabulary"},
                    )

    def _check_provenance(self, body: BodyContext, imported: Tuple[Tuple[int, int], ...]) -> None:
        standing = {row.source_no: row for row in body.recovery().provenance_of_source(self._plan.source_id)}
        clash = [source_no for source_no, _ in imported if source_no in standing]
        if clash:
            raise MergeRefused(
                REFUSE_MAPPING_CONFLICT,
                {"node_nos": clash, "detail": "these source nodes were already brought into this store"},
            )
        for source_no, target_no in self._plan.mapping.corresponded():
            row = standing.get(source_no)
            if row is not None and row.target_no != target_no:
                raise MergeRefused(
                    REFUSE_MAPPING_CONFLICT,
                    {"node_no": source_no, "expected": row.target_no, "actual": target_no},
                )

    # ------------------------------------------------------------ 눕히기

    def _lay(self, body: BodyContext, imported: Tuple[Tuple[int, int], ...]) -> Dict[str, int]:
        mapping = self._plan.mapping
        items = body.items()
        edges = body.edges()
        recovery = body.recovery()
        translate = mapping.target_of
        member_set = {source_no for source_no, _ in imported}

        def required(no: int, what: str) -> int:
            found = translate(no)
            if found is None:
                raise MergeRefused(
                    REFUSE_MAPPING_CONFLICT,
                    {"node_no": no, "detail": f"{what} has no correspondence in the plan"},
                )
            return found

        counts = {"revisions": 0, "citations": 0, "parallels": 0, "migrations": 0}
        for revision in self._snapshot.all_revisions_by_birth(member_set):
            items.append_revision(
                birth=body.birth_issuer().issue(),
                item_no=required(revision.item_no, "node"),
                verb=revision.verb,
                gist=revision.gist,
                body=revision.body,
                body_digest=bytes.fromhex(revision.body_digest),
                captured_at=revision.captured_at,
                actor=revision.actor,
                # 원본 판의 호출자 key 를 그대로 옮긴다 — 병합한 호출자가 아니다.
                caller_key=revision.caller_key,
                stage_tag=revision.stage_tag,
                knot_ref=None if revision.knot_ref is None else required(revision.knot_ref, "grounding node"),
                disposition=revision.disposition,
                note=revision.note,
            )
            counts["revisions"] += 1
        for source_no, target_no in imported:
            pair = self._snapshot.derivation_of(source_no)
            if pair is None:
                raise MergeRefused(REFUSE_UNSUPPORTED_HISTORY, {"node_no": source_no, "detail": "no derivation"})
            recovery.restore_derivation(
                target_no,
                required(pair.born_parent, "born parent"),
                required(pair.current_parent, "current parent"),
            )
        roles = body.citation_roles()
        citation_seq_of: Dict[int, int] = {}
        for citation in self._snapshot.citations():
            if citation.from_no not in member_set:
                continue
            from_no = required(citation.from_no, "node")
            to_no = required(citation.to_no, "cited node")
            edges.add_citation(
                from_no=from_no,
                to_no=to_no,
                target_ordinal=citation.target_ordinal,
                at=citation.at,
            )
            # 방금 누운 인용의 대상 쪽 순번 — 역할 사건이 원본 순번 대신 가리킬 자리.
            citation_seq_of[citation.seq] = roles.citations_between(
                from_no, to_no
            )[-1].seq
            counts["citations"] += 1
        # related 연결 — 인용과 같이 답한 쪽이 편입될 때 함께 온다.
        laid_related = 0
        for link in self._snapshot.related_links():
            if link.from_no not in member_set:
                continue
            edges.add_related(
                from_no=required(link.from_no, "node"),
                to_no=required(link.to_no, "related node"),
                target_ordinal=link.target_ordinal,
                at=link.at,
            )
            laid_related += 1
        if laid_related:
            logger.info(
                "recovery merge %s — %d related links carried over",
                self._plan.recovery_id,
                laid_related,
            )
        # 인용의 역할 사건 — 판 결속은 인용이 이미 나른다(새긴 판 그대로).
        laid_roles = 0
        for role in self._snapshot.citation_roles():
            target_seq = citation_seq_of.get(role.citation_seq)
            if target_seq is None:
                continue  # 편입하지 않은 항목의 인용 — 그 사건도 원본에 남는다.
            roles.append(target_seq, role.role, role.at)
            laid_roles += 1
        if laid_roles:
            logger.info(
                "recovery merge %s — %d citation role events carried over",
                self._plan.recovery_id,
                laid_roles,
            )
        self._lay_work_ledgers(body, translate, member_set)
        for parallel in self._snapshot.parallels():
            if parallel.from_no not in member_set:
                continue
            edges.add_parallel(
                from_no=required(parallel.from_no, "node"),
                to_no=required(parallel.to_no, "parallel node"),
                attr=parallel.attr,
                ground_knot=None if parallel.ground_knot is None else required(parallel.ground_knot, "ground"),
                at=parallel.at,
            )
            counts["parallels"] += 1
        for migration in self._snapshot.migrations():
            if migration.child_no not in member_set:
                continue
            recovery.restore_migration(
                child_no=required(migration.child_no, "node"),
                old_parent=required(migration.old_parent, "old parent"),
                new_parent=required(migration.new_parent, "new parent"),
                cause=migration.cause,
                ground_from=None if migration.ground_from is None else required(migration.ground_from, "ground"),
                ground_to=None if migration.ground_to is None else required(migration.ground_to, "ground"),
                reason=migration.reason,
                at=migration.at,
            )
            counts["migrations"] += 1
        # 검토자가 고른 상위로 — 원본 이력을 다 옮긴 **뒤**의 재배치 사건이다.
        for relocation in self._plan.relocations:
            top = required(relocation.source_top_no, "node")
            pair = self._snapshot.derivation_of(relocation.source_top_no)
            old_parent = required(pair.current_parent, "current parent") if pair else 0
            recovery.restore_migration(
                child_no=top,
                old_parent=old_parent,
                new_parent=relocation.target_parent_no,
                cause=CAUSE_RELOCATION,
                ground_from=None,
                ground_to=None,
                reason=f"recovery merge {self._plan.recovery_id}: {relocation.reason_text}",
                at=self._now,
            )
            recovery.relocate_top(top, relocation.target_parent_no)
            counts["migrations"] += 1
        return counts

    def _lay_work_ledgers(
        self,
        body: BodyContext,
        translate: Callable[[int], Optional[int]],
        member_set: set,
    ) -> None:
        """일의 판단 원장 넷을 옮긴다 — 사건의 주인 node가 편입됐을 때만.

        주인은 덮임 신고의 주체 · 처분·우선순위의 node · 먼저 할 것의 waiting이다. 주인이
        편입되지 않은 사건은 원본에 남는다(인용 역할 사건과 같다). 주인은 편입됐는데 다른
        끝(덮인 쪽·남은 형제·후계·first)이 계획에 대응이 없으면 그 사건은 옮기지 못한다 —
        조용히 버리지 않고 error 줄로 건수와 번호를 띄운다.
        """
        ledgers = body.work_ledgers()
        laid = 0
        dropped: List[Tuple[str, int]] = []

        def mapped(numbers: List[int]) -> Optional[List[int]]:
            found = [translate(one) for one in numbers]
            return None if any(one is None for one in found) else [int(one) for one in found if one is not None]

        def rows(table: str) -> Tuple[Mapping[str, Any], ...]:
            return self._snapshot.work_ledger_rows(table)

        for row in rows(COVERAGE_CLAIM_EVENT_TABLE):
            if int(row["claimant_no"]) not in member_set:
                continue
            remaining = [int(one) for one in json.loads(str(row["remaining_nos"]))]
            ends = mapped([int(row["claimant_no"]), int(row["covered_no"]), *remaining])
            if ends is None:
                dropped.append((COVERAGE_CLAIM_EVENT_TABLE, int(row["seq"])))
                continue
            ledgers.append_coverage_claim(ends[1], ends[0], str(row["scope_tag"]), ends[2:], float(row["at"]))
            laid += 1
        for row in rows(WORK_DISPOSITION_EVENT_TABLE):
            if int(row["node_no"]) not in member_set:
                continue
            successor = row.get("successor_no")
            ends = mapped([int(row["node_no"]), *([] if successor is None else [int(successor)])])
            if ends is None:
                dropped.append((WORK_DISPOSITION_EVENT_TABLE, int(row["seq"])))
                continue
            ledgers.append_disposition(
                ends[0],
                str(row["disposition_tag"]),
                None if row.get("reason_text") is None else str(row["reason_text"]),
                ends[1] if successor is not None else None,
                float(row["at"]),
            )
            laid += 1
        for row in rows(WORK_PRIORITY_EVENT_TABLE):
            if int(row["node_no"]) not in member_set:
                continue
            ends = mapped([int(row["node_no"])])
            assert ends is not None  # 편입된 node는 언제나 대응이 있다.
            ledgers.append_priority(ends[0], str(row["priority_tag"]), float(row["at"]))
            laid += 1
        for row in rows(WORK_DEFERRAL_EVENT_TABLE):
            if int(row["waiting_no"]) not in member_set:
                continue
            ends = mapped([int(row["waiting_no"]), int(row["first_no"])])
            if ends is None:
                dropped.append((WORK_DEFERRAL_EVENT_TABLE, int(row["seq"])))
                continue
            ledgers.append_deferral(ends[0], ends[1], str(row["action_tag"]), float(row["at"]))
            laid += 1
        if laid:
            logger.info(
                "recovery merge %s — %d work ledger events carried over",
                self._plan.recovery_id,
                laid,
            )
        if dropped:
            logger.error(
                "recovery merge %s — %d work ledger events were not carried: "
                "their other end has no correspondence in the plan (table, "
                "source seq) %s",
                self._plan.recovery_id,
                len(dropped),
                dropped,
            )

    def _lay_provenance(self, body: BodyContext, imported: Tuple[Tuple[int, int], ...]) -> None:
        recovery = body.recovery()
        standing = {row.source_no for row in recovery.provenance_of_source(self._plan.source_id)}
        for source_no, target_no in imported:
            recovery.add_provenance(
                ProvenanceRow(self._plan.source_id, source_no, target_no, self._plan.recovery_id, PROVENANCE_IMPORTED)
            )
        for source_no, target_no in self._plan.mapping.corresponded():
            if source_no in standing:
                continue
            recovery.add_provenance(
                ProvenanceRow(self._plan.source_id, source_no, target_no, self._plan.recovery_id, PROVENANCE_CORRESPONDED)
            )

    def _imported_targets(self) -> Tuple[int, ...]:
        return tuple(target for _, target in self._plan.mapping.imported())


class KeepStageAnswersOp:
    """원본의 stage 글자에 사람이 준 답을 남기는 작은 op."""

    def __init__(self, source_name: str, answers: Sequence[StageAnswer], now: float, answered_by: Optional[str]) -> None:
        self._source_name = source_name
        self._answers = tuple(answers)
        self._now = now
        self._answered_by = answered_by

    def is_mutation(self) -> bool:
        return True

    def apply(self, ctx: DurableContext) -> bool:
        body = BodyContext.of(ctx)
        try:
            for one in self._answers:
                body.recovery().add_stage_answer(
                    self._source_name, one.source_word, one.stage_id, one.entry_name, self._now, self._answered_by,
                )
            body.commit()
        except BaseException:
            body.rollback()
            raise
        logger.info("recovery source %s — %d stage answer(s) kept", self._source_name, len(self._answers))
        return True


class MarkIndexedOp:
    """색인 반영이 확인된 영수증에 ``verified`` 를 놓는 작은 op — 별도 단계다."""

    def __init__(self, recovery_id: str) -> None:
        self._recovery_id = recovery_id

    def is_mutation(self) -> bool:
        return True

    def apply(self, ctx: DurableContext) -> bool:
        body = BodyContext.of(ctx)
        try:
            marked = body.recovery().set_index_state(self._recovery_id, INDEX_STATE_VERIFIED)
            body.commit()
        except BaseException:
            body.rollback()
            raise
        return marked


__all__ = [
    "MarkIndexedOp",
    "MergeOp",
    "MergeOutcome",
    "MergeRefused",
    "REFUSE_CHILD_CAP",
    "REFUSE_MAPPING_CONFLICT",
    "REFUSE_NOT_READY",
    "REFUSE_PLAN_DIGEST",
    "REFUSE_STALE_PLAN",
    "REFUSE_UNSUPPORTED_HISTORY",
]
