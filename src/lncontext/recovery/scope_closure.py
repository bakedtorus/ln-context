"""ScopeClosure — 복구 범위와 그 **관계 폐포**.

범위는 사람이 말한 뿌리들(원본 번호)과 그 아래 전량이다 — 파생의 생성 부모 축과
현재 부모 축 어느 쪽으로든 뿌리에 닿는 항목. 홈 저장소 전체나 관계로 닿은 타
프로젝트를 암묵적으로 끌어오지 않으므로, 범위 **밖**을 가리키는 간선은 편입되는
것이 아니라 **의존**으로 남는다: 생성·현재 부모, 인용 대상, 병립 상대와 근거 매듭,
이행 사건의 옛·새 부모와 근거 쌍, 판의 근거 매듭(``knot_ref``). 그 끝점은 검증된
대상 대응(:mod:`number_mapping`)으로 풀리거나, 안 풀리면 그 의존을 가진 묶음이
보류된다 — 여기는 계산만 하고 판정은 계획기가 한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, FrozenSet, Iterable, List, Sequence, Tuple

from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.recovery.source_snapshot import SourceSnapshot

# 의존의 종류 — 응답이 «무엇이 밖을 가리키나»를 이 낱말로 말한다.
DEPENDENCY_BORN_PARENT = "born_parent"
DEPENDENCY_CURRENT_PARENT = "current_parent"
DEPENDENCY_CITATION = "citation"
# related 연결의 끝 — 인용과 같이 편입이 번역해야 하는 번호다.
DEPENDENCY_RELATED = "related"
DEPENDENCY_PARALLEL = "parallel"
DEPENDENCY_PARALLEL_GROUND = "parallel_ground"
DEPENDENCY_MIGRATION_PARENT = "migration_parent"
DEPENDENCY_MIGRATION_GROUND = "migration_ground"
DEPENDENCY_KNOT = "knot_ref"


@dataclass(frozen=True)
class Dependency:
    """범위 안의 항목 *from_no* 가 범위 밖의 *to_no* 를 가리킨다."""

    kind: str
    from_no: int
    to_no: int

    def as_dict(self) -> Dict[str, int | str]:
        return {"kind_tag": self.kind, "from_no": self.from_no, "to_no": self.to_no}


class ScopeClosure:
    """뿌리들 → 선택 집합 · 상위 접점들 · 밖을 가리키는 의존."""

    def __init__(self, snapshot: SourceSnapshot, roots: Sequence[int]) -> None:
        self._snapshot = snapshot
        self._roots = tuple(sorted(set(int(one) for one in roots)))
        for root in self._roots:
            if root == ROOT_ITEM_NO or not snapshot.has_node(root):
                raise KeyError(root)
        self._selected = self._close(self._roots)
        self._tops = tuple(
            no
            for no in sorted(self._selected)
            if self._parent_outside(no)
        )
        self._dependencies = self._collect()

    # ------------------------------------------------------------ 계산

    def _close(self, roots: Iterable[int]) -> FrozenSet[int]:
        found = set()
        frontier = list(roots)
        while frontier:
            no = frontier.pop()
            if no in found:
                continue
            found.add(no)
            frontier.extend(self._snapshot.children_of(no))
        return frozenset(found)

    def _parent_outside(self, no: int) -> bool:
        pair = self._snapshot.derivation_of(no)
        if pair is None:
            return True
        return pair.current_parent not in self._selected

    def _collect(self) -> Tuple[Dependency, ...]:
        inside = self._selected
        found: List[Dependency] = []

        def outside(kind: str, from_no: int, to_no: int | None) -> None:
            if to_no is None or to_no in inside:
                return
            found.append(Dependency(kind, from_no, to_no))

        for no in sorted(inside):
            pair = self._snapshot.derivation_of(no)
            if pair is not None:
                outside(DEPENDENCY_BORN_PARENT, no, pair.born_parent)
                outside(DEPENDENCY_CURRENT_PARENT, no, pair.current_parent)
            for revision in self._snapshot.revisions_of(no):
                outside(DEPENDENCY_KNOT, no, revision.knot_ref)
        for citation in self._snapshot.citations():
            if citation.from_no in inside:
                outside(DEPENDENCY_CITATION, citation.from_no, citation.to_no)
        for link in self._snapshot.related_links():
            if link.from_no in inside:
                outside(DEPENDENCY_RELATED, link.from_no, link.to_no)
        for parallel in self._snapshot.parallels():
            if parallel.from_no in inside:
                outside(DEPENDENCY_PARALLEL, parallel.from_no, parallel.to_no)
                outside(DEPENDENCY_PARALLEL_GROUND, parallel.from_no, parallel.ground_knot)
        for migration in self._snapshot.migrations():
            if migration.child_no in inside:
                outside(DEPENDENCY_MIGRATION_PARENT, migration.child_no, migration.old_parent)
                outside(DEPENDENCY_MIGRATION_PARENT, migration.child_no, migration.new_parent)
                outside(DEPENDENCY_MIGRATION_GROUND, migration.child_no, migration.ground_from)
                outside(DEPENDENCY_MIGRATION_GROUND, migration.child_no, migration.ground_to)
        return tuple(found)

    # ------------------------------------------------------------ 조회

    def roots(self) -> Tuple[int, ...]:
        return self._roots

    def selected(self) -> FrozenSet[int]:
        return self._selected

    def tops(self) -> Tuple[int, ...]:
        """현재 부모가 범위 밖인 항목들 — 묶음의 상위 접점 후보."""
        return self._tops

    def dependencies(self) -> Tuple[Dependency, ...]:
        return self._dependencies

    def dependencies_of(self, nodes: Iterable[int]) -> Tuple[Dependency, ...]:
        wanted = set(nodes)
        return tuple(one for one in self._dependencies if one.from_no in wanted)

    def subtree_of(self, top: int) -> Tuple[int, ...]:
        """*top* 과 그 아래(범위 안·현재 부모 축)의 항목 — 번호 오름차순."""
        found = set()
        frontier = [top]
        while frontier:
            no = frontier.pop()
            if no in found or no not in self._selected:
                continue
            found.add(no)
            for child in self._snapshot.children_of(no):
                pair = self._snapshot.derivation_of(child)
                if pair is not None and pair.current_parent == no:
                    frontier.append(child)
        return tuple(sorted(found))

    def current_children_of(self, no: int) -> Tuple[int, ...]:
        return tuple(
            child
            for child in self._snapshot.children_of(no)
            if child in self._selected
            and (pair := self._snapshot.derivation_of(child)) is not None
            and pair.current_parent == no
        )
