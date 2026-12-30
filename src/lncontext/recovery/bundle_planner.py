"""BundlePlanner — 원본 범위를 묶음으로 갈라 **분류**한다.

순수 계획기다: 스냅샷 둘(원본·대상)과 정책, 앞선 계획의 결정을 받아 계획 하나를
내놓고 **아무것도 쓰지 않는다**. 실행(임베딩 호출)은 있으되 쓰기 잠금 밖이다.

묶음은 파생 트리의 **상위 가지**다 — 범위 안에서 현재 부모가 범위 밖인 항목 하나와
그 아래 전량. 공통 인용 하나 때문에 전체 그래프를 한 덩어리로 접지 않는다: 교차
인용·병립·이행 근거는 묶음 경계의 **의존**으로 따로 선다(:mod:`scope_closure`).
검토자가 어느 묶음을 «분할»하면 그 상위 하나와 자식 가지들이 다음 깊이의 묶음이
된다.

분류는 이 차례로 굳는다:

1. 범위 밖 의존이 검증된 대응 없이 남으면 **보류**(``scope_dependency``). 다른 묶음이
   보류되면 그것을 가리키는 묶음도 따라 보류된다 — 고정점까지 돈다.
2. 구성원 전량이 대상의 어느 항목과 판 이력 전체가 같고 부모 대응까지 맞으면
   **동일**(재사용 · 행을 세우지 않는다).
3. 상위의 부모가 대응돼 있으면 층 전이가 유효한지 본다 — 아니면 **검토**.
4. 나머지는 의미 비교로 간다. 임베더가 없거나 죽거나 유한하지 않은 벡터를 내면
   **보류**(``embedding_unavailable``) — 낮은 유사도의 부재를 독립의 근거로 쓰지
   않는다. 관련 후보(문턱 이상)가 하나라도 있으면 **검토**, 없으면 정책이 자동
   추가를 켜 둔 경우에만 **독립**, 아니면 **검토**(``independence_unconfirmed``).

★**유사도는 판정이 아니다**: 비슷하다는 이유로 두 기록을 접지 않는다. 검토가 받는
것은 «관련 후보가 있다»는 사실과 그 후보들뿐이다.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import (
    TYPE_CHECKING,
    Any,
    Callable,
    Dict,
    FrozenSet,
    List,
    Mapping,
    Optional,
    Protocol,
    Sequence,
    Set,
    Tuple,
    TypedDict,
)

from lncontext.body.stage_definition import is_stage_id
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.body.schema import VERB_DELETE
from lncontext.recovery.identity import identical_counterparts
from lncontext.recovery.merge_plan import (
    REASON_STAGE_DEFINITION_DIFFERS,
    REASON_STAGE_UNANSWERED,
    CLASS_DEFERRED,
    CLASS_IDENTICAL,
    CLASS_INDEPENDENT,
    CLASS_REVIEW,
    DECISION_ADD_UNDER,
    DECISION_SPLIT,
    REASON_EMBEDDING_UNAVAILABLE,
    REASON_IDENTICAL_HISTORY,
    REASON_INDEPENDENCE_UNCONFIRMED,
    REASON_NO_RELATED_CANDIDATE,
    REASON_PARENT_UNRESOLVED,
    REASON_RELATED_CANDIDATES,
    REASON_SCOPE_DEPENDENCY,
    REASON_STAGE_TRANSITION_INVALID,
    Bundle,
    Decision,
    MergePlan,
    Relocation,
    bundle_id_of,
    recovery_id_of,
)
from lncontext.recovery.number_mapping import NumberMapping
from lncontext.recovery.policy import RecoveryPolicy
from lncontext.recovery.scope_closure import (
    DEPENDENCY_BORN_PARENT,
    DEPENDENCY_CURRENT_PARENT,
    ScopeClosure,
)
from lncontext.recovery.source_snapshot import SourceSnapshot
from lncontext.recovery.stage_matching import StageMatch
from lncontext.recovery.target_snapshot import TargetSnapshot

if TYPE_CHECKING:
    import numpy as np
    import numpy.typing as npt

logger = logging.getLogger(__name__)

# 검토 응답이 싣는 후보 수 — 묶음마다 상위 몇 개.
CANDIDATES_PER_BUNDLE = 5
# 한 항목 텍스트의 조각 수 상한 — 긴 본문이 비교 행렬을 통째로 먹지 않게.
CHUNKS_PER_NODE = 8


class Embedder(Protocol):
    def embed(self, texts: List[str]) -> List[List[float]]: ...


class EmbeddingUnavailable(Exception):
    """임베더가 없거나 죽었거나 유한하지 않은 벡터를 냈다."""


class _BundleBase(TypedDict):
    """분류와 무관하게 묶음마다 같은 필드 — :class:`Bundle` 의 그 이름·형식 그대로."""

    bundle_id: str
    top_no: int
    member_nos: Tuple[int, ...]
    depth: int
    stage_counts: Dict[str, int]
    boundary: Tuple[Dict[str, Any], ...]
    source_parent_no: Optional[int]
    parent_bundle_id: Optional[str]
    decision: Optional[Decision]


@dataclass(frozen=True)
class _Roster:
    top_no: int
    member_nos: Tuple[int, ...]
    depth: int
    parent_bundle_id: Optional[str]


class BundlePlanner:
    """스냅샷 둘 + 정책 + 앞선 결정 → 계획 하나. 쓰지 않는다."""

    def __init__(
        self,
        snapshot: SourceSnapshot,
        closure: ScopeClosure,
        target: TargetSnapshot,
        policy: RecoveryPolicy,
        embedder: Optional[Embedder],
        chunker: Optional[Callable[[str, str], List[str]]] = None,
        embedding_generation: str = "",
        match: Optional[StageMatch] = None,
    ) -> None:
        # 원본의 stage 를 대상의 정의에 맞춘 결과 — 없으면 맞출 것이 없던 호출이다.
        self._match = match
        self._snapshot = snapshot
        self._closure = closure
        self._target = target
        self._policy = policy
        self._embedder = embedder
        # (gist, body) -> piece texts: the index's own rule when the surface wires one; else the whole text.
        self._chunker = chunker or (lambda gist, body: [ItemCorpusIndexer.embed_text(gist, body)])
        self._generation = embedding_generation
        self._target_vectors: Optional[Tuple[List[int], List[List[float]]]] = None

    # ------------------------------------------------------------ 입구

    def plan(
        self,
        source_id: str,
        source_name: str,
        prior: Optional[MergePlan],
    ) -> MergePlan:
        recovery_id = recovery_id_of(source_id, self._closure.roots())
        prior_decisions: Dict[str, Decision] = {}
        if prior is not None:
            if prior.recovery_id != recovery_id:
                raise ValueError("the prior plan belongs to another recovery")
            # 결정의 정본은 계획의 누적 표다 — 분할된 묶음은 다음
            # 계획의 묶음 목록에서 사라지므로 묶음에 붙은 결정만 읽으면 분할이
            # 재계획에서 취소된다. 묶음에 붙은 결정은 그 표의 부분집합이다.
            prior_decisions = dict(prior.decisions)
            for one in prior.bundles:
                if one.decision is not None:
                    prior_decisions[one.bundle_id] = one.decision
        rosters = self._rosters(prior_decisions)
        mapping = NumberMapping()
        for row in self._target.provenance():
            mapping.correspond(row.source_no, row.target_no)
        # 검토자의 상위 대응 — 범위 밖 부모가 대상의 어느 번호인가는 결정이 말한다.
        for roster in rosters:
            decision = prior_decisions.get(bundle_id_of(roster.top_no, roster.member_nos))
            if decision is None or decision.decision_tag != DECISION_ADD_UNDER:
                continue
            parent = self._parent_of(roster.top_no)
            if parent is not None and not mapping.is_resolved(parent) and decision.target_parent_no is not None:
                mapping.correspond(parent, decision.target_parent_no)
        bundles = self._classify_all(rosters, mapping, prior_decisions)
        # 동일 묶음의 구성원은 대응이고, 편입 묶음의 구성원은 새 번호다.
        for bundle in bundles:
            if bundle.is_reused():
                for source_no, target_no in bundle.identical_target_by_no.items():
                    if not mapping.is_resolved(source_no):
                        mapping.correspond(source_no, target_no)
        imported = [no for bundle in bundles if bundle.is_imported() for no in bundle.member_nos]
        mapping.assign_imported(imported, self._target.fingerprint().largest_number + 1)
        relocations = self._relocations(bundles, mapping)
        plan = MergePlan(
            recovery_id=recovery_id,
            plan_version=1 if prior is None else prior.plan_version + 1,
            source_id=source_id,
            source_name=source_name,
            snapshot_digest=self._snapshot.digest(),
            target_fingerprint=self._target.fingerprint(),
            scope_roots=self._closure.roots(),
            policy=self._policy,
            bundles=tuple(bundles),
            mapping=mapping,
            relocations=relocations,
            state="",
            embedding_generation=self._generation,
            decisions=prior_decisions,
            **self._matched_fields(),
        )
        logger.info(
            "recovery plan built — %s v%d · %s",
            recovery_id,
            plan.plan_version,
            " · ".join(f"{k}={v}" for k, v in plan.counts().items()),
        )
        return plan

    def _matched_fields(self) -> Dict[str, Any]:
        match = self._match
        if match is None:
            return {}
        return {
            "definition_revision_no": match.base_revision_no,
            "definition_text": match.definition.canonical_text() if match.adds() else "",
            "definition_change": dict(match.change),
            "stage_ids_by_word": dict(match.ids_by_word),
            "entering_names": dict(match.entering_names),
            "stage_questions": tuple(one.as_dict() for one in match.questions),
        }

    def _stage_deferral(self, members: Sequence[int]) -> Optional[Dict[str, Any]]:
        """이 묶음의 stage 가 대상의 stage 로 이어지지 않는 까닭 — 다 이어지면 ``None``."""
        match = self._match
        if match is None:
            return None
        used = self._snapshot.stages_of(members)
        differing = [match.differing[one] for one in sorted(used) if one in match.differing]
        if differing:
            return {
                "reason_tag": REASON_STAGE_DEFINITION_DIFFERS,
                "stage_differences": tuple(one.as_dict() for one in differing),
                "detail": f"{len(differing)} stage(s) of this bundle are defined differently in the two stores",
            }
        words = sorted(
            match.entering_names.get(one, one) for one in used
            if not is_stage_id(one) or (one in match.entering_names and not match.adds())
        )
        if words:
            return {
                "reason_tag": REASON_STAGE_UNANSWERED,
                "detail": "not answered yet: " + ", ".join(words),
            }
        return None

    # ------------------------------------------------------------ 묶음 구성

    def _rosters(self, decisions: Mapping[str, Decision]) -> List[_Roster]:
        """상위 접점마다 하나, 분할 결정이 있으면 그 자리에서 다음 깊이로 갈린다."""
        found: List[_Roster] = []
        frontier: List[Tuple[int, int, Optional[str]]] = [
            (top, 0, None) for top in self._closure.tops()
        ]
        while frontier:
            top, depth, parent_id = frontier.pop(0)
            members = self._closure.subtree_of(top)
            bundle_id = bundle_id_of(top, members)
            decision = decisions.get(bundle_id)
            children = self._closure.current_children_of(top)
            if decision is not None and decision.decision_tag == DECISION_SPLIT and children:
                found.append(_Roster(top, (top,), depth + 1, bundle_id))
                for child in children:
                    frontier.append((child, depth + 1, bundle_id))
                continue
            found.append(_Roster(top, members, depth, parent_id))
        return found

    def _parent_of(self, no: int) -> Optional[int]:
        pair = self._snapshot.derivation_of(no)
        return None if pair is None else pair.current_parent

    # ------------------------------------------------------------ 분류

    def _classify_all(
        self,
        rosters: Sequence[_Roster],
        mapping: NumberMapping,
        decisions: Mapping[str, Decision],
    ) -> List[Bundle]:
        # 편입될 수 있는 항목 전량에서 시작해, 보류가 확정될 때마다 그 구성원을
        # 빼며 고정점까지 돈다 — 보류된 묶음을 가리키는 의존은 풀리지 않는다.
        importable: Set[int] = {no for roster in rosters for no in roster.member_nos}
        semantic_cache: Dict[str, Dict[str, object]] = {}
        while True:
            bundles = [
                self._classify(roster, mapping, decisions, frozenset(importable), semantic_cache)
                for roster in rosters
            ]
            deferred_members = {
                no for one in bundles if one.is_deferred() for no in one.member_nos
            }
            still = importable - deferred_members
            if still == importable:
                return bundles
            importable = still

    def _classify(
        self,
        roster: _Roster,
        mapping: NumberMapping,
        decisions: Mapping[str, Decision],
        importable: FrozenSet[int],
        semantic_cache: Dict[str, Dict[str, object]],
    ) -> Bundle:
        bundle_id = bundle_id_of(roster.top_no, roster.member_nos)
        decision = decisions.get(bundle_id)
        members = frozenset(roster.member_nos)
        parent = self._parent_of(roster.top_no)
        stage_counts = self._stage_counts(roster.member_nos)
        boundary = tuple(
            one.as_dict() for one in self._closure.dependencies_of(roster.member_nos)
        )
        base = _BundleBase(
            bundle_id=bundle_id,
            top_no=roster.top_no,
            member_nos=roster.member_nos,
            depth=roster.depth,
            stage_counts=stage_counts,
            boundary=boundary,
            source_parent_no=parent,
            parent_bundle_id=roster.parent_bundle_id,
            decision=decision,
        )
        # 0) stage 가 이어지지 않는 묶음 — 그 아래의 대조는 뜻이 없다.
        stage_deferral = self._stage_deferral(roster.member_nos)
        if stage_deferral is not None:
            return Bundle(classification=CLASS_DEFERRED, **stage_deferral, **base)
        # 1) 범위 밖 의존 — 상위의 부모 자리는 결정이 풀 수 있으므로 뺀다.
        unresolved = [
            one
            for one in self._closure.dependencies_of(roster.member_nos)
            if not mapping.is_resolved(one.to_no)
            and not (
                one.from_no == roster.top_no
                and one.kind in (DEPENDENCY_BORN_PARENT, DEPENDENCY_CURRENT_PARENT)
                and one.to_no == parent
            )
        ]
        # 같은 계획의 다른 묶음이 편입되면 풀리는 의존은 남기지 않는다.
        unresolved = [one for one in unresolved if one.to_no not in importable]
        if unresolved:
            return Bundle(
                classification=CLASS_DEFERRED,
                reason_tag=REASON_SCOPE_DEPENDENCY,
                detail=f"{len(unresolved)} dependency endpoint(s) outside the scope are unresolved",
                **base,
            )
        # 2) 동일 이력 — 구성원 전량이 대상에 같은 이력으로 서 있다.
        identical = self._identical_counterparts(roster.member_nos, mapping)
        if identical is not None:
            return Bundle(
                classification=CLASS_IDENTICAL,
                reason_tag=REASON_IDENTICAL_HISTORY,
                identical_target_by_no=identical,
                **base,
            )
        # 3) 상위의 부모와 층 전이. 부모가 같은 계획에서 편입되는 항목이면(분할된
        #    묶음의 자식 가지) 그 자리는 이미 정해진 것이다 — 원본의 부모 아래.
        parent_internal = parent is not None and parent in importable and parent not in members
        target_parent = self._decided_parent(decision, parent, mapping)
        if target_parent is None and not parent_internal:
            if decision is not None and decision.decision_tag != DECISION_ADD_UNDER:
                return Bundle(
                    classification=CLASS_REVIEW,
                    reason_tag=REASON_PARENT_UNRESOLVED,
                    **base,
                )
            if decision is None:
                similarity = self._semantic(roster, semantic_cache)
                if similarity is None:
                    return Bundle(
                        classification=CLASS_DEFERRED,
                        reason_tag=REASON_EMBEDDING_UNAVAILABLE,
                        **base,
                    )
                return Bundle(
                    classification=CLASS_REVIEW,
                    reason_tag=REASON_PARENT_UNRESOLVED,
                    similarity=similarity,
                    **base,
                )
        top_tag = self._snapshot_stage_tag(roster.top_no)
        if target_parent is not None:
            parent_tag = self._target.stage_tag_of(target_parent)
        elif parent_internal and parent is not None:
            parent_tag = self._snapshot_stage_tag(parent)
        else:
            parent_tag = None
        process = self._target.process_definition()
        if (target_parent is not None or parent_internal) and (
            top_tag is None
            or parent_tag is None
            or not process.is_known(top_tag)
            or not process.allows(parent_tag, top_tag)
        ):
            similarity = self._semantic(roster, semantic_cache) or {}
            transition_base = base.copy()
            transition_base["decision"] = (
                None if decision and decision.decision_tag == DECISION_ADD_UNDER else decision
            )
            return Bundle(
                classification=CLASS_REVIEW,
                reason_tag=REASON_STAGE_TRANSITION_INVALID,
                similarity=similarity,
                detail=(
                    f"stage {_spoken(process, top_tag)} is not allowed under target {target_parent} "
                    f"({_spoken(process, parent_tag)})"
                ),
                **transition_base,
            )
        # 4) 의미 비교.
        similarity = self._semantic(roster, semantic_cache)
        if similarity is None:
            return Bundle(
                classification=CLASS_DEFERRED,
                reason_tag=REASON_EMBEDDING_UNAVAILABLE,
                **base,
            )
        # 요약은 이 계획기의 :meth:`_compare` 만 만든다 — related_count 는 int 다.
        related = similarity.get("related_count", 0)
        if not isinstance(related, int):
            raise TypeError(
                f"semantic summary of {bundle_id} carries related_count {related!r}, not an int"
            )
        if related > 0:
            return Bundle(
                classification=CLASS_REVIEW,
                reason_tag=REASON_RELATED_CANDIDATES,
                similarity=similarity,
                **base,
            )
        if self._policy.auto_add_enabled and decision is None:
            return Bundle(
                classification=CLASS_INDEPENDENT,
                reason_tag=REASON_NO_RELATED_CANDIDATE,
                similarity=similarity,
                **base,
            )
        return Bundle(
            classification=CLASS_REVIEW,
            reason_tag=REASON_INDEPENDENCE_UNCONFIRMED if decision is None else REASON_NO_RELATED_CANDIDATE,
            similarity=similarity,
            **base,
        )

    def _decided_parent(
        self, decision: Optional[Decision], parent: Optional[int], mapping: NumberMapping
    ) -> Optional[int]:
        if decision is not None and decision.decision_tag == DECISION_ADD_UNDER:
            return decision.target_parent_no
        if parent is None:
            return None
        return mapping.target_of(parent)

    def _stage_counts(self, members: Sequence[int]) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for no in members:
            tag = self._snapshot_stage_tag(no) or "(none)"
            counts[tag] = counts.get(tag, 0) + 1
        return counts

    def _snapshot_stage_tag(self, no: int) -> Optional[str]:
        return self._snapshot.stage_of(no)

    # ------------------------------------------------------------ 동일 이력

    def _identical_counterparts(
        self, members: Sequence[int], mapping: NumberMapping
    ) -> Optional[Dict[int, int]]:
        """구성원마다 이력·관계가 같은 대상 항목 하나 — 판정은 :mod:`identity` 한 자리다."""
        return identical_counterparts(self._snapshot, self._target, mapping, members)

    # ------------------------------------------------------------ 의미 비교

    def _semantic(
        self, roster: _Roster, cache: Dict[str, Dict[str, object]]
    ) -> Optional[Dict[str, object]]:
        bundle_id = bundle_id_of(roster.top_no, roster.member_nos)
        if bundle_id in cache:
            found = cache[bundle_id]
            return None if not found else dict(found)
        try:
            summary = self._compare(roster)
        except EmbeddingUnavailable as failure:
            logger.error("recovery semantic comparison unavailable — %s", failure)
            cache[bundle_id] = {}
            return None
        cache[bundle_id] = summary
        return dict(summary)

    def _texts_of(self, no: int) -> List[str]:
        current = self._snapshot.current_of(no)
        if current is None or current.verb == VERB_DELETE:
            return []
        return [piece for piece in self._chunker(current.gist, current.body) if piece.strip()][:CHUNKS_PER_NODE]

    def _target_matrix(self) -> Tuple[List[int], List[List[float]]]:
        if self._target_vectors is not None:
            return self._target_vectors
        owners: List[int] = []
        texts: List[str] = []
        for no, (gist, body) in sorted(self._target.searchable_texts().items()):
            for piece in [p for p in self._chunker(gist, body) if p.strip()][:CHUNKS_PER_NODE]:
                owners.append(no)
                texts.append(piece)
        self._target_vectors = (owners, self._embed(texts))
        return self._target_vectors

    def _embed(self, texts: List[str]) -> List[List[float]]:
        if self._embedder is None:
            raise EmbeddingUnavailable("no embedder is wired for the recovery planner")
        if not texts:
            return []
        try:
            # 두 쪽 모두 색인의 조각 규칙(pieces_of)이 이미 문서 프롬프트로 싼 글이라 그대로 넘긴다.
            vectors = self._embedder.embed(list(texts))
        except Exception as failure:  # noqa: BLE001 — 임베더의 어떤 죽음도 보류다.
            raise EmbeddingUnavailable(f"embedder failed: {failure}") from failure
        if len(vectors) != len(texts):
            raise EmbeddingUnavailable("embedder returned a different number of vectors")
        out: List[List[float]] = []
        for vector in vectors:
            if not vector or any(not math.isfinite(float(v)) for v in vector):
                raise EmbeddingUnavailable("embedder returned an empty or non-finite vector")
            out.append([float(v) for v in vector])
        return out

    def _compare(self, roster: _Roster) -> Dict[str, object]:
        import numpy as np

        owners, target_vectors = self._target_matrix()
        member_texts: List[Tuple[int, str]] = [
            (no, piece) for no in roster.member_nos for piece in self._texts_of(no)
        ]
        compared = sorted({no for no, _ in member_texts})
        if not member_texts or not target_vectors:
            return {
                "top_max": 0.0,
                "member_max": 0.0,
                "related_count": 0,
                "compared_count": len(compared),
                "target_count": len(set(owners)),
                "candidates": [],
                "threshold": self._policy.related_threshold,
            }
        source = _unit(np.asarray(self._embed([text for _, text in member_texts]), dtype=np.float64))
        target = _unit(np.asarray(target_vectors, dtype=np.float64))
        if source.shape[1] != target.shape[1]:
            raise EmbeddingUnavailable("source and target vectors differ in dimension")
        best_by_member: Dict[int, float] = {}
        best_by_target: Dict[int, float] = {}
        rows = self._policy.block_rows
        for start in range(0, source.shape[0], rows):
            block = source[start : start + rows]
            scores = block @ target.T
            if not np.all(np.isfinite(scores)):
                raise EmbeddingUnavailable("similarity matrix carries non-finite values")
            for row_index in range(block.shape[0]):
                member_no = member_texts[start + row_index][0]
                row = scores[row_index]
                row_max = float(row.max())
                best_by_member[member_no] = max(best_by_member.get(member_no, 0.0), row_max)
                # 후보는 항목 단위로 접는다 — 같은 대상의 여러 조각은 최댓값 하나.
                for target_index in np.argpartition(row, -min(CANDIDATES_PER_BUNDLE, row.size))[-CANDIDATES_PER_BUNDLE:]:
                    target_no = owners[int(target_index)]
                    best_by_target[target_no] = max(best_by_target.get(target_no, 0.0), float(row[int(target_index)]))
        threshold = self._policy.related_threshold
        candidates = sorted(best_by_target.items(), key=lambda pair: (-pair[1], pair[0]))[:CANDIDATES_PER_BUNDLE]
        return {
            "top_max": round(best_by_member.get(roster.top_no, 0.0), 4),
            "member_max": round(max(best_by_member.values(), default=0.0), 4),
            "related_count": sum(1 for score in best_by_member.values() if score >= threshold),
            "compared_count": len(compared),
            "target_count": len(set(owners)),
            "candidates": [[no, round(score, 4)] for no, score in candidates],
            "threshold": threshold,
        }

    # ------------------------------------------------------------ 재배치

    def _relocations(self, bundles: Sequence[Bundle], mapping: NumberMapping) -> Tuple[Relocation, ...]:
        found: List[Relocation] = []
        for bundle in bundles:
            decision = bundle.decision
            if not bundle.is_imported() or decision is None or decision.decision_tag != DECISION_ADD_UNDER:
                continue
            if bundle.source_parent_no is None or decision.target_parent_no is None:
                continue
            mapped = mapping.target_of(bundle.source_parent_no)
            if mapped is not None and mapped != decision.target_parent_no:
                found.append(Relocation(bundle.top_no, decision.target_parent_no, decision.reason_text))
        return tuple(found)


def _unit(matrix: "npt.NDArray[np.float64]") -> "npt.NDArray[np.float64]":
    import numpy as np

    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0.0] = 1.0
    return matrix / norms
def _spoken(process: ProcessDefinition, tag: Optional[str]) -> str:
    """글에 적는 stage — 대상의 지금 이름, 모르는 stage 면 받은 글자다."""
    return "unknown" if tag is None else process.name_of(tag)


