"""역할 경계 판정 — 쓰기 하나를 허용·거절로 가른다.

역할은 정의가 선언하고 호출자는 그 역할을 하나 이상 선언한다. 쓰기 문이 쓰려는 stage·부모 stage·verdict
유무를 주면 이 모듈이 허용과 거절 가운데 하나와 그 근거를 답한다. 강도(역할 정책)는 쓰기 판정에 들지 않는다:

1. 선언한 역할이 없으면 거절이다 — 선언하지 않은 호출자는 어느 역할도 수행하지 않는다.
2. 위로 올리는 길은 선언한 어느 역할에나 허용이다 — 증명 stage(기본 사슬의 integration)를 그 앞 stage(implementation)
   아래에 **새로** 쓰는 재현 하나다. 이미 누운 node 를 바꾸거나 남의 node 를 대체하거나
   덮임을 신고하는 일은 재현이 아니다 — 부르는 쪽이 밝힌다.
3. 쓰려는 stage 가 쥔 역할의 쓰는 stage 안이면 허용이다 — 다만 verdict 는 그 chain 의 닫음을 쓰는 역할만 단다.
4. 그 밖은 역할 밖 쓰기이고 거절이다.

선언을 바꾸는 판정(:func:`judge_change`)도 여기 있다 — 빈 칸은 그대로 서고, 같은 역할 묶음은 무변경이며, 다른 묶음은
``warn`` 에서 바뀌고 ``refuse`` 에서 거절된다(역할 정책이 정하는 것은 역할 변경에 /clear 가 필요한가
하나다).

순수 모듈이다: 정의표와 역할의 합에만 기대고 세션·저장소·설정 파일을 모른다. 쓰기 문 → 이 모듈 한 방향이고, 이 모듈을
빼면 판정을 부르는 seam(:mod:`~lncontextservice.surface.role_gate`)만 함께 빠진다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.role_table import RoleSet
from lncontext.body.stage_work import StageWork

# 강도 설정의 값 — 저장소 설정 ``role_policy.json`` 의 ``boundary``.
BOUNDARY_WARN = "warn"
BOUNDARY_REFUSE = "refuse"
BOUNDARY_TOKENS: Tuple[str, ...] = (BOUNDARY_WARN, BOUNDARY_REFUSE)

# 판정의 종류.
ALLOW = "allow"
REFUSE = "refuse"

# 판정의 근거(로그·시험이 읽는다 — 응답의 값이 아니다).
BASIS_UNDECLARED = "no_declared_role"  # 선언하지 않은 호출자 — 거절의 근거다
BASIS_IN_WRITES = "in_writing_stages"
BASIS_ESCALATION = "escalation_path"
BASIS_VERDICT_OUTSIDE = "verdict_outside_role"
BASIS_OUTSIDE = "outside_role"

# 선언 변경의 종류.
CHANGE_SET = "set"
CHANGE_UNCHANGED = "unchanged"
CHANGE_CHANGED = "changed_without_clear"
CHANGE_REFUSED = "refused"


@dataclass(frozen=True)
class BoundaryDecision:
    """판정 하나 — 종류와 근거."""

    kind: str
    basis: str


def judge(
    process: ProcessDefinition,
    roles: RoleSet,
    stage_tag: str,
    parent_stage_tag: Optional[str],
    has_verdict: bool,
    *,
    reproduces: bool,
) -> BoundaryDecision:
    """쓰기 하나의 판정 — 모듈 도크의 차례 그대로. *reproduces* 는 이 쓰기가 새 재현일 수 있는가다."""
    if not roles.is_declared():
        return BoundaryDecision(REFUSE, BASIS_UNDECLARED)
    if reproduces and _escalates(process, stage_tag, parent_stage_tag):
        return BoundaryDecision(ALLOW, BASIS_ESCALATION)
    if stage_tag not in roles.writes:
        return BoundaryDecision(REFUSE, BASIS_OUTSIDE)
    if has_verdict and process.is_known(stage_tag) and process.closing_tag_of(stage_tag) not in roles.writes:
        return BoundaryDecision(REFUSE, BASIS_VERDICT_OUTSIDE)
    return BoundaryDecision(ALLOW, BASIS_IN_WRITES)


def judge_change(
    previous: Tuple[str, ...], requested: Tuple[str, ...], boundary: str,
) -> str:
    """선언을 바꾸는 판정 — 두 값 다 정규 꼴(:meth:`~lncontext.body.role_table.RoleTable.canonical`)이다."""
    _require_boundary(boundary)
    if not previous:
        return CHANGE_UNCHANGED if not requested else CHANGE_SET
    if previous == requested:
        return CHANGE_UNCHANGED
    return CHANGE_CHANGED if boundary == BOUNDARY_WARN else CHANGE_REFUSED


def _escalates(
    process: ProcessDefinition, stage_tag: str, parent_stage_tag: Optional[str],
) -> bool:
    """위로 올리는 길인가 — 재현(증명 stage 를 그 앞 stage 아래 쓰는 것) 하나."""
    if parent_stage_tag is None:
        return False
    work = StageWork(process)
    if stage_tag in work.before_terminal_stages():
        return parent_stage_tag in work.previous_stages(stage_tag)
    return False


def _require_boundary(boundary: str) -> None:
    if boundary not in BOUNDARY_TOKENS:
        raise ValueError(
            f"role boundary has to be one of {BOUNDARY_TOKENS}, got {boundary!r}"
        )


__all__ = [
    "ALLOW",
    "BOUNDARY_REFUSE",
    "BOUNDARY_TOKENS",
    "BOUNDARY_WARN",
    "BoundaryDecision",
    "CHANGE_CHANGED",
    "CHANGE_REFUSED",
    "CHANGE_SET",
    "CHANGE_UNCHANGED",
    "REFUSE",
    "judge",
    "judge_change",
]
