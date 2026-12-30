"""정의의 변경 — 두 정의의 차이와, 새 정의를 세울 수 없게 하는 까닭.

미리 보기와 적용이 같은 계산을 부른다: 형태는 값객체가 이미 보았고, 여기서는 chain 의 자리, 이름의 규칙(한 번 쓰인 이름을
다른 stage·역할이 다시 쓰지 않는다), 말없이 빠진 stage, 이 저장소의 것이 아닌 식별자를 본다. 차이는 모두
이름으로 적힌다 — 식별자는 새로 만들어진 것과 이름이 바뀐 것에만 곁에 선다.

순수 모듈이다: 저장소도 파일도 모른다.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, FrozenSet, List, Mapping, Tuple

from lncontext.body.retirement import Retirement
from lncontext.body.role_table import RoleRecord, RoleTable
from lncontext.body.stage_definition import StageDefinition

FAULT_STAGE_LEFT_OUT = "stage_left_out"
FAULT_NAME_USED_BEFORE = "name_used_before"
FAULT_UNKNOWN_ID = "unknown_id"


@dataclass(frozen=True)
class ChangeFault:
    """새 정의를 세울 수 없는 까닭 하나 — 어느 종류이고 어느 이름의 것인가."""

    kind: str
    names: Tuple[str, ...]
    detail: str

    def as_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "names": list(self.names), "detail": self.detail}


@dataclass(frozen=True)
class FormerNames:
    """지금까지 쓰인 이름 — 이름마다 그것을 가졌던 식별자(지금 이름 포함)."""

    stages: Mapping[str, str] = field(default_factory=dict)
    roles: Mapping[str, str] = field(default_factory=dict)


def change_faults(
    before: StageDefinition, after: StageDefinition, former: FormerNames, created: FrozenSet[str] = frozenset(),
) -> Tuple[ChangeFault, ...]:
    """새 정의를 세울 수 없는 까닭 전부 — 빈 묶음이면 세울 수 있다. *created* 는 이 변경이 만든 식별자다."""
    faults: List[ChangeFault] = [
        ChangeFault(
            one.fault_tag, tuple(after_name(after, stage) for stage in one.stage_tags),
            f"in the chain {', '.join(after_name(after, stage) for stage in one.chain_tags) or '(none)'}",
        )
        for one in after.chain_faults()
    ]
    standing, kept = set(before.stage_ids()), set(after.stage_ids())
    left_out = [name for one, name in before.names_by_stage_id().items() if one not in kept]
    if left_out:
        faults.append(ChangeFault(
            FAULT_STAGE_LEFT_OUT, tuple(left_out),
            "a stage is never taken out of the definition; retire it, so its nodes keep their stage",
        ))
    strangers = [
        stage.name for stage in after.stages if stage.stage_id not in standing and stage.stage_id not in created
    ]
    known_roles = {one.role_id for one in before.roles} | set(former.roles.values())
    strangers += [role.name for role in after.roles if role.role_id not in known_roles and role.role_id not in created]
    if strangers:
        faults.append(ChangeFault(
            FAULT_UNKNOWN_ID, tuple(strangers),
            "these carry an id this store never gave; write a new one as id \"new:<any word>\" and preview fills it",
        ))
    for kind, names, used in (
        ("stage", after.names_by_stage_id(), former.stages), ("role", after.names_by_role_id(), former.roles),
    ):
        taken = [name for one, name in names.items() if used.get(name, one) != one]
        if taken:
            faults.append(ChangeFault(
                FAULT_NAME_USED_BEFORE, tuple(taken),
                f"another {kind} had this name; a name is not used again for another {kind}",
            ))
    return tuple(faults)


def after_name(definition: StageDefinition, stage_id: str) -> str:
    return definition.names_by_stage_id().get(stage_id, stage_id)


def confirmation_of(definition: StageDefinition, revision_no: int, affected: Mapping[str, Any]) -> str:
    """확인값 — 정규 정의, 바탕 판의 번호, 닿는 열린 node 의 수에서 계산한다. 하나라도 바뀌면 다르다.

    사람이 동의한 것은 그 수를 본 변경이다 — 닿지 않는 node 의 쓰기는 값을 바꾸지 않는다.
    """
    touched = json.dumps(affected, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    text = f"{revision_no}\n{touched}\n{definition.canonical_text()}"
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def difference(before: StageDefinition, after: StageDefinition) -> Dict[str, Any]:
    """두 정의의 차이 — 바뀐 갈래만 칸이 서고, 값은 이름이다. 빈 사전이면 바뀔 것이 없다."""
    earlier, names = before.names_by_stage_id(), after.names_by_stage_id()
    old_stages = {one.stage_id: one for one in before.stages}
    new_stages = {one.stage_id: one for one in after.stages}
    both = [one for one in names if one in earlier]
    found: Dict[str, Any] = {
        "added_stages": [names[one] for one in names if one not in earlier],
        "renamed_stages": [[earlier[one], names[one]] for one in both if earlier[one] != names[one]],
        "retired_stages": [
            {"stage": names[one], **_retirement(after, new_stages[one].retirement)} for one in names
            if new_stages[one].retirement is not None
            and (one not in old_stages or old_stages[one].retirement != new_stages[one].retirement)
        ],
        "returned_stages": [
            names[one] for one in both
            if old_stages[one].retirement is not None and new_stages[one].retirement is None
        ],
        "kinds": _changes(both, names, lambda one: (old_stages[one].kind, new_stages[one].kind)),
        "recursion": _changes(both, names, lambda one: (old_stages[one].recursive, new_stages[one].recursive)),
        "reliability": _changes(both, names, lambda one: (old_stages[one].reliability, new_stages[one].reliability)),
        "confront": _changes(both, names, lambda one: (old_stages[one].confront, new_stages[one].confront)),
        "transitions": [
            {"stage": names[one], "before": _named(before, before.transitions.get(one, ())),
             "after": _named(after, after.transitions[one])}
            for one in names
            if one not in before.transitions or tuple(before.transitions[one]) != tuple(after.transitions[one])
        ],
        "order": [] if [one for one in before.stage_ids() if one in new_stages] == [
            one for one in after.stage_ids() if one in old_stages
        ] else list(names.values()),
        "roles": _role_changes(before, after),
        "texts": _text_changes(before, after),
        "consultation": [] if before.consultation == after.consultation else [before.consultation, after.consultation],
    }
    return {key: value for key, value in found.items() if value}


def unwritten_stages(definition: StageDefinition) -> Tuple[str, ...]:
    """어느 역할도 쓰지 않는, 쓰는 중인 stage 의 이름 — 적용이 알린다."""
    in_use = [one.stage_id for one in definition.stages[1:] if one.retirement is None]
    return tuple(
        after_name(definition, one)
        for one in RoleTable(definition.roles, definition.stage_ids()).unwritten(in_use)
    )


def _retirement(definition: StageDefinition, one: Retirement | None) -> Dict[str, Any]:
    assert one is not None
    return {
        "decision_no": one.decision_no,
        "goes_to": None if one.goes_to is None else after_name(definition, one.goes_to),
    }


def _changes(ids: List[str], names: Mapping[str, str], values: Any) -> List[Dict[str, Any]]:
    changed = []
    for one in ids:
        old, new = values(one)
        if old != new:
            changed.append({"stage": names[one], "before": old, "after": new})
    return changed


def _named(definition: StageDefinition, ids: Tuple[str, ...]) -> List[str]:
    return [after_name(definition, one) for one in ids]


def _role_changes(before: StageDefinition, after: StageDefinition) -> List[Dict[str, Any]]:
    old = {one.role_id: one for one in before.roles}
    new = {one.role_id: one for one in after.roles}
    changed: List[Dict[str, Any]] = []
    for role_id, role in new.items():
        if role_id not in old:
            changed.append({"role": role.name, "change": "added", **_role_lists(after, role)})
        elif _role_row(before, old[role_id]) != _role_row(after, role) or old[role_id] != role:
            row: Dict[str, Any] = {"role": role.name, "change": "changed"}
            if old[role_id].name != role.name:
                row["renamed_from"] = old[role_id].name
            row["before"] = _role_lists(before, old[role_id])
            row["after"] = _role_lists(after, role)
            changed.append(row)
    changed += [{"role": role.name, "change": "removed"} for role_id, role in old.items() if role_id not in new]
    return changed


def _role_row(definition: StageDefinition, role: RoleRecord) -> Tuple[Any, ...]:
    return (role.name, role.writes, role.confronts, role.todo, role.orders_work)


def _role_lists(definition: StageDefinition, role: RoleRecord) -> Dict[str, Any]:
    return {
        "writes": _named(definition, role.writes), "confronts": _named(definition, role.confronts),
        "todo": _named(definition, role.todo), "orders_work": role.orders_work,
    }


def _text_changes(before: StageDefinition, after: StageDefinition) -> List[Dict[str, Any]]:
    changed: List[Dict[str, Any]] = []
    for one, name in after.names_by_stage_id().items():
        old, new = before.custom_texts.get(one), after.custom_texts.get(one)
        if old == new:
            continue
        if new is None:
            changed.append({"stage": name, "change": "follows the product again"})
        else:
            changed.append({"stage": name, "change": "custom" if old is None else "custom text changed",
                            "text": new.text})
    return changed


__all__ = [
    "ChangeFault",
    "FAULT_NAME_USED_BEFORE",
    "FAULT_STAGE_LEFT_OUT",
    "FAULT_UNKNOWN_ID",
    "FormerNames",
    "change_faults",
    "confirmation_of",
    "difference",
    "unwritten_stages",
]
