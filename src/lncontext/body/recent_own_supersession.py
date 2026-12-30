"""방금 쓴 제 node를 확정하면서 바로 물리는 가벼운 길의 판정.

말을 다 듣기 전에 먼저 써 둔 node X를, 이어진 말을 듣고 고쳐 쓴 새 node가 대신하는
자리다. 작업 축의 대체 근거는 reflection이어야 하지만 방금 쓴 node 아래에는
reflection이 설 integration이 없다. 그래서 X가 다섯 조건을 모두 갖추면 새 node 자신을
근거로 그 자리에서 X를 물린다: 같은 세션이 썼다 · 확정된 지 1시간 안이다 · 자식이 없다 ·
새 node와 같은 stage다 · 새 node가 X를 인용한다. 하나라도 어긋나면 이 길은 거절되고
설계의 절차가 남는다.

★**기존 대체의 불변식 둘을 이 길도 지킨다**. 새 node의 부모가 X면 확정
순간 새 node가 X의 자식이 되므로 자식 수에 센다 — 이 길로 물러난 X는 자식이 없었다는
불변식이 그것으로 선다. 그리고 새 node의 번호는 X보다 커야 한다 — 번호의 대소가 대체의
시간 순서를 대신한다.

모듈 경계: 판정 함수 하나가 명시 인자만 받고 저장소를 읽지 않는다. 재료를 읽어 넘기고
통과한 뒤 쓰는 일은 :class:`~lncontext.body.register_op.RegisterOp` 하나가 진다. 이 모듈은
카탈로그와 :func:`~lncontext.body.write_checks.fix_argument` 만 import 한다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

from lncontext.body.refusal import Refusal
from lncontext.body.reservation_ledger import DRAFT_OPEN_SECONDS
from lncontext.body.write_checks import fix_argument
from lncontext.interface_text import (
    REASON_CALLER_UNKNOWN,
    REASON_CITATION_ABSENT,
    REASON_HAS_CHILDREN,
    REASON_NODE_NOT_CURRENT,
    REASON_NOT_SAME_SESSION,
    REASON_PAST_RECENT_WINDOW,
    REASON_STAGE_DIFFERS,
    REASON_SUCCESSOR_NOT_NEWER,
)

logger = logging.getLogger(__name__)

# 확정 문의 인자 이름.
RECENT_OWN_SUPERSEDE_ARGUMENT = "supersedes_own_recent_no"
# 가벼운 길이 열리는 창 — 초안이 열려 있는 시간과 같은 한 시간.
RECENT_OWN_SUPERSEDE_SECONDS = DRAFT_OPEN_SECONDS


@dataclass(frozen=True)
class SupersededCandidate:
    """물릴 X의 저장 사실 — 현행이 아니면 나머지 칸은 읽지 않는다."""

    node_no: int
    is_current: bool
    stage_tag: Optional[str] = None
    child_count: int = 0
    first_caller_key: Optional[str] = None
    first_captured_at: float = 0.0


@dataclass(frozen=True)
class SupersedingCommit:
    """X를 대신한다고 밝힌 이 확정의 값."""

    node_no: int
    parent_no: int
    stage_tag: str
    caller_key: Optional[str]
    cited_nos: Tuple[int, ...]
    now: float


def recent_own_supersession_refusals(
    candidate: SupersededCandidate,
    commit: SupersedingCommit,
    session_of: Callable[[str], str],
) -> Tuple[Refusal, ...]:
    """어긋난 조건마다 FIX_ARGUMENT 하나 — 비면 이 확정이 X를 물려도 된다.

    *session_of* 는 호출자 key에서 세션 부분을 떼는 함수다 — 세션 key의 꼴은 호출 귀속이
    정하므로 그 자리가 넘긴다. X가 현행이 아니면 다른 재료가 무의미하므로 그 거절 하나만 낸다.
    """
    target = candidate.node_no
    if not candidate.is_current:
        return (_own_recent_refusal("own_recent_node_not_current", REASON_NODE_NOT_CURRENT, target, expected="a current node"),)
    found: List[Refusal] = []
    if commit.node_no <= target:
        found.append(
            _own_recent_refusal(
                "own_recent_successor_not_newer",
                REASON_SUCCESSOR_NOT_NEWER, target,
                expected={"min": target + 1}, actual=commit.node_no,
            )
        )
    if candidate.stage_tag != commit.stage_tag:
        found.append(
            _own_recent_refusal(
                "own_recent_stage_differs",
                REASON_STAGE_DIFFERS, target,
                expected=commit.stage_tag, actual=candidate.stage_tag,
            )
        )
    children = candidate.child_count + (1 if commit.parent_no == target else 0)
    if children:
        found.append(_own_recent_refusal("own_recent_has_children", REASON_HAS_CHILDREN, target, expected=0, actual=children))
    if not candidate.first_caller_key or not commit.caller_key:
        found.append(_own_recent_refusal("own_recent_caller_unknown", REASON_CALLER_UNKNOWN, target,
                              expected="a node this attributed session committed"))
    elif session_of(candidate.first_caller_key) != session_of(commit.caller_key):
        found.append(_own_recent_refusal("own_recent_not_same_session", REASON_NOT_SAME_SESSION, target,
                              expected="a node this same session committed"))
    elapsed = commit.now - candidate.first_captured_at
    if elapsed > RECENT_OWN_SUPERSEDE_SECONDS:
        found.append(
            _own_recent_refusal(
                "own_recent_past_recent_window",
                REASON_PAST_RECENT_WINDOW, target,
                expected={"max": RECENT_OWN_SUPERSEDE_SECONDS}, actual=round(elapsed, 3),
            )
        )
    if target not in commit.cited_nos:
        found.append(_own_recent_refusal("own_recent_citation_absent", REASON_CITATION_ABSENT, target, expected={"cited_nos": [target]}))
    logger.debug(
        "recent own supersession check — node %d over node %d · violations %s",
        commit.node_no,
        target,
        [one.values.get("reason_tag") for one in found],
    )
    return tuple(found)


def _own_recent_refusal(case: str, reason_tag: str, node_no: int, **values: object) -> Refusal:
    return fix_argument(
        case, RECENT_OWN_SUPERSEDE_ARGUMENT, reason_tag=reason_tag, node_no=node_no, **values
    )


__all__ = [
    "RECENT_OWN_SUPERSEDE_ARGUMENT",
    "RECENT_OWN_SUPERSEDE_SECONDS",
    "SupersededCandidate",
    "SupersedingCommit",
    "recent_own_supersession_refusals",
]
