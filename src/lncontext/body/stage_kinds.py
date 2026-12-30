"""StageKinds — stage 가 chain 에서 지는 구실(성격)의 어휘와 옛 정의의 구실 계산.

성격은 stage 의 선언이고 셋이다: 구분(division — 뿌리 바로 아래에서 chain 을 나눈다), 결정(decision — 구분 바로
아래이고 언제나 재귀한다), 증명(proof — 닫음의 부모다). 닫음은 chain 의 끝 stage 라 선언하지 않고 계산한다.

선언이 없는 옛 정의(도메인 파일)는 표의 위치에서 성격을 얻는다 — :func:`kinds_by_position` 이 그 한 자리이고, 그
뒤의 모든 판정은 성격만 읽는다. 옛 정의에는 성격이 둘인 stage 가 설 수 있어(세대 바로 아래 층이 종단의 부모인 짧은
사슬) 답은 stage 마다 성격의 집합이다.

순수 잎이다: 표를 명시 인자로 받고 아무것도 import 하지 않는다.
"""

from __future__ import annotations

from typing import Dict, FrozenSet, Mapping, Sequence, Set, Tuple

STAGE_KIND_DIVISION = "division"
STAGE_KIND_DECISION = "decision"
STAGE_KIND_PROOF = "proof"
STAGE_KIND_TOKENS: Tuple[str, ...] = (
    STAGE_KIND_DIVISION,
    STAGE_KIND_DECISION,
    STAGE_KIND_PROOF,
)

Kinds = Dict[str, FrozenSet[str]]


def declared_kinds(declared: Mapping[str, str], vocabulary: Sequence[str]) -> Kinds:
    """선언한 성격을 stage 마다의 집합으로 — 어휘 밖 stage 나 모르는 성격은 그 이름을 실어 loud raise."""
    outside = sorted(tag for tag in declared if tag not in vocabulary)
    if outside:
        raise ValueError(f"stage kinds name stages outside the vocabulary: {outside}")
    unknown = sorted({kind for kind in declared.values() if kind not in STAGE_KIND_TOKENS})
    if unknown:
        raise ValueError(f"unknown stage kind {unknown}; the kinds are {list(STAGE_KIND_TOKENS)}")
    return {tag: frozenset({kind}) for tag, kind in declared.items()}


def kinds_by_position(
    order: Sequence[str],
    transitions: Mapping[str, Sequence[str]],
    closing_tags: FrozenSet[str],
) -> Kinds:
    """선언이 없는 옛 정의의 성격 — 구분·결정·증명을 표의 위치에서 얻는다.

    구분은 뿌리의 자식 가운데 닫음에 닿는 것이고, 결정은 구분의 자식 가운데 구분도 뿌리도 닫음도 아니면서 닫음에
    닿는 것이며, 증명은 닫음을 자식으로 두는, 구분도 뿌리도 닫음도 아닌 stage 다.
    """
    root = order[0]
    found: Dict[str, Set[str]] = {}
    divisions = [tag for tag in transitions[root] if reaches(tag, transitions, closing_tags)]
    below_root = [tag for tag in divisions if tag != root]
    for tag in below_root:
        found.setdefault(tag, set()).add(STAGE_KIND_DIVISION)
    outside = {root, *divisions, *closing_tags}
    for division in below_root:
        for tag in transitions[division]:
            if tag not in outside and reaches(tag, transitions, closing_tags):
                found.setdefault(tag, set()).add(STAGE_KIND_DECISION)
    for tag in order:
        if tag not in outside and any(child in closing_tags for child in transitions[tag]):
            found.setdefault(tag, set()).add(STAGE_KIND_PROOF)
    return {tag: frozenset(kinds) for tag, kinds in found.items()}


def reaches(tag: str, transitions: Mapping[str, Sequence[str]], goals: FrozenSet[str]) -> bool:
    """*tag* 에서 표를 따라 *goals* 가운데 하나에 닿는가 — 반사·추이적이다."""
    seen = {tag}
    frontier = [tag]
    while frontier:
        current = frontier.pop()
        if current in goals:
            return True
        for child in transitions[current]:
            if child not in seen:
                seen.add(child)
                frontier.append(child)
    return False


__all__ = [
    "Kinds",
    "STAGE_KIND_DECISION",
    "STAGE_KIND_DIVISION",
    "STAGE_KIND_PROOF",
    "STAGE_KIND_TOKENS",
    "declared_kinds",
    "kinds_by_position",
    "reaches",
]
