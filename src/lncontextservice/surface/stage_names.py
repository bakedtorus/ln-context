"""StageNames — 한 정의의 이름 표 하나와 두 방향의 변환.

안쪽은 식별자(:class:`~lncontext.body.stage_id.StageId`·:class:`~lncontext.body.role_table.RoleId`)만, 바깥은 이름만
다룬다. 이 값객체가 한 판의 변환을 쥔다: 지금 이름 → 식별자(입구), 식별자 → 지금 이름(출구), 그리고 옛 이름이 지금
무엇인지(입구의 거절이 알려 준다). 저장소도 표면도 모르는 잎이다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import AbstractSet, Any, Callable, Dict, Mapping, Optional, Tuple

from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.role_table import RoleId
from lncontext.body.stage_id import StageId


@dataclass(frozen=True)
class NameTable:
    """한 종류의 이름 — *names* 는 식별자마다 지금 이름, *former* 는 옛 이름마다 그 식별자."""

    names: Mapping[str, str]
    former: Mapping[str, str] = field(default_factory=dict)
    # 설명에서 빠지는 것 — 거절이 목록을 낼 때만 묻는다.
    unspoken: Callable[[], AbstractSet[str]] = frozenset

    def id_of(self, name: str) -> Optional[str]:
        """지금 이름 하나의 식별자 — 지금 이름이 아니면 ``None``(옛 이름도 식별자 꼴도 대신 받지 않는다)."""
        return next((one for one, standing in self.names.items() if standing == name), None)

    def name_of(self, one: str) -> str:
        return self.names.get(one, str(one))

    def current_name_of_former(self, name: str) -> Optional[str]:
        """옛 이름이던 글의 지금 이름 — 옛 이름이 아니거나 그것이 지금 정의에 없으면 ``None``."""
        found = self.former.get(name)
        return None if found is None else self.names.get(found)

    def all_names(self) -> Tuple[str, ...]:
        gone = self.unspoken()
        return tuple(name for one, name in self.names.items() if one not in gone)


@dataclass(frozen=True)
class StageNames:
    """한 판의 stage 와 역할의 이름."""

    stages: NameTable
    roles: NameTable = field(default_factory=lambda: NameTable({}))

    @classmethod
    def of(
        cls, definition: ProcessDefinition, former: Optional[Mapping[str, str]] = None,
        former_roles: Optional[Mapping[str, str]] = None,
        unspoken: Callable[[], AbstractSet[str]] = frozenset,
    ) -> "StageNames":
        return cls(
            NameTable(definition.names(), dict(former or {}), unspoken),
            NameTable(definition.roles().names(), dict(former_roles or {})),
        )

    def named(self, value: Any) -> Any:
        """응답의 값 하나를 바깥 꼴로 — 식별자의 값 객체만 이름으로 바꾸고 나머지 글은 건드리지 않는다."""
        if isinstance(value, StageId):
            return self.stages.name_of(value)
        if isinstance(value, RoleId):
            return self.roles.name_of(value)
        if isinstance(value, dict):
            named: Dict[Any, Any] = {self.named(key): self.named(one) for key, one in value.items()}
            return named
        if isinstance(value, (list, tuple)):
            items = [self.named(one) for one in value]
            return items if isinstance(value, list) else tuple(items)
        return value


__all__ = ["NameTable", "StageNames"]
