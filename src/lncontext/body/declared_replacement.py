"""초안이 밝힌 대체의 판정.

상한에 닿은 부모 아래에서도 자식 하나를 제자리에서 고쳐 쓸 수 있어야 한다. 대체는 자식
하나가 들고 하나가 나가므로 같은 stage 자식 수를 늘리지 않는다. 그래서 초안은 대체할
node(``replaces_no``)를 밝히고, 그 초안의 확정은 그 node를 같은 트랜잭션에서 물려야만
선다. 물리는 길은 둘이다 — 같은 세션이 한 시간 안에 쓴 node면 ``supersedes_own_recent_no``,
그 밖이면 reflection 근거 ``replacement_reason_no`` 다. 밝힌 대체는 상한
판정을 지나친다(그 판정은 부르는 쪽이 건너뛴다).

모듈 경계: 판정 함수 둘이 명시 인자(사실 값객체)만 받고 저장소를 읽지 않는다. 사실을 읽는
일은 :meth:`~lncontext.body.write_checks.WriteChecks.replaced_facts` 가, 근거 자격은
:class:`~lncontext.body.supersession_validation.SupersessionValidation` 이 진다. 이 모듈은
카탈로그와 거절 값객체만 import 한다(write_checks가 이 모듈을 부르므로).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from lncontext.body.refusal import Refusal
from lncontext.interface_text import (
    REASON_REPLACED_NOT_CURRENT,
    REASON_REPLACED_NOT_SIBLING,
    REASON_REPLACEMENT_MISMATCH,
    REASON_REPLACEMENT_NOT_RETIRED,
    REASON_REPLACEMENT_PATHS_BOTH,
    REASON_REPLACEMENT_UNDECLARED,
    REFUSAL_EXPLANATION_KEY,
)

logger = logging.getLogger(__name__)

# 인자 이름 — 거절이 가리키는 «고칠 자리».
REPLACES_ARGUMENT = "replaces_no"
REPLACEMENT_REASON_ARGUMENT = "replacement_reason_no"
SUPERSEDES_OWN_ARGUMENT = "supersedes_own_recent_no"
PARENT_ARGUMENT = "parent_no"
STAGE_TAG_ARGUMENT = "stage_name"

# 대체 문의 근거 거절이 가리키던 인자들 — 확정 문에서는 replacement_reason_no 한 자리다.
_SUPERSEDE_REASON_ARGUMENTS = ("reason_no", "leaf_no")


@dataclass(frozen=True)
class ReplacedFacts:
    """밝힌 대체 대상의 지금 사실 — 현행(검색 가능)인가, 현재 부모, stage."""

    node_no: int
    is_current: bool
    parent_no: Optional[int] = None
    stage_tag: Optional[str] = None


@dataclass(frozen=True)
class ReplacingCommit:
    """대체를 밝힌 초안의 확정 값 — 확정의 부모·stage와 물리는 두 길."""

    parent_no: int
    stage_tag: str
    supersedes_own_recent_no: Optional[int] = None
    replacement_reason_no: Optional[int] = None


def _replaced_place(facts: ReplacedFacts) -> Dict[str, Any]:
    return {"parent_no": facts.parent_no, STAGE_TAG_ARGUMENT: facts.stage_tag}


def replaced_sibling_refusal(
    facts: ReplacedFacts, parent_no: int, stage_tag: str
) -> Optional[Refusal]:
    """초안을 열 때 — 대체할 node가 parent_no의 같은 stage 현행 자식인가."""
    if (
        facts.is_current
        and facts.parent_no == parent_no
        and facts.stage_tag == stage_tag
    ):
        return None
    logger.info(
        "declared replacement refused at draft — node %d is not a current %r "
        "child of %d (current %s · parent %r · stage %r)",
        facts.node_no,
        stage_tag,
        parent_no,
        facts.is_current,
        facts.parent_no,
        facts.stage_tag,
    )
    values: Dict[str, Any] = {
        "argument_name": REPLACES_ARGUMENT,
        "reason_tag": REASON_REPLACED_NOT_SIBLING,
        "node_no": facts.node_no,
    }
    # 물러난 대상은 자리가 없다 — 그때 넣을 것은 이 부모·stage의 현행 자식이다.
    values["expected"] = (
        _replaced_place(facts) if facts.is_current
        else "a current child of parent_no on this stage"
    )
    return Refusal(case="replaced_not_sibling_at_draft", values=values)


def declared_replacement_refusals(
    declared: Optional[ReplacedFacts], commit: ReplacingCommit
) -> Tuple[Refusal, ...]:
    """확정 때 — 선언과 확정이 맞물리는가. 근거 자격은 여기서 보지 않는다.

    선언이 무효가 되었으면(대상이 물러남) 그 하나만 낸다 — 나머지 판정의 재료가 없다.
    """
    if declared is None:
        if commit.replacement_reason_no is None:
            return ()
        return (
            Refusal(
                case="replacement_undeclared",
                values={
                    "argument_name": REPLACEMENT_REASON_ARGUMENT,
                    "reason_tag": REASON_REPLACEMENT_UNDECLARED,
                    "expected": "no replacement_reason_no without replaces_no on the draft",
                },
            ),
        )
    if not declared.is_current:
        logger.info(
            "declared replacement — node %d left the current tree after the "
            "draft opened, so the draft starts over",
            declared.node_no,
        )
        return (
            Refusal(
                case="replaced_not_current",
                values={
                    "reason_tag": REASON_REPLACED_NOT_CURRENT,
                    "node_no": declared.node_no,
                },
            ),
        )
    found: List[Refusal] = []
    for argument_name, differs in (
        (PARENT_ARGUMENT, declared.parent_no != commit.parent_no),
        (STAGE_TAG_ARGUMENT, declared.stage_tag != commit.stage_tag),
    ):
        if differs:
            found.append(
                Refusal(
                    case="replaced_not_sibling_at_commit",
                    values={
                        "argument_name": argument_name,
                        "reason_tag": REASON_REPLACED_NOT_SIBLING,
                        "node_no": declared.node_no,
                        "expected": _replaced_place(declared),
                    },
                )
            )
    own = commit.supersedes_own_recent_no
    reason = commit.replacement_reason_no
    if own is not None and reason is not None:
        found.append(
            Refusal(
                case="replacement_paths_both",
                values={
                    "argument_name": REPLACEMENT_REASON_ARGUMENT,
                    "reason_tag": REASON_REPLACEMENT_PATHS_BOTH,
                    "node_no": declared.node_no,
                    "expected": "only one of replacement_reason_no and supersedes_own_recent_no",
                },
            )
        )
    elif own is not None and own != declared.node_no:
        found.append(
            Refusal(
                case="replacement_mismatch",
                values={
                    "argument_name": SUPERSEDES_OWN_ARGUMENT,
                    "reason_tag": REASON_REPLACEMENT_MISMATCH,
                    "node_no": declared.node_no,
                    "expected": declared.node_no,
                    "actual": own,
                },
            )
        )
    elif own is None and reason is None:
        found.append(
            Refusal(
                case="replacement_not_retired",
                values={
                    "argument_name": REPLACEMENT_REASON_ARGUMENT,
                    "reason_tag": REASON_REPLACEMENT_NOT_RETIRED,
                    "node_no": declared.node_no,
                    # 물림의 근거는 integration도 된다.
                    "expected": (
                        "an integration among the replaced node's descendants or a reflection anywhere, "
                        "or supersedes_own_recent_no"
                    ),
                },
            )
        )
    if found:
        logger.info(
            "declared replacement of node %d refused at commit — %s",
            declared.node_no,
            [one.values.get("reason_tag") for one in found],
        )
    return tuple(found)


def as_replacement_reason_refusal(refusal: Refusal) -> Refusal:
    """대체 문의 근거 거절 하나를 확정 문의 replacement_reason_no 거절로.

    인자 이름만 바꾸고, 대체 문에만 허용된 설명 칸은 뗀다(확정 문은 그 칸을 싣지 않는다 —
    조건은 확정 문의 설명이 나른다). 아직 서지 않은 후계의 자리처럼 값이 빈 requirements
    칸도 뗀다.
    """
    values = {
        name: value
        for name, value in refusal.values.items()
        if name != REFUSAL_EXPLANATION_KEY
    }
    if values.get("argument_name") in _SUPERSEDE_REASON_ARGUMENTS:
        values["argument_name"] = REPLACEMENT_REASON_ARGUMENT
    requirements = values.get("requirements")
    if isinstance(requirements, dict):
        kept = {name: value for name, value in requirements.items() if value is not None}
        if kept:
            values["requirements"] = kept
        else:
            del values["requirements"]
    return Refusal(case=refusal.case, values=values)


__all__ = [
    "REPLACEMENT_REASON_ARGUMENT",
    "REPLACES_ARGUMENT",
    "ReplacedFacts",
    "ReplacingCommit",
    "as_replacement_reason_refusal",
    "declared_replacement_refusals",
    "replaced_sibling_refusal",
]
