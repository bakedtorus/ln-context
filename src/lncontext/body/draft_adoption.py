"""새 concept이 부모의 concept 자식을 데려가는 초안의 판정.

같은 stage 자식이 상한에 찬 부모와 그 concept 자식들 사이에 새 concept 하나를 끼우는 일을 한
번에 한다. 초안은 데려갈 자식(``adopted_child_nos``)을 밝히고, 예약 장부가 자식마다 그 순간의
head revision 번호를 쥐며, 확정이 새 concept을 세우는 같은 트랜잭션에서 그 자식들을 subtree째
새 concept 아래로 옮긴다. 상한은 결과로 센다 — 부모의 셈에서 데려갈 자식을 뺀다.

여기 사는 것은 판정 두 벌이다. 초안을 열 때(:func:`adoption_refusals_at_draft`)와 확정 때
(:func:`adoption_refusals_at_commit`)이고, 둘 다 거절을 모아 한 번에 낸다.

모듈 경계: 판정 함수가 명시 인자(자식마다의 사실 값객체와 셈 재료)만 받고 저장소를 읽지 않는다.
사실을 읽는 일은 :meth:`~lncontext.body.write_checks.WriteChecks.adopted_facts` 가, 부재·삭제의
거절은 지금의 node 거절이, 상한의 셈은 :meth:`~lncontext.body.write_checks.WriteChecks.
child_cap_refusal` 의 ``excluded_nos`` 가 진다. 이 모듈은 카탈로그, 거절 값객체, 상한 상수만
import 한다(write_checks가 이 모듈을 부르므로 그쪽을 import하지 않는다 —
:mod:`~lncontext.body.declared_replacement` 와 같은 경계).
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass
from typing import Any, Collection, Dict, List, Mapping, Optional, Sequence, Tuple

from lncontext.body.child_cap import SAME_STAGE_CHILDREN_MAX
from lncontext.body.refusal import Refusal
from lncontext.interface_text import (
    REASON_ADOPTED_CHILD_CHANGED,
    REASON_ADOPTED_NOT_CONCEPT_CHILD,
    REASON_ADOPTION_DUPLICATE,
    REASON_ADOPTION_NEEDS_CONCEPT_STAGE,
    REASON_ADOPTION_OVER_CAP,
    REASON_ADOPTION_PARENT_CHANGED,
    REASON_ADOPTION_WITH_REPLACEMENT,
)

logger = logging.getLogger(__name__)

# 인자 이름 — 거절이 가리키는 «고칠 자리».
ADOPTED_ARGUMENT = "adopted_child_nos"
PARENT_ARGUMENT = "parent_no"
STAGE_ARGUMENT = "stage_name"
SUPERSEDES_OWN_ARGUMENT = "supersedes_own_recent_no"

# 새 concept 하나가 데려갈 수 있는 자식의 수 — 데려간 뒤 그 concept의 같은 stage 자식이 된다.
ADOPTION_MAX = SAME_STAGE_CHILDREN_MAX


@dataclass(frozen=True)
class AdoptedFacts:
    """데려갈 자식 하나의 지금 사실 — 현행(검색 가능)인가, 현재 부모, stage, head revision 번호.

    현행이 아니면(물러났거나 검색에서 빠졌으면) 나머지 칸은 ``None`` 이다.
    """

    node_no: int
    is_current: bool
    parent_no: Optional[int] = None
    stage_tag: Optional[str] = None
    revision_ordinal: Optional[int] = None


def _place(parent_no: Optional[int], stage_tag: Optional[str]) -> Dict[str, Any]:
    return {"parent_no": parent_no, "stage_tag": stage_tag}


def adoption_refusals_at_draft(
    adopted_nos: Sequence[int],
    facts: Sequence[AdoptedFacts],
    *,
    parent_no: int,
    stage_tag: str,
    concept_tags: Collection[str],
    replaces_no: Optional[int],
) -> Tuple[Refusal, ...]:
    """초안을 열 때 — 데려갈 자식이 이 부모의 같은 stage concept 자식인가.

    *facts* 는 부재·삭제 거절을 지난 번호의 사실이다(부재·삭제는 부르는 쪽이 지금의 node
    거절로 이미 냈다). 거절은 전부 FIX_ARGUMENT(argument_name adopted_child_nos)이고 모아서 낸다.
    """
    found: List[Refusal] = []
    if replaces_no is not None:
        found.append(Refusal(
            case="adoption_with_replacement",
            values={
                "argument_name": ADOPTED_ARGUMENT,
                "reason_tag": REASON_ADOPTION_WITH_REPLACEMENT,
                "expected": "no replaces_no with adopted_child_nos",
            },
        ))
    if stage_tag not in concept_tags:
        found.append(Refusal(
            case="adoption_needs_concept_stage",
            values={
                "argument_name": ADOPTED_ARGUMENT,
                "reason_tag": REASON_ADOPTION_NEEDS_CONCEPT_STAGE,
                "expected": sorted(concept_tags),
                "actual": stage_tag,
            },
        ))
    twice = sorted(number for number, count in Counter(adopted_nos).items() if count > 1)
    if twice:
        found.append(Refusal(
            case="adoption_duplicate",
            values={
                "argument_name": ADOPTED_ARGUMENT,
                "reason_tag": REASON_ADOPTION_DUPLICATE,
                # 넣을 것은 같은 자식을 한 번씩 — 번호 차례로.
                "expected": sorted(set(adopted_nos)),
                "actual": twice,
            },
        ))
    distinct = len(set(adopted_nos))
    if distinct > ADOPTION_MAX:
        found.append(Refusal(
            case="adoption_over_cap",
            values={
                "argument_name": ADOPTED_ARGUMENT,
                "reason_tag": REASON_ADOPTION_OVER_CAP,
                "expected": {"max": ADOPTION_MAX},
                "actual": distinct,
            },
        ))
    for one in facts:
        if one.is_current and one.parent_no == parent_no and one.stage_tag == stage_tag:
            continue
        found.append(Refusal(
            case="adopted_not_concept_child",
            values={
                "argument_name": ADOPTED_ARGUMENT,
                "reason_tag": REASON_ADOPTED_NOT_CONCEPT_CHILD,
                "node_no": one.node_no,
                "expected": _place(parent_no, stage_tag),
                "actual": _place(one.parent_no, one.stage_tag),
            },
        ))
    if found:
        logger.info(
            "adoption refused at draft — parent %d · stage %r · adopting %s · %s",
            parent_no,
            stage_tag,
            list(adopted_nos),
            [one.values.get("reason_tag") for one in found],
        )
    return tuple(found)


def adoption_refusals_at_commit(
    recorded: Mapping[int, int],
    facts: Sequence[AdoptedFacts],
    *,
    draft_parent_no: int,
    commit_parent_no: int,
    commit_stage_tag: str,
    concept_tags: Collection[str],
    supersedes_own_recent_no: Optional[int],
) -> Tuple[Refusal, ...]:
    """확정 때 — 장부가 쥔 자식들이 초안을 연 그대로인가, 확정이 초안의 자리를 지키는가.

    *recorded* 는 예약 장부가 쥔 {자식 번호: 초안을 열 때의 head revision 번호}이고, *facts* 는 그
    자식들의 지금 사실이다. 바뀐 자식은 자식마다 START_OVER 하나다 — 읽은 그대로 데려갈 수 없으므로
    새 초안부터 다시 연다.
    """
    found: List[Refusal] = []
    if commit_stage_tag not in concept_tags:
        found.append(Refusal(
            case="adoption_needs_concept_stage",
            values={
                "argument_name": STAGE_ARGUMENT,
                "reason_tag": REASON_ADOPTION_NEEDS_CONCEPT_STAGE,
                "expected": sorted(concept_tags),
                "actual": commit_stage_tag,
            },
        ))
    if commit_parent_no != draft_parent_no:
        found.append(Refusal(
            case="adoption_parent_changed",
            values={
                "argument_name": PARENT_ARGUMENT,
                "reason_tag": REASON_ADOPTION_PARENT_CHANGED,
                "expected": draft_parent_no,
                "actual": commit_parent_no,
            },
        ))
    if supersedes_own_recent_no is not None:
        found.append(Refusal(
            case="adoption_with_replacement",
            values={
                "argument_name": SUPERSEDES_OWN_ARGUMENT,
                "reason_tag": REASON_ADOPTION_WITH_REPLACEMENT,
                "expected": "no supersedes_own_recent_no with a draft that adopts children",
            },
        ))
    for one in facts:
        unchanged = (
            one.is_current
            and one.parent_no == draft_parent_no
            and one.stage_tag == commit_stage_tag
            and one.revision_ordinal == recorded.get(one.node_no)
        )
        if unchanged:
            continue
        logger.info(
            "adoption — node %d changed after the draft opened (current %s · parent %r · "
            "stage %r · revision %r, recorded %r), so the draft starts over",
            one.node_no,
            one.is_current,
            one.parent_no,
            one.stage_tag,
            one.revision_ordinal,
            recorded.get(one.node_no),
        )
        found.append(Refusal(
            case="adopted_child_changed",
            values={
                "reason_tag": REASON_ADOPTED_CHILD_CHANGED,
                "node_no": one.node_no,
            },
        ))
    if found:
        logger.info(
            "adoption refused at commit — draft parent %d · commit parent %d · stage %r · %s",
            draft_parent_no,
            commit_parent_no,
            commit_stage_tag,
            [one.values.get("reason_tag") for one in found],
        )
    return tuple(found)


__all__ = [
    "ADOPTED_ARGUMENT",
    "ADOPTION_MAX",
    "AdoptedFacts",
    "adoption_refusals_at_commit",
    "adoption_refusals_at_draft",
]
