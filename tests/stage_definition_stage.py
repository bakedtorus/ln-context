"""제 이름을 쓰는 저장소의 정의를 이름으로 짓는 시험 재료 — 식별자는 이름에서 정해진다."""

from __future__ import annotations

import hashlib
import time
from typing import Callable, Dict, Mapping, Optional, Sequence, Tuple

from lncontext.body.body_assembly import attach_body_context
from lncontext.body.product_stages import PROSE_STAGES
from lncontext.body.stage_definition import RoleRecord, StageDefinition, StageRecord
from lncontext.body.stage_definition_apply import lay_definition
from lncontext.body.stage_kinds import kinds_by_position
from lncontext.interface_text import RELIABILITY_OBSERVED, RELIABILITY_UNCONFIRMED


def stage_id(name: str) -> str:
    return "stg_" + _tail(name)


def role_id(name: str) -> str:
    return "role_" + _tail(name)


def _tail(name: str) -> str:
    return hashlib.sha256(name.encode("utf-8")).hexdigest()[:10]


def everyone(stage_ids: Sequence[str]) -> RoleRecord:
    """모든 stage 를 쓰고 보고 할 일로 받으며 순서를 정하는 역할 하나."""
    written = tuple(stage_ids)
    return RoleRecord(role_id("everyone"), "everyone", writes=written, confronts=written, todo=written, orders_work=True)


def definition_of(
    order: Sequence[str],
    transitions: Optional[Mapping[str, Sequence[str]]] = None,
    kinds: Optional[Mapping[str, str]] = None,
    unconfirmed: Sequence[str] = (),
    observed: Sequence[str] = (),
    roles: Optional[Sequence[RoleRecord]] = None,
    ids: Optional[Mapping[str, str]] = None,
) -> StageDefinition:
    """*order* 와 *transitions* 는 이름이다 — 표를 안 주면 선형 chain 이고, 성격을 안 주면 위치에서 얻는다.

    *roles* 를 안 주면 모든 stage 를 쓰는 역할 하나(``everyone``)를 정의에 둔다 — 쓰려면 역할이 있어야 한다.
    """
    table: Dict[str, Tuple[str, ...]] = (
        {name: tuple(order[index + 1:index + 2]) for index, name in enumerate(order)}
        if transitions is None else {name: tuple(children) for name, children in transitions.items()}
    )
    known = {name: (ids or {}).get(name, stage_id(name)) for name in order}
    if kinds is None:
        closings = frozenset(name for name in order[1:] if not table[name])
        found = kinds_by_position(order, table, closings)
        kinds = {name: sorted(one)[0] for name, one in found.items() if len(one) == 1}
    levels = {name: RELIABILITY_UNCONFIRMED for name in unconfirmed}
    levels.update({name: RELIABILITY_OBSERVED for name in observed})
    return StageDefinition(
        stages=tuple(
            StageRecord(
                known[name], name, kind=kinds.get(name), recursive=name in table[name], reliability=levels.get(name),
            )
            for name in order
        ),
        transitions={known[name]: tuple(known[child] for child in table[name]) for name in order},
        roles=tuple((everyone([known[name] for name in order[1:]]),) if roles is None else roles),
    )




def lay(path: str, change: Callable[[StageDefinition], StageDefinition]) -> int:
    """다른 연결이 새 판을 눕힌다."""
    ctx = attach_body_context(path)
    try:
        latest = ctx.stage_definitions().latest()
        assert latest is not None
        ctx.begin_immediate()
        number = lay_definition(ctx, change(latest.definition), latest.revision_no, time.time(), "시험")
        ctx.commit()
        return number
    finally:
        ctx.close()


def in_names(text: str) -> str:
    """제품의 안내 글에 첫 이름을 채운 것 — 자리표시자를 이름으로 읽는 시험이 쓴다."""
    for name in PROSE_STAGES:
        text = text.replace("{" + name + "}", name)
    return text


__all__ = ["definition_of", "in_names", "lay", "role_id", "stage_id"]
