"""StageChains — 전이가 잇는 stage 의 묶음과 그 묶음의 자리 규칙.

chain 은 뿌리와 뿌리에서 나가는 전이를 뺀 표에서 이어진 stage 의 묶음이다. 닫음은 그 chain 에서 자기 말고 자식이
없는 stage 다. 적용은 :func:`chain_faults` 로 chain 마다 이것들을 본다: 닫음이 정확히 하나인가, 모든
stage 가 거기에 닿는가, 뿌리 바로 아래 서는 stage 가 하나인가, 자기 말고 되돌아가는 전이가 없는가, 재귀 선언과 자기
전이가 같은가, 닫음이 재귀하지 않는가, 성격이 제 자리에 하나까지 서는가.

순수 잎이다: 표와 선언을 명시 인자로 받는다. 이미 선 옛 정의는 이 판정을 지나지 않는다 — 부르는 쪽(적용과 이행)이
고른다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Collection, Dict, FrozenSet, List, Mapping, Optional, Sequence, Set, Tuple

from lncontext.body.stage_kinds import (
    STAGE_KIND_DECISION,
    STAGE_KIND_DIVISION,
    STAGE_KIND_PROOF,
    STAGE_KIND_TOKENS,
    Kinds,
    reaches,
)

Table = Mapping[str, Sequence[str]]

# 어긋남의 이름 — 적용의 거절이 싣는 값이다.
FAULT_NO_CLOSING = "chain_has_no_closing"
FAULT_MANY_CLOSINGS = "chain_has_many_closings"
FAULT_CLOSING_UNREACHED = "stage_does_not_reach_closing"
FAULT_ENTRY_COUNT = "chain_entry_count"
FAULT_BACKWARD = "transition_goes_back"
FAULT_RECURSION = "recursion_differs_from_self_transition"
FAULT_CLOSING_RECURSES = "closing_recurses"
FAULT_KIND_COUNT = "kind_count"
FAULT_KIND_PLACE = "kind_place"
FAULT_DECISION_NOT_RECURSIVE = "decision_not_recursive"


@dataclass(frozen=True)
class ChainFault:
    """chain 하나의 어긋남 — 무엇이·어느 chain 의 어느 stage 에서."""

    fault_tag: str
    chain_tags: Tuple[str, ...]
    stage_tags: Tuple[str, ...]


def chains_of(order: Sequence[str], transitions: Table) -> Tuple[Tuple[str, ...], ...]:
    """뿌리를 뺀 stage 들의 이어진 묶음 — 묶음 안도 묶음끼리도 어휘 차례다."""
    root = order[0]
    neighbours: Dict[str, Set[str]] = {tag: set() for tag in order if tag != root}
    for parent, children in transitions.items():
        for child in children:
            if root not in (parent, child):
                neighbours[parent].add(child)
                neighbours[child].add(parent)
    seen: Set[str] = set()
    found: List[Tuple[str, ...]] = []
    for tag in order:
        if tag == root or tag in seen:
            continue
        group = {tag}
        frontier = [tag]
        while frontier:
            for other in neighbours[frontier.pop()]:
                if other not in group:
                    group.add(other)
                    frontier.append(other)
        seen |= group
        found.append(tuple(one for one in order if one in group))
    return tuple(found)


def chain_faults(
    order: Sequence[str],
    transitions: Table,
    kinds: Kinds,
    recursive_tags: Collection[str],
) -> Tuple[ChainFault, ...]:
    """모든 chain 의 어긋남 전부 — 하나에서 멈추지 않는다(고칠 것을 한 번에 본다)."""
    faults: List[ChainFault] = []
    for chain in chains_of(order, transitions):
        faults.extend(_faults_of(chain, order[0], transitions, kinds, frozenset(recursive_tags)))
    return tuple(faults)


def _faults_of(
    chain: Tuple[str, ...], root: str, transitions: Table, kinds: Kinds, recursive: FrozenSet[str]
) -> List[ChainFault]:
    found: List[ChainFault] = []

    def fault(tag: str, stages: Sequence[str]) -> None:
        found.append(ChainFault(tag, chain, tuple(stages)))

    # A stage whose only transition is to itself still has no way on, so it counts as an end here.
    ends = [tag for tag in chain if not set(transitions[tag]) - {tag}]
    closing: Optional[str] = ends[0] if len(ends) == 1 else None
    if not ends:
        fault(FAULT_NO_CLOSING, chain)
    elif len(ends) > 1:
        fault(FAULT_MANY_CLOSINGS, ends)
    if closing is not None:
        missing = [tag for tag in chain if not reaches(tag, transitions, frozenset({closing}))]
        if missing:
            fault(FAULT_CLOSING_UNREACHED, missing)
        if closing in transitions[closing] or closing in recursive:
            fault(FAULT_CLOSING_RECURSES, (closing,))
    entries = [tag for tag in chain if tag in transitions[root]]
    if len(entries) != 1:
        fault(FAULT_ENTRY_COUNT, entries)
    backward = [tag for tag in chain if _returns(tag, transitions)]
    if backward:
        fault(FAULT_BACKWARD, backward)
    uneven = [tag for tag in chain if (tag in recursive) != (tag in transitions[tag]) and tag != closing]
    if uneven:
        fault(FAULT_RECURSION, uneven)
    _kind_faults(chain, entries, closing, transitions, kinds, recursive, fault)
    return found


def _kind_faults(
    chain: Tuple[str, ...], entries: Sequence[str], closing: Optional[str], transitions: Table, kinds: Kinds,
    recursive: FrozenSet[str], fault: Callable[[str, Sequence[str]], None],
) -> None:
    """성격이 제 자리에 하나까지 서는가 — 구분은 뿌리 바로 아래, 결정은 구분 아래이고 재귀, 증명은 닫음의 부모."""
    by_kind = {kind: [tag for tag in chain if kind in kinds.get(tag, frozenset())] for kind in STAGE_KIND_TOKENS}
    for kind in STAGE_KIND_TOKENS:
        if len(by_kind[kind]) > 1:
            fault(FAULT_KIND_COUNT, by_kind[kind])
    misplaced = [tag for tag in by_kind[STAGE_KIND_DIVISION] if tag not in entries or tag == closing]
    divisions = by_kind[STAGE_KIND_DIVISION]
    misplaced += [
        tag for tag in by_kind[STAGE_KIND_DECISION]
        if tag == closing or not any(tag in transitions[division] and tag != division for division in divisions)
    ]
    misplaced += [
        tag for tag in by_kind[STAGE_KIND_PROOF]
        if tag == closing or (closing is not None and closing not in transitions[tag])
    ]
    if misplaced:
        fault(FAULT_KIND_PLACE, misplaced)
    flat = [tag for tag in by_kind[STAGE_KIND_DECISION] if tag not in recursive]
    if flat:
        fault(FAULT_DECISION_NOT_RECURSIVE, flat)


def _returns(tag: str, transitions: Table) -> bool:
    """자기 전이 말고 다른 stage 를 지나 자기로 되돌아오는가."""
    seen: Set[str] = set()
    frontier = [child for child in transitions[tag] if child != tag]
    while frontier:
        current = frontier.pop()
        if current == tag:
            return True
        if current not in seen:
            seen.add(current)
            frontier.extend(child for child in transitions[current] if child != current)
    return False


__all__ = [
    "ChainFault",
    "FAULT_BACKWARD",
    "FAULT_CLOSING_RECURSES",
    "FAULT_CLOSING_UNREACHED",
    "FAULT_DECISION_NOT_RECURSIVE",
    "FAULT_ENTRY_COUNT",
    "FAULT_KIND_COUNT",
    "FAULT_KIND_PLACE",
    "FAULT_MANY_CLOSINGS",
    "FAULT_NO_CLOSING",
    "FAULT_RECURSION",
    "chain_faults",
    "chains_of",
]
