"""MergePlan — 복구 건 하나의 **영속 계획**.

계획에 굳는 것: 스냅샷 digest · 대상 지문 · 복구 범위(뿌리들) · 정책 한 벌 · 묶음마다
분류와 근거·경계 간선·유사도 요약·결정 · 번호 대응표 · 상위 재배치 목록. 계획 digest 는
이 전부의 정규 JSON 위에 서고(상태 칸은 뺀다 — 상태는 계획의 내용이 아니라 그
내용에 대해 일어난 일이다), 적용은 그 digest 하나로만 받는다.

★**recovery_id 는 (출처, 뿌리들)의 함수**다: 같은 원본 범위의 계획을 다시 만들어도
같은 건이고, 그래서 검토 예산(:mod:`review_frontier`)이 «재생성으로 초기화»될 자리가
없다. 계획 판(``plan_version``)만 오른다.

★**bundle_id 는 (상위, 구성원)의 함수**다: 재계획에서 같은 묶음이 같은 이름으로
서서, 이미 낸 결정이 그 묶음에 그대로 남는다.

디스크 자리는 ``.ln_context/recovery/runs/<recovery_id>/`` 이고 파일은 둘 — 계획과
예산 소비. 쓰기는 임시 파일 + rename 이라 반쯤 쓰인 계획이 읽히지 않는다.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple

from lncontext.body.stage_definition import is_stage_id
from lncontext.body.stage_id import StageId
from lncontext.body.recovery_store import TargetFingerprint
from lncontext.recovery.number_mapping import NumberMapping
from lncontext.recovery.policy import RecoveryPolicy
from lncontext.recovery.source_registry import recovery_root
from lnportableio.replacing_file import DURABILITY_NONE, MODE_FROM_UMASK, replace_text
from lnportableio.text_file import read_text

logger = logging.getLogger(__name__)

RUNS_DIRECTORY_NAME = "runs"
PLAN_NAME = "plan.json"
BUDGET_NAME = "budget.json"
PLAN_FORMAT_VERSION = 1

# 묶음의 분류 넷.
CLASS_INDEPENDENT = "independent"
CLASS_IDENTICAL = "identical"
CLASS_REVIEW = "review"
CLASS_DEFERRED = "deferred"
CLASSIFICATIONS: Tuple[str, ...] = (
    CLASS_INDEPENDENT,
    CLASS_IDENTICAL,
    CLASS_REVIEW,
    CLASS_DEFERRED,
)

# 분류의 근거 — 응답의 reason_tag.
REASON_NO_RELATED_CANDIDATE = "no_related_candidate"
REASON_IDENTICAL_HISTORY = "identical_history"
REASON_RELATED_CANDIDATES = "related_candidates"
REASON_INDEPENDENCE_UNCONFIRMED = "independence_unconfirmed"
REASON_STAGE_TRANSITION_INVALID = "stage_transition_invalid"
# 같은 식별자인데 두 저장소의 정의가 다르다, 옛 글자가 아직 이어지지 않았다.
REASON_STAGE_DEFINITION_DIFFERS = "stage_definition_differs"
REASON_STAGE_UNANSWERED = "stage_unanswered"
REASON_PARENT_UNRESOLVED = "parent_unresolved"
REASON_SCOPE_DEPENDENCY = "scope_dependency"
REASON_EMBEDDING_UNAVAILABLE = "embedding_unavailable"
REASON_REVIEW_BUDGET_EXHAUSTED = "review_budget_exhausted"
REASON_SPLIT = "split_into_children"
REASON_DECIDED_DEFER = "deferred_by_decision"

# 검토 결정 넷.
DECISION_ADD_UNDER = "add_under"
DECISION_REUSE_IDENTICAL = "reuse_identical"
DECISION_SPLIT = "split"
DECISION_DEFER = "defer"
DECISIONS: Tuple[str, ...] = (
    DECISION_ADD_UNDER,
    DECISION_REUSE_IDENTICAL,
    DECISION_SPLIT,
    DECISION_DEFER,
)

# 복구 건의 상태.
STATE_NEEDS_REVIEW = "needs_review"
STATE_READY = "ready"
STATE_DEFERRED = "deferred"
STATE_APPLIED_INDEX_PENDING = "applied_index_pending"
STATE_VERIFIED = "verified"
STATES: Tuple[str, ...] = (
    STATE_NEEDS_REVIEW,
    STATE_READY,
    STATE_DEFERRED,
    STATE_APPLIED_INDEX_PENDING,
    STATE_VERIFIED,
)
APPLIED_STATES: Tuple[str, ...] = (STATE_APPLIED_INDEX_PENDING, STATE_VERIFIED)


def recovery_id_of(source_id: str, roots: Tuple[int, ...]) -> str:
    payload = json.dumps([source_id, sorted(roots)], separators=(",", ":"))
    return "rec-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def stage_word(value: str) -> str:
    """계획 파일에서 되읽은 stage — 식별자면 값 객체, 아니면 글자 그대로."""
    return StageId(value) if is_stage_id(value) else value


def bundle_id_of(top_no: int, members: Tuple[int, ...]) -> str:
    payload = json.dumps([top_no, sorted(members)], separators=(",", ":"))
    return "b-" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


@dataclass(frozen=True)
class Decision:
    """검토자가 낸 결정 하나 — 어느 계획 판에서, 무엇을, 왜."""

    decision_tag: str
    plan_version: int
    reason_text: str
    target_parent_no: Optional[int] = None
    evidence_nos: Tuple[int, ...] = ()

    def as_dict(self) -> Dict[str, Any]:
        return {
            "decision_tag": self.decision_tag,
            "plan_version": self.plan_version,
            "reason_text": self.reason_text,
            "target_parent_no": self.target_parent_no,
            "evidence_nos": list(self.evidence_nos),
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "Decision":
        return cls(
            decision_tag=str(raw["decision_tag"]),
            plan_version=int(raw["plan_version"]),
            reason_text=str(raw["reason_text"]),
            target_parent_no=None if raw.get("target_parent_no") is None else int(raw["target_parent_no"]),
            evidence_nos=tuple(int(one) for one in raw.get("evidence_nos", ())),
        )


@dataclass(frozen=True)
class Bundle:
    """묶음 하나 — 상위 접점과 그 아래, 분류와 근거, 결정."""

    bundle_id: str
    top_no: int
    member_nos: Tuple[int, ...]
    depth: int
    classification: str
    reason_tag: str
    stage_counts: Dict[str, int] = field(default_factory=dict)
    boundary: Tuple[Dict[str, Any], ...] = ()
    similarity: Dict[str, Any] = field(default_factory=dict)
    identical_target_by_no: Dict[int, int] = field(default_factory=dict)
    source_parent_no: Optional[int] = None
    parent_bundle_id: Optional[str] = None
    decision: Optional[Decision] = None
    detail: str = ""
    # 뜻이 다른 stage 마다 두 쪽의 다른 칸 — 보류 사유 stage_definition_differs 에만 선다.
    stage_differences: Tuple[Dict[str, Any], ...] = ()

    # ------------------------------------------------------------ 판정

    def needs_decision(self) -> bool:
        return self.classification == CLASS_REVIEW and self.decision is None

    def is_imported(self) -> bool:
        """이 묶음의 구성원이 새 번호로 편입되는가."""
        if self.classification == CLASS_INDEPENDENT:
            return True
        return self.decision is not None and self.decision.decision_tag == DECISION_ADD_UNDER

    def is_reused(self) -> bool:
        if self.classification == CLASS_IDENTICAL:
            return True
        return self.decision is not None and self.decision.decision_tag == DECISION_REUSE_IDENTICAL

    def is_deferred(self) -> bool:
        if self.classification == CLASS_DEFERRED:
            return True
        return self.decision is not None and self.decision.decision_tag in (DECISION_DEFER, DECISION_SPLIT)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "bundle_id": self.bundle_id,
            "top_no": self.top_no,
            "member_nos": list(self.member_nos),
            "depth": self.depth,
            "classification_tag": self.classification,
            "reason_tag": self.reason_tag,
            "stage_counts": dict(self.stage_counts),
            "boundary": list(self.boundary),
            "similarity": dict(self.similarity),
            "identical_target_by_no": {str(k): v for k, v in self.identical_target_by_no.items()},
            "source_parent_no": self.source_parent_no,
            "parent_bundle_id": self.parent_bundle_id,
            "decision": None if self.decision is None else self.decision.as_dict(),
            "detail": self.detail,
            "stage_differences": list(self.stage_differences),
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "Bundle":
        return cls(
            bundle_id=str(raw["bundle_id"]),
            top_no=int(raw["top_no"]),
            member_nos=tuple(int(one) for one in raw["member_nos"]),
            depth=int(raw["depth"]),
            classification=str(raw["classification_tag"]),
            reason_tag=str(raw["reason_tag"]),
            # 계획 파일에서 온 글자를 값 객체로 되세운다 — 응답의 출구가 이름으로 적는다.
            stage_counts={stage_word(str(k)): int(v) for k, v in raw.get("stage_counts", {}).items()},
            boundary=tuple(dict(one) for one in raw.get("boundary", ())),
            similarity=dict(raw.get("similarity", {})),
            identical_target_by_no={int(k): int(v) for k, v in raw.get("identical_target_by_no", {}).items()},
            source_parent_no=None if raw.get("source_parent_no") is None else int(raw["source_parent_no"]),
            parent_bundle_id=raw.get("parent_bundle_id"),
            decision=None if raw.get("decision") is None else Decision.from_dict(raw["decision"]),
            detail=str(raw.get("detail", "")),
            stage_differences=tuple(dict(one) for one in raw.get("stage_differences", ())),
        )


@dataclass(frozen=True)
class Relocation:
    """편입한 상위 하나를 검토자가 고른 대상 부모 아래로 — 원본 부모 대응과 다를 때만."""

    source_top_no: int
    target_parent_no: int
    reason_text: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "source_top_no": self.source_top_no,
            "target_parent_no": self.target_parent_no,
            "reason_text": self.reason_text,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "Relocation":
        return cls(int(raw["source_top_no"]), int(raw["target_parent_no"]), str(raw["reason_text"]))


@dataclass(frozen=True)
class MergePlan:
    """복구 건 하나의 계획 전량 — 불변, 바뀌면 새 객체."""

    recovery_id: str
    plan_version: int
    source_id: str
    source_name: str
    snapshot_digest: str
    target_fingerprint: TargetFingerprint
    scope_roots: Tuple[int, ...]
    policy: RecoveryPolicy
    bundles: Tuple[Bundle, ...]
    mapping: NumberMapping
    relocations: Tuple[Relocation, ...]
    state: str
    embedding_generation: str = ""
    receipt: Optional[Dict[str, Any]] = None
    # 이 건에서 낸 결정 전량(묶음 ID → 결정) — 분할로 사라진 묶음의 결정도 여기
    # 남아 재계획마다 다시 적용된다. 묶음에 붙은 결정은 이 표의 부분집합.
    decisions: Dict[str, Decision] = field(default_factory=dict)
    # 원본의 stage 를 대상의 정의에 맞춘 결과 — 바탕 판, 더해질 정의, 이은 글자, 열린 물음.
    definition_revision_no: int = 0
    definition_text: str = ""
    definition_change: Dict[str, Any] = field(default_factory=dict)
    stage_ids_by_word: Dict[str, str] = field(default_factory=dict)
    entering_names: Dict[str, str] = field(default_factory=dict)
    stage_questions: Tuple[Dict[str, Any], ...] = ()

    # ------------------------------------------------------------ 조회

    def spoken(self, stage: Optional[str]) -> Optional[str]:
        """밖에 적는 stage — 들어올 stage 는 들어올 이름이고, 그 밖은 출구가 지금 이름으로 적을 식별자다."""
        if stage is None:
            return None
        return self.entering_names.get(stage, stage)

    def bundle(self, bundle_id: str) -> Optional[Bundle]:
        for one in self.bundles:
            if one.bundle_id == bundle_id:
                return one
        return None

    def review_pending(self) -> Tuple[Bundle, ...]:
        """아직 결정이 없는 검토 묶음 — 상위 접점이 얕은 것부터, 같은 깊이면 번호순."""
        return tuple(
            sorted(
                (one for one in self.bundles if one.needs_decision()),
                key=lambda one: (one.depth, one.top_no),
            )
        )

    def apply_set(self) -> Tuple[Bundle, ...]:
        return tuple(one for one in self.bundles if one.is_imported() or one.is_reused())

    def deferred_set(self) -> Tuple[Bundle, ...]:
        return tuple(one for one in self.bundles if one.is_deferred())

    def imported_nodes(self) -> Tuple[int, ...]:
        return tuple(sorted({no for one in self.bundles if one.is_imported() for no in one.member_nos}))

    def counts(self) -> Dict[str, int]:
        return {
            "bundle_count": len(self.bundles),
            "review_pending_count": len(self.review_pending()),
            "apply_bundle_count": len(self.apply_set()),
            "deferred_bundle_count": len(self.deferred_set()),
            "imported_node_count": len(self.imported_nodes()),
            "corresponded_node_count": len(self.mapping.corresponded()),
        }

    def derived_state(self) -> str:
        """적용 전의 상태는 묶음들에서 계산된다 — 적용 뒤의 상태만 저장된 사실이다."""
        if self.state in APPLIED_STATES:
            return self.state
        if self.stage_questions or self.review_pending():
            return STATE_NEEDS_REVIEW
        if self.apply_set():
            return STATE_READY
        return STATE_DEFERRED

    def with_state(self, state: str) -> "MergePlan":
        return replace(self, state=state)

    # ------------------------------------------------------------ digest·직렬화

    def content(self) -> Dict[str, Any]:
        """digest 의 재료 — 상태·영수증을 뺀 전부."""
        return {
            "plan_format_version": PLAN_FORMAT_VERSION,
            "recovery_id": self.recovery_id,
            "plan_version": self.plan_version,
            "source_id": self.source_id,
            "source_name": self.source_name,
            "snapshot_digest": self.snapshot_digest,
            "target_fingerprint": self.target_fingerprint.as_dict(),
            "scope_roots": list(self.scope_roots),
            "policy": self.policy.as_dict(),
            "embedding_generation": self.embedding_generation,
            "bundles": [one.as_dict() for one in self.bundles],
            "mapping": self.mapping.as_dict(),
            "relocations": [one.as_dict() for one in self.relocations],
            "decisions": {key: one.as_dict() for key, one in sorted(self.decisions.items())},
            "definition_revision_no": self.definition_revision_no,
            "definition_text": self.definition_text,
            "definition_change": dict(self.definition_change),
            "stage_ids_by_word": dict(sorted(self.stage_ids_by_word.items())),
            "entering_names": dict(sorted(self.entering_names.items())),
            "stage_questions": list(self.stage_questions),
        }

    def digest(self) -> str:
        payload = json.dumps(self.content(), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def as_dict(self) -> Dict[str, Any]:
        return {**self.content(), "state": self.derived_state(), "receipt": self.receipt}

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "MergePlan":
        if int(raw.get("plan_format_version", 0)) != PLAN_FORMAT_VERSION:
            raise ValueError(
                f"recovery plan format {raw.get('plan_format_version')!r} is not the "
                f"one this code writes ({PLAN_FORMAT_VERSION}); plan it again"
            )
        return cls(
            recovery_id=str(raw["recovery_id"]),
            plan_version=int(raw["plan_version"]),
            source_id=str(raw["source_id"]),
            source_name=str(raw["source_name"]),
            snapshot_digest=str(raw["snapshot_digest"]),
            target_fingerprint=TargetFingerprint.from_dict(raw["target_fingerprint"]),
            scope_roots=tuple(int(one) for one in raw["scope_roots"]),
            policy=RecoveryPolicy.from_dict(raw["policy"]),
            bundles=tuple(Bundle.from_dict(one) for one in raw["bundles"]),
            mapping=NumberMapping.from_dict(raw["mapping"]),
            relocations=tuple(Relocation.from_dict(one) for one in raw.get("relocations", ())),
            state=str(raw["state"]),
            embedding_generation=str(raw.get("embedding_generation", "")),
            receipt=raw.get("receipt"),
            decisions={
                str(key): Decision.from_dict(one) for key, one in raw.get("decisions", {}).items()
            },
            definition_revision_no=int(raw.get("definition_revision_no", 0)),
            definition_text=str(raw.get("definition_text", "")),
            definition_change=dict(raw.get("definition_change", {})),
            stage_ids_by_word={str(key): str(one) for key, one in raw.get("stage_ids_by_word", {}).items()},
            entering_names={str(key): str(one) for key, one in raw.get("entering_names", {}).items()},
            stage_questions=tuple(dict(one) for one in raw.get("stage_questions", ())),
        )


@dataclass
class ReviewBudget:
    """예산 소비의 영속 집계 — 재호출·페이지·에이전트 교체·재계획에 초기화되지 않는다."""

    bundles_reviewed: int = 0
    evidence_chars: int = 0
    deepest_split: int = 0
    # (계획 판, 묶음) → 결정 — 같은 판의 같은 묶음 재제출은 한 번만 반영된다.
    decided: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "bundles_reviewed": self.bundles_reviewed,
            "evidence_chars": self.evidence_chars,
            "deepest_split": self.deepest_split,
            "decided": dict(self.decided),
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> "ReviewBudget":
        return cls(
            bundles_reviewed=int(raw.get("bundles_reviewed", 0)),
            evidence_chars=int(raw.get("evidence_chars", 0)),
            deepest_split=int(raw.get("deepest_split", 0)),
            decided=dict(raw.get("decided", {})),
        )

    def consumption(self, policy: RecoveryPolicy) -> Dict[str, Any]:
        return {
            "bundles_reviewed": self.bundles_reviewed,
            "review_bundles_max": policy.review_bundles_max,
            "evidence_chars": self.evidence_chars,
            "evidence_chars_max": policy.evidence_chars_max,
            "deepest_split": self.deepest_split,
            "split_depth_max": policy.split_depth_max,
        }


class RecoveryLedger:
    """복구 건들의 디스크 자리 — 계획과 예산, 건마다 한 디렉터리."""

    def __init__(self, store_directory: Path) -> None:
        self._root = recovery_root(store_directory) / RUNS_DIRECTORY_NAME

    def directory_of(self, recovery_id: str) -> Path:
        if not recovery_id.startswith("rec-") or "/" in recovery_id or "\\" in recovery_id:
            raise ValueError(f"not a recovery id: {recovery_id!r}")
        return self._root / recovery_id

    def recovery_ids(self) -> Tuple[str, ...]:
        if not self._root.is_dir():
            return ()
        return tuple(sorted(p.name for p in self._root.iterdir() if (p / PLAN_NAME).is_file()))

    def load(self, recovery_id: str) -> Optional[MergePlan]:
        path = self.directory_of(recovery_id) / PLAN_NAME
        if not path.is_file():
            return None
        return MergePlan.from_dict(json.loads(read_text(path)))

    def save(self, plan: MergePlan) -> None:
        directory = self.directory_of(plan.recovery_id)
        directory.mkdir(parents=True, exist_ok=True)
        _write_atomically(directory / PLAN_NAME, plan.as_dict())
        logger.info(
            "recovery plan saved — %s v%d · state %s · %s",
            plan.recovery_id,
            plan.plan_version,
            plan.derived_state(),
            json.dumps(plan.counts(), separators=(",", ":")),
        )

    def budget(self, recovery_id: str) -> ReviewBudget:
        path = self.directory_of(recovery_id) / BUDGET_NAME
        if not path.is_file():
            return ReviewBudget()
        return ReviewBudget.from_dict(json.loads(read_text(path)))

    def save_budget(self, recovery_id: str, budget: ReviewBudget) -> None:
        directory = self.directory_of(recovery_id)
        directory.mkdir(parents=True, exist_ok=True)
        _write_atomically(directory / BUDGET_NAME, budget.as_dict())


def _write_atomically(path: Path, payload: Mapping[str, Any]) -> None:
    text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    replace_text(path, text, durability=DURABILITY_NONE, mode=MODE_FROM_UMASK)


__all__ = [
    "APPLIED_STATES",
    "Bundle",
    "CLASSIFICATIONS",
    "CLASS_DEFERRED",
    "CLASS_IDENTICAL",
    "CLASS_INDEPENDENT",
    "CLASS_REVIEW",
    "DECISIONS",
    "DECISION_ADD_UNDER",
    "DECISION_DEFER",
    "DECISION_REUSE_IDENTICAL",
    "DECISION_SPLIT",
    "Decision",
    "MergePlan",
    "RecoveryLedger",
    "Relocation",
    "ReviewBudget",
    "STATES",
    "STATE_APPLIED_INDEX_PENDING",
    "STATE_DEFERRED",
    "STATE_NEEDS_REVIEW",
    "STATE_READY",
    "STATE_VERIFIED",
    "bundle_id_of",
    "recovery_id_of",
]
