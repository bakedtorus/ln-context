"""물러난 stage 에 남은 열린 일과, 아무것도 열려 있지 않아 설명에서 빠지는 stage.

물러남은 정의의 칸이다: 근거가 된 결정의 번호와 갈 stage(없을 수 있다). 물러난 stage 에는 어느 역할도 새로 쓰지 못하고
(:meth:`~lncontext.body.process_definition.ProcessDefinition.takes_new_writes`), 처리할 일은 그 stage 에 열린 node 다.
열린 node 가 하나도 없으면 그 stage 는 설명과 선언에서 빠진다. 이 판정은 저장하지 않고 물을 때 센다.

정의표와 파생 상태 표의 조회만 읽는다 — 표면을 모른다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, FrozenSet, Iterable, List, Optional, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.stage_id import StageId
from lncontext.body.tree_state_gate import TreeStateGate
from lncontext.body.tree_status import OPEN

SURFACE = "stage_retirement"


@dataclass(frozen=True)
class RetiredWork:
    """물러난 stage 하나의 열린 node 들 — 처리할 일이다."""

    stage_id: StageId
    goes_to: Optional[StageId]
    closing: Optional[StageId]
    decision_no: Optional[int]
    open_nos: Tuple[int, ...]


def retired_work(ctx: BodyContext) -> Tuple[RetiredWork, ...]:
    """물러난 stage 마다 열린 현행 node — 열린 것이 없는 stage 는 줄이 없다."""
    process = ctx.process_definition()
    found: Dict[str, List[int]] = {tag: [] for tag in process.retired_tags()}
    if not found:
        return ()
    projection = ctx.projection()
    for row in TreeStateGate(ctx).reading(SURFACE).each():
        if row.state != OPEN:
            continue
        tag = projection.stage_tag_of(row.item_no)
        if tag in found:
            found[tag].append(row.item_no)
    work: List[RetiredWork] = []
    for tag in process.retired_tags():
        retirement = process.retirement_of(tag)
        if found[tag] and retirement is not None:
            goes_to = None if retirement.goes_to is None else StageId(retirement.goes_to)
            work.append(RetiredWork(
                tag, goes_to, process.closing_tag_of(tag), retirement.decision_no, tuple(sorted(found[tag])),
            ))
    return tuple(work)


def unspoken_stages(ctx: BodyContext) -> FrozenSet[str]:
    """설명과 선언에서 빠지는 stage — 열린 node 가 없는 물러난 stage 와, 그 아래에만 서는 닫음."""
    return unspoken_of(ctx.process_definition(), [one.stage_id for one in retired_work(ctx)])


def unspoken_of(process: ProcessDefinition, with_open_nodes: Iterable[str] = ()) -> FrozenSet[str]:
    """열린 node 가 있는 물러난 stage 를 알 때의 같은 계산 — 저장소가 아직 없으면 열린 것도 없다."""
    gone = set(process.retired_tags()) - set(with_open_nodes)
    for closing in process.disposition_tags() if gone else ():
        parents = [one for one in process.chain_order() if one != closing and closing in process.allowed_from(one)]
        if parents and all(one in gone for one in parents):
            gone.add(closing)
    return frozenset(gone)


__all__ = ["RetiredWork", "retired_work", "unspoken_of", "unspoken_stages"]
