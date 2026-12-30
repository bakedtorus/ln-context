"""identity — 원본 항목이 대상의 어느 항목과 **같은가**의 유일한 판정.

같음의 조건은 둘이다: 판 이력 전체(서수·동사·태그·요지·digest·처분·사유)가 같고,
그 항목에서 나가는 관계 — 생성·현재 부모, 인용(대상·그때-판), related 연결(대상·그때-판),
병립(상대·속성·근거),
이행 사건(옛새 부모·사유·근거 쌍·이유) — 를 대응표로 번역한 것이 대상 항목의
것과 집합으로 같다. 번역할 수 없는 끝점이 하나라도 있으면 증명이 서지 않는다.

★**한 자리인 이유**: 계획기의 «동일 묶음 재사용»과 검토 창구의 «대상과
같은 구성원이 섞인 추가 거절»이 다른 기준을 쓰면, 관계가 다른 항목이 계획에서는
검토로 가고 검토에서는 중복으로 막혀 어느 길로도 못 들어간다.
"""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Sequence, Set

from lncontext.recovery.number_mapping import NumberMapping
from lncontext.recovery.source_snapshot import SourceSnapshot
from lncontext.recovery.target_snapshot import TargetNode, TargetSnapshot


def history_twins(snapshot: SourceSnapshot, target: TargetSnapshot, no: int) -> List[int]:
    """판 이력 전체가 같은 대상 항목들 — 관계는 아직 안 본 후보."""
    revisions = snapshot.revisions_of(no)
    if not revisions:
        return []
    wanted = tuple(one.history_key() for one in revisions)
    return [
        candidate
        for candidate in target.identical_counterparts(revisions[0].body_digest)
        if (node := target.node(candidate)) is not None and node.history == wanted
    ]


def relations_match(
    snapshot: SourceSnapshot,
    node: TargetNode,
    no: int,
    translate: Callable[[Optional[int]], Optional[int]],
) -> bool:
    """원본 *no* 에서 나가는 관계를 *translate* 로 번역해 대상 *node* 의 것과 견준다."""
    pair = snapshot.derivation_of(no)
    if pair is None:
        return False
    if translate(pair.current_parent) != node.parent_no:
        return False
    if translate(pair.born_parent) != node.born_parent_no:
        return False
    citations = []
    for citation in snapshot.citations():
        if citation.from_no != no:
            continue
        to = translate(citation.to_no)
        if to is None:
            return False
        citations.append((to, citation.target_ordinal))
    if tuple(sorted(citations)) != node.citations:
        return False
    related = []
    for link in snapshot.related_links():
        if link.from_no != no:
            continue
        to = translate(link.to_no)
        if to is None:
            return False
        related.append((to, link.target_ordinal))
    if tuple(sorted(related)) != node.related:
        return False
    parallels = []
    for parallel in snapshot.parallels():
        if parallel.from_no != no:
            continue
        to = translate(parallel.to_no)
        ground = translate(parallel.ground_knot)
        if to is None or (parallel.ground_knot is not None and ground is None):
            return False
        parallels.append((to, parallel.attr, ground))
    ordered = tuple(
        sorted(parallels, key=lambda item: (item[0], item[1], item[2] if item[2] is not None else -1))
    )
    if ordered != node.parallels:
        return False
    migrations = []
    for migration in snapshot.migrations():
        if migration.child_no != no:
            continue
        old = translate(migration.old_parent)
        new = translate(migration.new_parent)
        ground_from = translate(migration.ground_from)
        ground_to = translate(migration.ground_to)
        if old is None or new is None:
            return False
        if (migration.ground_from is not None and ground_from is None) or (
            migration.ground_to is not None and ground_to is None
        ):
            return False
        migrations.append((old, new, migration.cause, ground_from, ground_to, migration.reason))
    return tuple(migrations) == node.migrations


def identical_members(
    snapshot: SourceSnapshot,
    target: TargetSnapshot,
    mapping: NumberMapping,
    members: Sequence[int],
) -> Dict[int, int]:
    """구성원마다 이력과 관계가 같은 대상 항목 하나 — 없는 구성원은 빠진 채로.

    구성원 사이를 가리키는 끝점은 그 구성원의 쌍둥이로 번역된다(쌍둥이가 유일할
    때만). 밖을 가리키는 끝점은 대응표가 번역한다. 그래서 «구성원 전량이 같다»는
    이 사전이 구성원 전량을 덮는 것이고(:func:`identical_counterparts`), «섞여
    있다»는 일부만 덮는 것이다.
    """
    inside: Set[int] = set(members)
    twins: Dict[int, int] = {}
    for no in members:
        found = history_twins(snapshot, target, no)
        if len(found) == 1:
            twins[no] = found[0]

    def translate(no: Optional[int]) -> Optional[int]:
        if no is None:
            return None
        if no in inside:
            return twins.get(no)
        return mapping.target_of(no)

    # 관계까지 맞는 것만 남긴다 — 하나가 빠지면 그것을 가리키던 구성원의 번역도
    # 무너지므로 고정점까지 돈다.
    while True:
        kept: Dict[int, int] = {}
        for no, counterpart in twins.items():
            node = target.node(counterpart)
            if node is not None and relations_match(snapshot, node, no, translate):
                kept[no] = counterpart
        if kept == twins:
            return kept
        twins = kept


def identical_counterparts(
    snapshot: SourceSnapshot,
    target: TargetSnapshot,
    mapping: NumberMapping,
    members: Sequence[int],
) -> Optional[Dict[int, int]]:
    """구성원 **전량**이 이력과 관계까지 같을 때만 그 대응 — 아니면 ``None``."""
    found = identical_members(snapshot, target, mapping, members)
    if len(found) != len(set(members)):
        return None
    return found


__all__ = [
    "history_twins",
    "identical_counterparts",
    "identical_members",
    "relations_match",
]
