"""WaitingWorkView — 밀린 일 조회의 뷰.

``get_waiting_work`` 가 답하는 것을 세운다. 기점이 없으면 활성 세대(이어받히지 않은
generation) 전부를 걷고, 기점이 있으면 그 기점이 속한 세대를 걷되 기점과 그 아래의 일만
싣는다 — legacy 세대의 번호를 주면 그 세대를 같은 꼴로 걷는다. 답은 맨 위
concept마다의 묶음과 할 수 있는 일의 행 전량이고, 글자 예산에 맞춰 자르는 것은 응답
조립의 몫이다(:func:`~lncontextservice.surface.response_wire.waiting_work_dict`).

상태 원장은 다른 읽기 문처럼 게이트(:class:`~lncontext.body.tree_state_gate.
TreeStateGate`)로 대조해 읽는다 — 표가 사건에 뒤졌으면 그 자리에서 다시 세운다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.read_rejection import ReadRejection
from lncontext.body.refusal import Refusal
from lncontext.body.role_table import UNDECLARED, RoleSet
from lncontext.body.stage_retirement import RetiredWork, retired_work
from lncontext.body.tree_state_gate import TreeStateGate
from lncontext.body.work_computation import WorkState, ancestors_or_self, generation_of
from lncontext.body.work_queries import (
    ReadyRow,
    WaitingGroup,
    read_work_state,
    read_work_state_of_every_generation,
    ready_rows,
    waiting_groups,
)
from lncontext.interface_text import REASON_NODE_NOT_CURRENT

logger = logging.getLogger(__name__)

ORIGIN_ARGUMENT = "origin_no"
# 밀린 일의 답이 concept 묶음보다 먼저 자리를 잡아 보이는 할 수 있는 일 행의 수(설계 «ready_rows 셋») —
# 공급의 절과 get_waiting_work의 답이 이 수 하나를 쓴다.
READY_ROWS_SHOWN = 3


@dataclass(frozen=True)
class WaitingWorkReport:
    """밀린 일의 답 — 걸은 세대·concept 묶음·할 수 있는 일(차례대로)·거른 쓰기 집합."""

    scope_generation_nos: Tuple[int, ...]
    groups: Tuple[WaitingGroup, ...]
    ready_rows: Tuple[ReadyRow, ...]
    # 몫을 거른 역할 — 비었으면 거르지 않았다.
    role_ids: Tuple[str, ...] = ()
    # 물러난 stage 에 남은 열린 node — 그것이 갈 stage 를 쓰는 역할의 몫이다.
    retired: Tuple[RetiredWork, ...] = ()


def _owed_to(work: RetiredWork, roles: RoleSet) -> bool:
    """갈 stage 를 쓰는 역할의 몫 — 갈 stage 가 없으면 순서를 정하는 역할의 몫이고, 미선언이면 전부 보인다."""
    if not roles.is_declared():
        return True
    return roles.orders_work if work.goes_to is None else work.goes_to in roles.writes


class WaitingWorkView:
    """밀린 일의 조회 — 계산은 순수 모듈, 이 뷰는 기점과 범위만 정한다."""

    def __init__(self, ctx: BodyContext) -> None:
        self._ctx = ctx
        self._gate = TreeStateGate(ctx)

    def state_of_every_generation(self, surface: str) -> WorkState:
        """node마다의 일 상태를 싣는 읽기 문이 쓰는 계산 — 모든 세대를 걷는다."""
        return read_work_state_of_every_generation(
            self._ctx, reading=self._gate.reading(surface)
        )

    def report(
        self,
        surface: str,
        origin_no: Optional[int] = None,
        roles: RoleSet = UNDECLARED,
    ) -> WaitingWorkReport:
        """밀린 일 — *roles* 를 선언했으면 그 TODO stage 의 대기만 센다.

        남은 일 지도와 같은 범위다. 선언이 없으면 거르지 않는다.
        """
        reading = self._gate.reading(surface)
        owed = set(roles.todo) if roles.is_declared() else None
        if origin_no is None:
            state = read_work_state(self._ctx, reading=reading)
        else:
            base = read_work_state(self._ctx, scope_generation_nos=(), reading=reading)
            nodes = base.material.nodes
            node = nodes.get(origin_no)
            generation = (
                None
                if node is None
                else generation_of(origin_no, nodes, base.material.generation_stage_tags)
            )
            if generation is None:
                raise ReadRejection(
                    surface,
                    Refusal(
                        "waiting_origin_not_current",
                        {
                            "argument_name": ORIGIN_ARGUMENT,
                            "reason_tag": REASON_NODE_NOT_CURRENT,
                            "node_no": origin_no,
                            "expected": "a current generation or a node under one",
                        },
                    ),
                )
            state = read_work_state(
                self._ctx, scope_generation_nos=(generation,), reading=reading
            )
        under = (
            None
            if origin_no is None
            else {
                one
                for one in state.waiting_nos
                if origin_no in ancestors_or_self(one, state.material.nodes)
            }
        )
        # 기점이 있으면 묶음의 수도 기점과 그 아래의 대기만 센다.
        groups = waiting_groups(self._ctx, state, owed, under)
        rows = tuple(
            row
            for row in ready_rows(self._ctx, state, owed)
            if under is None or row.node_no in under
        )
        logger.debug(
            "%s — origin %s · owed stages %s · generations %s · %d groups · %d ready rows",
            surface,
            origin_no,
            None if owed is None else sorted(owed),
            sorted(state.scope_generation_nos),
            len(groups),
            len(rows),
        )
        return WaitingWorkReport(
            scope_generation_nos=tuple(sorted(state.scope_generation_nos)),
            groups=groups,
            ready_rows=rows,
            role_ids=tuple(roles.role_ids),
            retired=tuple(one for one in retired_work(self._ctx) if _owed_to(one, roles)),
        )


__all__ = ["ORIGIN_ARGUMENT", "READY_ROWS_SHOWN", "WaitingWorkReport", "WaitingWorkView"]
