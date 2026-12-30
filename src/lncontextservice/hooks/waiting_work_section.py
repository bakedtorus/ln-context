"""새 세션 첫 공급의 밀린 일 절.

``get_waiting_work`` 와 같은 계산(:class:`~lncontext.body.waiting_work_view.WaitingWorkView`)
을 평문 몇 줄로 옮긴다. 맨 위 concept 묶음 몇 줄과 할 수 있는 일 앞 세 줄이고, 글자 예산
안이다. 크기는 concept 수와 예산이 정하고 밀린 수에 비례하지 않는다.

절은 공급받는 세션이 쥔 역할의 TODO stage 의 일만 센다. 역할이 없으면(새 세션의 첫
공급은 언제나 그렇다) 모든 stage를 센다. 대기가 없으면 빈 절이다 — «남은 일 0건»을 매 세션 첫머리에 말하지
않는다(:meth:`~lncontextservice.hooks.supply_material.SupplyMaterial.is_empty` 와 같은 이유).

이 절은 값이지 지시가 아니다. «지금 요청보다 앞서지 않는다»는 뜻은 머리줄이 진다.
"""

from __future__ import annotations

import logging
from typing import List

from lncontext.body.body_context import BodyContext
from lncontext.body.role_table import RoleSet
from lncontext.body.waiting_work_view import READY_ROWS_SHOWN, WaitingWorkView
from lncontext.interface_text import text

logger = logging.getLogger(__name__)

SURFACE = "session_supply"


def waiting_work_section(
    ctx: BodyContext, roles: RoleSet, max_chars: int
) -> str:
    """절 한 벌 — 대기가 없거나 셀 stage에 대기가 없으면 빈 문자열."""
    report = WaitingWorkView(ctx).report(SURFACE, roles=roles)
    rows = list(report.ready_rows)
    if roles.is_declared() and not rows:
        logger.debug("supply — no ready work for the roles %s", list(roles.role_ids))
        return ""
    if not report.groups:
        return ""
    lines: List[str] = [text("hook.supply.waiting_work_header")]
    used = len(lines[0])
    ready_lines = [
        text(
            "hook.supply.waiting_work_ready_row",
            node_no=row.node_no,
            stage="" if row.stage_tag is None else ctx.process_definition().name_of(row.stage_tag),
            summary=row.summary_text,
            priority=row.priority_tag,
        )
        for row in rows[:READY_ROWS_SHOWN]
    ]
    ready_header = text("hook.supply.waiting_work_ready_header")
    # 행 셋과 «더 있다» 한 줄의 자리를 먼저 떼어 둔다 — 묶음이 그 자리를 먹지 않게.
    omitted_widest = text("hook.supply.waiting_work_omitted", count=len(report.groups))
    reserved = (
        len(ready_header) + 1
        + sum(len(one) + 1 for one in ready_lines)
        + len(omitted_widest) + 1
    )
    shown = 0
    for group in report.groups:
        line = text(
            "hook.supply.waiting_work_group",
            node_no=group.node_no,
            summary=group.summary_text,
            waiting_count=group.waiting_count,
            ready_count=group.ready_count,
            blocked_count=group.blocked_count,
        )
        if used + len(line) + 1 + reserved > max_chars:
            break
        lines.append(line)
        used += len(line) + 1
        shown += 1
    if shown < len(report.groups):
        lines.append(
            text("hook.supply.waiting_work_omitted", count=len(report.groups) - shown)
        )
    if ready_lines:
        lines.append(ready_header)
        lines.extend(ready_lines)
    section = "\n".join(lines)
    logger.debug(
        "supply — waiting work section: %d of %d groups, %d ready rows, %d chars",
        shown,
        len(report.groups),
        len(ready_lines),
        len(section),
    )
    return section

