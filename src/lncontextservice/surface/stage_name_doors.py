"""StageNameDoors — 표면의 문마다 서는 이름의 입구와 출구.

표면 하나를 감싸고, 문(요청 dict 하나를 받아 봉투 dict 하나를 답하는 메서드)을 부르는 자리에서만 일한다:

- **입구** — stage 를 받는 인자의 지금 이름을 식별자로 바꾼다. 지금 이름이 아니면 아무것도 부르지 않고 그 자리에서
  거절한다: 식별자 꼴이면 이름을 쓰라고, 옛 이름이면 지금 이름을 함께, 그 밖이면 쓸 수 있는 지금 이름 전부를 싣는다.
  어느 경우도 대신 받아 주지 않는다.
- **출구** — 봉투 안의 식별자를 모두 지금 이름으로 적는다.

한 호출은 입구와 출구가 같은 이름 표를 쓴다 — 표는 부를 때 한 번 읽는다. 감싼 표면은 이름을 모르고, 이 모듈을 빼면
문은 식별자를 그대로 주고받는다(모듈 경계).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

from lncontext.body.notice import Notice
from lncontext.body.role_table import RoleId
from lncontext.body.stage_definition import looks_like_an_id
from lncontext.body.stage_id import StageId
from lncontext.interface_text import (
    TOOL_CREATE_DRAFT,
    TOOL_DECLARE_ROLES,
    TOOL_GET_SUBTREE,
    TOOL_MODIFY_AND_COMMIT_DRAFT,
    TOOL_MODIFY_AND_COMMIT_DRAFT_AS_VERDICT,
    TOOL_MOVE_LEAF_TO_OTHER_STAGE,
    TOOL_RETRIEVE_NODES,
)
from lncontext.body.refusal import Refusal
from lncontextservice.surface.request_shape import argument_refusal
from lncontextservice.surface.response_wire import surface_rejection_dict
from lncontextservice.surface.stage_names import NameTable, StageNames
from lncontextservice.surface.surface_rejection import SurfaceRejection
from lncontextservice.surface.surface_response import refused, with_notices

logger = logging.getLogger(__name__)

# stage 를 받는 문과 그 인자 — 문의 선언(write_shapes·read_surface)이 쥔 그 이름이다.
STAGE_ARGUMENTS: Mapping[str, str] = {
    TOOL_CREATE_DRAFT: "stage_name",
    TOOL_MODIFY_AND_COMMIT_DRAFT: "stage_name",
    TOOL_MODIFY_AND_COMMIT_DRAFT_AS_VERDICT: "stage_name",
    TOOL_MOVE_LEAF_TO_OTHER_STAGE: "new_stage_name",
    TOOL_RETRIEVE_NODES: "stage_names",
    TOOL_GET_SUBTREE: "stage_names",
}
# 역할을 받는 문과 그 인자 — 같은 입구가 역할의 이름을 식별자로 바꾼다.
ROLE_ARGUMENTS: Mapping[str, str] = {TOOL_DECLARE_ROLES: "role_names"}
# 이름이 아닌 글의 거절 경우 — 식별자 꼴, 옛 이름, 모르는 이름의 차례다.
_STAGE_CASES = ("stage_name_is_an_id", "stage_name_changed", "stage_name_unknown")
_ROLE_CASES = ("role_name_is_an_id", "role_name_changed", "role_name_unknown")
# 문을 묶은 딸린 표면을 돌려주는 메서드 — 돌려받은 것도 감싼다. 프로젝트 메시지의 문은 stage 를 나르지 않고, 기다리는 문은
# 호출 경계 밖에서 오래 서 있으므로 읽기 연결을 만지는 이 감싸기를 지나지 않는다.
_INNER_DOORS: Tuple[str, ...] = ("work_ledger_doors",)


class StageNameDoors:
    """표면 하나의 문을 이름으로 주고받게 감싼 것."""

    def __init__(
        self, inner: Any, names: Callable[[], StageNames],
        announced: Callable[[], Sequence[Notice]] = tuple,
    ) -> None:
        """*announced* 는 이 응답에 덧붙일 정의 변경 고지다 — 이름 표를 읽은 뒤에 묻는다."""
        self._inner = inner
        self._names = names
        self._announced = announced

    def __getattr__(self, attribute: str) -> Any:
        standing = getattr(self._inner, attribute)
        if not callable(standing):
            return standing
        if attribute in _INNER_DOORS:
            return lambda: StageNameDoors(standing(), self._names, self._announced)

        def call(*arguments: Any, **options: Any) -> Any:
            if not arguments or not isinstance(arguments[0], Mapping):
                return standing(*arguments, **options)
            names = self._names()
            payload, refusal = _entered(attribute, arguments[0], names)
            envelope = names.named(
                refusal if refusal is not None else standing(payload, *arguments[1:], **options)
            )
            return with_notices(envelope, self._announced()) if isinstance(envelope, dict) else envelope

        return call


def _entered(
    door: str, payload: Mapping[str, Any], names: StageNames
) -> Tuple[Mapping[str, Any], Optional[Dict[str, Any]]]:
    """입구 — 바꾼 요청이거나 거절 봉투 하나. 꼴이 틀린 인자는 손대지 않는다(형식층이 말한다)."""
    entries: List[_Entry] = []
    if door in STAGE_ARGUMENTS:
        entries = [_Entry(STAGE_ARGUMENTS[door], names.stages, StageId, _STAGE_CASES)]
    elif door in ROLE_ARGUMENTS:
        entries = [_Entry(ROLE_ARGUMENTS[door], names.roles, RoleId, _ROLE_CASES)]
    for entry in entries:
        payload, refusal = _entered_one(door, entry, payload)
        if refusal is not None:
            return payload, refusal
    return payload, None


def _entered_one(
    door: str, entry: "_Entry", payload: Mapping[str, Any]
) -> Tuple[Mapping[str, Any], Optional[Dict[str, Any]]]:
    if entry.argument not in payload:
        return payload, None
    given = payload[entry.argument]
    if isinstance(given, str):
        if not given.strip():
            return payload, None
        found = entry.table.id_of(given)
        if found is None:
            return payload, _refusal(door, entry, [given], given)
        return {**payload, entry.argument: entry.wrap(found)}, None
    if isinstance(given, (list, tuple)) and all(isinstance(one, str) for one in given):
        ids = [entry.table.id_of(one) for one in given]
        unknown = [one for one, found in zip(given, ids) if found is None]
        if unknown:
            return payload, _refusal(door, entry, unknown, unknown)
        return {**payload, entry.argument: [entry.wrap(found) for found in ids if found is not None]}, None
    return payload, None


@dataclass(frozen=True)
class _Entry:
    """이름을 받는 인자 하나 — 이름 표, 값 객체, 거절 경우."""

    argument: str
    table: NameTable
    wrap: Callable[[str], str]
    cases: Tuple[str, str, str]


def _refusal(door: str, entry: _Entry, unknown: List[str], actual: Any) -> Dict[str, Any]:
    one = _fault(entry, unknown, actual)
    logger.info("%s refused — %s %r is not a name of this store (%s)", door, entry.argument, unknown, one.case)
    return refused(door, surface_rejection_dict(SurfaceRejection(door, one)), ())


def _fault(entry: _Entry, unknown: List[str], actual: Any) -> Refusal:
    an_id, changed, stranger = entry.cases
    expected = list(entry.table.all_names())
    renamed = [entry.table.current_name_of_former(one) for one in unknown]
    case = stranger
    if any(looks_like_an_id(one) for one in unknown):
        case = an_id
    elif all(one is not None for one in renamed):
        case, expected = changed, [one for one in renamed if one is not None]
    return argument_refusal(case, entry.argument, expected, actual)


__all__ = ["ROLE_ARGUMENTS", "STAGE_ARGUMENTS", "StageNameDoors"]
