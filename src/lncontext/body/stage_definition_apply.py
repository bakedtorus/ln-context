"""StageDefinitionApply — 새 판 하나를 눕히고, 닫힘이 달라지면 상태 표를 같은 트랜잭션에서 다시 접는다.

판정(미리 보기의 확인값, chain 의 자리, 이름의 규칙)은 부르는 쪽이 이미 했다. 이 모듈은 쓰기만 한다: 마지막 판이 부르는
쪽이 본 판과 같을 때만 줄 하나를 더하고, 닫힘 계산에 드는 것(전이·성격·재귀·닫음)이 앞 판과 다르면 파생 상태 표를 전량
다시 세운다. 이름·역할·문구만 바뀐 판은 상태 표를 건드리지 않는다. 커밋은 부르는 쪽의 트랜잭션이 진다.
"""

from __future__ import annotations

import logging
from typing import Any, Optional, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.stage_definition import StageDefinition

logger = logging.getLogger(__name__)


class DefinitionMovedUnderApply(Exception):
    """본 판과 지금 마지막 판이 다르다 — 아무것도 쓰지 않았다."""


def lay_definition(
    ctx: BodyContext, definition: StageDefinition, seen_revision_no: int, now: float, applied_by: Optional[str]
) -> int:
    """새 판의 번호 — 쓰기 잠금을 쥔 트랜잭션 안에서 부른다."""
    store = ctx.stage_definitions()
    latest = store.latest()
    if latest is None or latest.revision_no != seen_revision_no:
        raise DefinitionMovedUnderApply(
            f"the definition was read at revision {seen_revision_no} and stands at "
            f"{0 if latest is None else latest.revision_no}"
        )
    number = store.append(definition, now, applied_by)
    ctx.follow_definition()
    if _folding_parts(latest.definition) != _folding_parts(definition):
        ctx.tree_state().rebuild()
        logger.info("stage definition revision %d changes what closes a node; the derived states were folded again", number)
    return number


def _folding_parts(definition: StageDefinition) -> Tuple[Any, ...]:
    """닫힘 계산이 읽는 것 — stage 와 그 성격·재귀, 전이."""
    return (
        tuple((one.stage_id, one.kind, one.recursive) for one in definition.stages),
        tuple(sorted((parent, children) for parent, children in definition.transitions.items())),
    )


__all__ = ["DefinitionMovedUnderApply", "lay_definition"]
