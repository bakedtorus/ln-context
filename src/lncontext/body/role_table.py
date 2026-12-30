"""RoleTable — 한 판의 역할 정의와, 한 호출자가 쥔 역할들의 합.

역할은 정의가 선언한다: 쓰는 stage, 대면 stage, TODO stage, 순서를 정하는 일(``orders_work``). stage 의 자리에서 설계자·
구현자·리뷰어를 추정하던 계산의 자리를 이 표가 대신한다. 여러 역할을 함께 선언하면 네 칸이 모두 합쳐지고,
쓰는 stage 는 언제나 대면 stage 에 든다.

판에서 사라진 역할의 식별자는 조용히 빠진다 — 남은 것이 없으면 미선언이다. 순수 모듈이다: 저장소도 세션도 모른다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterable, Sequence, Tuple

from lncontext.body.stage_id import StageId


class RoleId(str):
    """역할의 식별자 — 응답의 출구가 이 타입만 지금 이름으로 바꾼다."""

    __slots__ = ()


@dataclass(frozen=True)
class RoleRecord:
    """역할 하나 — 식별자, 이름, 쓰는·대면·TODO stage, 순서를 정하는 일."""

    role_id: str
    name: str
    writes: Tuple[str, ...]
    confronts: Tuple[str, ...]
    todo: Tuple[str, ...]
    orders_work: bool = False


@dataclass(frozen=True)
class RoleSet:
    """한 호출자가 쥔 역할들의 합 — stage 는 모두 정의의 차례다."""

    role_ids: Tuple[RoleId, ...] = ()
    writes: Tuple[StageId, ...] = ()
    confronts: Tuple[StageId, ...] = ()
    todo: Tuple[StageId, ...] = ()
    orders_work: bool = False

    def is_declared(self) -> bool:
        return bool(self.role_ids)


UNDECLARED = RoleSet()


class RoleTable:
    """한 판의 역할들 — 조회만 한다."""

    def __init__(self, roles: Sequence[RoleRecord] = (), stage_order: Sequence[str] = ()) -> None:
        self._roles: Tuple[RoleRecord, ...] = tuple(roles)
        self._order: Tuple[str, ...] = tuple(stage_order)

    def each(self) -> Tuple[RoleRecord, ...]:
        return self._roles

    def ids(self) -> Tuple[RoleId, ...]:
        return tuple(RoleId(one.role_id) for one in self._roles)

    def names(self) -> Dict[str, str]:
        """식별자마다 지금 이름."""
        return {one.role_id: one.name for one in self._roles}

    def name_of(self, role_id: str) -> str:
        return self.names().get(role_id, str(role_id))

    def canonical(self, role_ids: Iterable[str]) -> Tuple[RoleId, ...]:
        """역할 묶음의 정규 꼴 — 이 판에 있는 것만, 중복 없이 정의의 차례."""
        wanted = set(role_ids)
        return tuple(one for one in self.ids() if one in wanted)

    def role_set(self, role_ids: Iterable[str]) -> RoleSet:
        """그 역할들의 합 — 이 판에 남은 역할이 없으면 미선언이다."""
        held = [one for one in self._roles if one.role_id in set(role_ids)]
        if not held:
            return UNDECLARED
        return RoleSet(
            role_ids=tuple(RoleId(one.role_id) for one in held),
            writes=self._ordered(stage for one in held for stage in one.writes),
            confronts=self._ordered(stage for one in held for stage in (*one.confronts, *one.writes)),
            todo=self._ordered(stage for one in held for stage in one.todo),
            orders_work=any(one.orders_work for one in held),
        )

    def writers_of(self, stage_id: str) -> Tuple[RoleId, ...]:
        """그 stage 를 쓰는 역할들 — 거절의 expected 다."""
        return tuple(RoleId(one.role_id) for one in self._roles if stage_id in one.writes)

    def writers_of_any(self, stage_ids: Iterable[str]) -> Tuple[RoleId, ...]:
        wanted = set(stage_ids)
        return tuple(RoleId(one.role_id) for one in self._roles if wanted & set(one.writes))

    def orderers(self) -> Tuple[RoleId, ...]:
        """순서를 정하는 일을 하는 역할들."""
        return tuple(RoleId(one.role_id) for one in self._roles if one.orders_work)

    def unwritten(self, stage_ids: Iterable[str]) -> Tuple[str, ...]:
        """어느 역할도 쓰지 않는 stage — 적용이 알린다."""
        written = {stage for one in self._roles for stage in one.writes}
        return tuple(one for one in stage_ids if one not in written)

    def _ordered(self, stages: Iterable[str]) -> Tuple[StageId, ...]:
        wanted = set(stages)
        return tuple(StageId(one) for one in self._order if one in wanted)


__all__ = ["RoleId", "RoleRecord", "RoleSet", "RoleTable", "UNDECLARED"]
