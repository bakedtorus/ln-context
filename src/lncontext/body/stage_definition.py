"""StageDefinition — 저장소가 판으로 쌓는 정의 하나의 값객체와 정규 JSON.

정의 하나는 stage 들(차례가 뜻을 갖는다 — 첫째가 뿌리다), 전이, 역할, 안내 문구의 지정, 상담 칸이다. 안쪽이 가리키는
것은 모두 식별자이고 이름은 stage·역할의 칸에만 있다. 정규 JSON 은 바이트로 정해진 꼴이라 같은 정의는 언제나 같은
글이고, 그 글이 판의 줄과 적용의 확인값이 된다.

판정하는 정의표(:class:`~lncontext.body.process_definition.ProcessDefinition`)는 여기서 한 방향으로 지어진다
(:meth:`StageDefinition.process_definition`). 이 모듈이 거절하는 것은 **형태**(칸·타입·식별자 꼴·가리키는 것의 부재·
이름의 겹침)이고, chain 의 자리는 :mod:`~lncontext.body.stage_chains` 가 본다.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from dataclasses import dataclass, field, replace
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.retirement import Retirement
from lncontext.body.role_table import RoleRecord
from lncontext.body.stage_chains import ChainFault, chain_faults
from lncontext.body.stage_kinds import STAGE_KIND_TOKENS, declared_kinds
from lncontext.interface_text import RELIABILITY_OBSERVED, RELIABILITY_UNCONFIRMED

FORMAT_VERSION = 1

STAGE_ID_PREFIX = "stg_"
ROLE_ID_PREFIX = "role_"
_STAGE_ID = re.compile(r"stg_[0-9a-z]{10}\Z")
_ROLE_ID = re.compile(r"role_[0-9a-z]{10}\Z")
_ID_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"
_ID_LENGTH = 10
NAME_CHARS_MAX = 64

RELIABILITY_TOKENS: Tuple[str, ...] = (RELIABILITY_UNCONFIRMED, RELIABILITY_OBSERVED)

CONSULTATION_NONE = "none"
CONSULTATION_KEPT = "kept"
CONSULTATION_EDITED = "edited"
CONSULTATION_TOKENS: Tuple[str, ...] = (CONSULTATION_NONE, CONSULTATION_KEPT, CONSULTATION_EDITED)


class StageDefinitionError(ValueError):
    """정의의 형태가 틀렸다 — 무엇이 어디서 틀렸는지를 문장이 싣는다."""


@dataclass(frozen=True)
class StageRecord:
    """stage 하나 — 식별자, 이름, 성격, 재귀, 신뢰 수준, 물러남, 대면 여부."""

    stage_id: str
    name: str
    kind: Optional[str] = None
    recursive: bool = False
    reliability: Optional[str] = None
    retirement: Optional[Retirement] = None
    confront: bool = True


@dataclass(frozen=True)
class CustomText:
    """사용자 지정 안내 문구 — 글과, 그 글이 바탕으로 삼은 기본 문구의 판(digest)."""

    text: str
    base_digest: str


@dataclass(frozen=True)
class StageDefinition:
    """정의 하나 — 만들어진 뒤 바뀌지 않는다."""

    stages: Tuple[StageRecord, ...]
    transitions: Mapping[str, Tuple[str, ...]]
    roles: Tuple[RoleRecord, ...] = ()
    custom_texts: Mapping[str, CustomText] = field(default_factory=dict)
    consultation: str = CONSULTATION_NONE

    def __post_init__(self) -> None:
        _check_shape(self)

    # ------------------------------------------------------------ 조회

    def root_id(self) -> str:
        return self.stages[0].stage_id

    def stage_ids(self) -> Tuple[str, ...]:
        return tuple(one.stage_id for one in self.stages)

    def stage(self, stage_id: str) -> Optional[StageRecord]:
        return next((one for one in self.stages if one.stage_id == stage_id), None)

    def role(self, role_id: str) -> Optional[RoleRecord]:
        return next((one for one in self.roles if one.role_id == role_id), None)

    def names_by_stage_id(self) -> Dict[str, str]:
        return {one.stage_id: one.name for one in self.stages}

    def names_by_role_id(self) -> Dict[str, str]:
        return {one.role_id: one.name for one in self.roles}

    def closing_ids(self) -> Tuple[str, ...]:
        """chain 마다 끝 stage — 뿌리와, 자기 말고 자식이 있는 stage 는 아니다."""
        return tuple(one for one in self.stage_ids() if one != self.root_id() and not self.transitions[one])

    def chain_faults(self) -> Tuple[ChainFault, ...]:
        """chain 의 자리 어긋남 전부 — 빈 묶음이면 적용할 수 있는 정의다."""
        kinds = declared_kinds(self._declared_kinds(), self.stage_ids())
        recursive = [one.stage_id for one in self.stages if one.recursive]
        return chain_faults(self.stage_ids(), self.transitions, kinds, recursive)

    def process_definition(self) -> ProcessDefinition:
        """이 정의가 판정에 쓰는 표 — 값은 모두 식별자다."""
        return ProcessDefinition(
            self.stage_ids(),
            self.transitions,
            disposition_tags=self.closing_ids(),
            unconfirmed_tags=self._of_level(RELIABILITY_UNCONFIRMED),
            observed_tags=self._of_level(RELIABILITY_OBSERVED),
            stage_kinds=self._declared_kinds(),
            stage_names=self.names_by_stage_id(),
            roles=self.roles,
            retirements={one.stage_id: one.retirement for one in self.stages if one.retirement is not None},
            non_confronting_tags=tuple(one.stage_id for one in self.stages if not one.confront),
        )

    def with_consultation(self, value: str) -> "StageDefinition":
        return replace(self, consultation=value)

    def _declared_kinds(self) -> Dict[str, str]:
        return {one.stage_id: one.kind for one in self.stages if one.kind is not None}

    def _of_level(self, level: str) -> Tuple[str, ...]:
        return tuple(one.stage_id for one in self.stages if one.reliability == level)

    # ------------------------------------------------------------ 정규 JSON

    def document(self) -> Dict[str, Any]:
        """정규 JSON 의 문서 — 판의 줄과 내보낸 파일이 같은 꼴을 쓴다."""
        return {
            "format": FORMAT_VERSION,
            "consultation": self.consultation,
            "stages": [_stage_document(one) for one in self.stages],
            "transitions": {one: list(self.transitions[one]) for one in self.stage_ids()},
            "roles": [
                {
                    "id": one.role_id, "name": one.name, "writes": list(one.writes),
                    "confronts": list(one.confronts), "todo": list(one.todo), "orders_work": one.orders_work,
                }
                for one in self.roles
            ],
            "custom_texts": {
                one: {"text": self.custom_texts[one].text, "base_digest": self.custom_texts[one].base_digest}
                for one in self.stage_ids() if one in self.custom_texts
            },
        }

    def canonical_text(self) -> str:
        """정규 JSON 한 줄 — 같은 정의면 같은 바이트다."""
        return json.dumps(self.document(), ensure_ascii=False, separators=(",", ":"))


def _stage_document(one: StageRecord) -> Dict[str, Any]:
    document: Dict[str, Any] = {
        "id": one.stage_id,
        "name": one.name,
        "kind": one.kind,
        "recursive": one.recursive,
        "reliability": one.reliability,
        "retired": None if one.retirement is None
        else {"decision_no": one.retirement.decision_no, "goes_to": one.retirement.goes_to},
    }
    if not one.confront:
        document["confront"] = False
    return document


# ---------------------------------------------------------------- 식별자


def is_stage_id(value: str) -> bool:
    return _STAGE_ID.match(value) is not None


def is_role_id(value: str) -> bool:
    return _ROLE_ID.match(value) is not None


def looks_like_an_id(value: str) -> bool:
    """이름이 가질 수 없는 꼴인가 — 식별자의 접두를 가졌다."""
    return value.startswith((STAGE_ID_PREFIX, ROLE_ID_PREFIX))


def new_stage_id() -> str:
    return STAGE_ID_PREFIX + _random_tail()


def own_stage_id(store_id: str, word: str) -> str:
    """한 저장소의 글자 하나가 받는 식별자 — 같은 저장소의 같은 글자면 언제 어디서 옮겨도 같다."""
    digest = int.from_bytes(hashlib.sha256(f"{store_id}\n{word}".encode("utf-8")).digest(), "big")
    tail = ""
    for _ in range(_ID_LENGTH):
        digest, at = divmod(digest, len(_ID_ALPHABET))
        tail += _ID_ALPHABET[at]
    return STAGE_ID_PREFIX + tail


def new_role_id() -> str:
    return ROLE_ID_PREFIX + _random_tail()


def _random_tail() -> str:
    return "".join(secrets.choice(_ID_ALPHABET) for _ in range(_ID_LENGTH))


# ---------------------------------------------------------------- 형태


def definition_from_text(text: str) -> StageDefinition:
    """정규 JSON 한 글을 정의로 — 깨진 JSON 과 틀린 형태는 :class:`StageDefinitionError` 다."""
    try:
        parsed = json.loads(text)
    except ValueError as broken:
        raise StageDefinitionError(f"the stage definition is not JSON — {broken}") from broken
    return definition_from_document(parsed)


def definition_from_document(document: Any) -> StageDefinition:
    """문서를 정의로 — 모르는 칸·빠진 칸·타입 어긋남은 그 자리를 실어 거절한다."""
    top = _object(document, "the definition", (
        "format", "consultation", "stages", "transitions", "roles", "custom_texts",
    ))
    if top["format"] != FORMAT_VERSION:
        raise StageDefinitionError(f"the definition has format {top['format']!r}; this version reads {FORMAT_VERSION}")
    transitions = _mapping(top["transitions"], "transitions")
    return StageDefinition(
        stages=tuple(_stage(one, index) for index, one in enumerate(_list(top["stages"], "stages"))),
        transitions={parent: _strings(children, f"transitions[{parent!r}]") for parent, children in transitions.items()},
        roles=tuple(_role(one, index) for index, one in enumerate(_list(top["roles"], "roles"))),
        custom_texts={
            stage_id: _custom_text(one, stage_id)
            for stage_id, one in _mapping(top["custom_texts"], "custom_texts").items()
        },
        consultation=_text(top["consultation"], "consultation"),
    )


def _stage(value: Any, index: int) -> StageRecord:
    where = f"stages[{index}]"
    row = _object(value, where, ("id", "name", "kind", "recursive", "reliability", "retired"), optional=("confront",))
    retired = row["retired"]
    retirement: Optional[Retirement] = None
    if retired is not None:
        fields = _object(retired, f"{where}.retired", ("decision_no", "goes_to"))
        named = fields["decision_no"]
        if named is not None and (isinstance(named, bool) or not isinstance(named, int)):
            raise StageDefinitionError(f"{where}.retired.decision_no has to be an integer or null")
        retirement = Retirement(named, _optional_text(fields["goes_to"], f"{where}.retired.goes_to"))
    return StageRecord(
        stage_id=_text(row["id"], f"{where}.id"),
        name=_text(row["name"], f"{where}.name"),
        kind=_optional_text(row["kind"], f"{where}.kind"),
        recursive=_flag(row["recursive"], f"{where}.recursive"),
        reliability=_optional_text(row["reliability"], f"{where}.reliability"),
        retirement=retirement,
        confront=_flag(row["confront"], f"{where}.confront") if "confront" in row else True,
    )


def _role(value: Any, index: int) -> RoleRecord:
    where = f"roles[{index}]"
    row = _object(value, where, ("id", "name", "writes", "confronts", "todo", "orders_work"))
    return RoleRecord(
        role_id=_text(row["id"], f"{where}.id"),
        name=_text(row["name"], f"{where}.name"),
        writes=_strings(row["writes"], f"{where}.writes"),
        confronts=_strings(row["confronts"], f"{where}.confronts"),
        todo=_strings(row["todo"], f"{where}.todo"),
        orders_work=_flag(row["orders_work"], f"{where}.orders_work"),
    )


def _custom_text(value: Any, stage_id: str) -> CustomText:
    where = f"custom_texts[{stage_id!r}]"
    row = _object(value, where, ("text", "base_digest"))
    return CustomText(_text(row["text"], f"{where}.text"), _text(row["base_digest"], f"{where}.base_digest"))


def _check_shape(one: StageDefinition) -> None:
    """만들어지는 모든 정의가 지나는 형태 검사 — 파일에서 왔든 코드가 지었든 같다."""
    if not one.stages:
        raise StageDefinitionError("the definition has no stage; the first stage is the root")
    ids = one.stage_ids()
    _unique(ids, "stage ids")
    _unique([stage.name for stage in one.stages], "stage names")
    _unique([role.role_id for role in one.roles], "role ids")
    _unique([role.name for role in one.roles], "role names")
    for stage in one.stages:
        if not is_stage_id(stage.stage_id):
            raise StageDefinitionError(f"{stage.stage_id!r} is not a stage id")
        check_stage_name(stage.name)
        if stage.kind is not None and stage.kind not in STAGE_KIND_TOKENS:
            raise StageDefinitionError(f"stage {stage.name!r} has unknown kind {stage.kind!r}; kinds are {list(STAGE_KIND_TOKENS)}")
        if stage.reliability is not None and stage.reliability not in RELIABILITY_TOKENS:
            raise StageDefinitionError(
                f"stage {stage.name!r} has unknown reliability {stage.reliability!r}; levels are {list(RELIABILITY_TOKENS)}"
            )
        if stage.retirement is not None:
            _check_retirement(one, stage)
    if set(one.transitions) != set(ids):
        raise StageDefinitionError(
            "the transition table and the stages differ: "
            f"missing {sorted(set(ids) - set(one.transitions))}, unknown {sorted(set(one.transitions) - set(ids))}"
        )
    for parent, children in one.transitions.items():
        _check_known(children, ids, f"the transitions of {parent!r}")
        _unique(children, f"the transitions of {parent!r}")
    for role in one.roles:
        if not is_role_id(role.role_id):
            raise StageDefinitionError(f"{role.role_id!r} is not a role id")
        check_stage_name(role.name)
        for part, listed in (("writes", role.writes), ("confronts", role.confronts), ("todo", role.todo)):
            _check_known(listed, ids, f"role {role.name!r} {part}")
            _unique(listed, f"role {role.name!r} {part}")
            if one.root_id() in listed:
                raise StageDefinitionError(f"role {role.name!r} {part} names the root stage")
    _check_known(tuple(one.custom_texts), ids, "custom_texts")
    if one.consultation not in CONSULTATION_TOKENS:
        raise StageDefinitionError(f"unknown consultation {one.consultation!r}; values are {list(CONSULTATION_TOKENS)}")


def _check_retirement(one: StageDefinition, stage: StageRecord) -> None:
    assert stage.retirement is not None
    goes_to = stage.retirement.goes_to
    if stage.stage_id == one.root_id():
        raise StageDefinitionError("the root stage cannot be retired")
    if goes_to is None:
        return
    target = one.stage(goes_to)
    if target is None or target.stage_id == stage.stage_id or target.retirement is not None:
        raise StageDefinitionError(
            f"retired stage {stage.name!r} goes to {goes_to!r}, which is not another stage in use"
        )


def check_stage_name(name: str) -> None:
    """stage·역할의 이름이 지키는 꼴 — 어긋나면 :class:`StageDefinitionError` 다."""
    if not name or name != name.strip() or len(name) > NAME_CHARS_MAX:
        raise StageDefinitionError(f"{name!r} is not a name: 1 to {NAME_CHARS_MAX} characters, no outer spaces")
    if any(not char.isprintable() for char in name):
        raise StageDefinitionError(f"{name!r} is not a name: it holds an unprintable character")
    if looks_like_an_id(name):
        raise StageDefinitionError(f"{name!r} is not a name: it has the form of an id")


def _check_known(listed: Iterable[str], ids: Sequence[str], where: str) -> None:
    unknown = [one for one in listed if one not in ids]
    if unknown:
        raise StageDefinitionError(f"{where}: no stage has the id {unknown}")


def _unique(listed: Sequence[str], where: str) -> None:
    repeated = sorted({one for one in listed if list(listed).count(one) > 1})
    if repeated:
        raise StageDefinitionError(f"{where} repeat {repeated}")


def _object(value: Any, where: str, keys: Tuple[str, ...], optional: Tuple[str, ...] = ()) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise StageDefinitionError(f"{where} has to be an object")
    allowed = set(keys) | set(optional)
    missing = [key for key in keys if key not in value]
    unknown = sorted(str(key) for key in value if key not in allowed)
    if missing or unknown:
        raise StageDefinitionError(f"{where} has missing keys {missing} and unknown keys {unknown}; keys are {list(keys)}")
    return value


def _mapping(value: Any, where: str) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise StageDefinitionError(f"{where} has to be an object")
    return value


def _list(value: Any, where: str) -> List[Any]:
    if not isinstance(value, list):
        raise StageDefinitionError(f"{where} has to be an array")
    return value


def _strings(value: Any, where: str) -> Tuple[str, ...]:
    return tuple(_text(one, where) for one in _list(value, where))


def _text(value: Any, where: str) -> str:
    if not isinstance(value, str):
        raise StageDefinitionError(f"{where} has to be a string")
    return value


def _optional_text(value: Any, where: str) -> Optional[str]:
    return None if value is None else _text(value, where)


def _flag(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise StageDefinitionError(f"{where} has to be true or false")
    return value


__all__ = [
    "CONSULTATION_EDITED",
    "CONSULTATION_KEPT",
    "CONSULTATION_NONE",
    "CONSULTATION_TOKENS",
    "CustomText",
    "FORMAT_VERSION",
    "Retirement",
    "RoleRecord",
    "StageDefinition",
    "StageDefinitionError",
    "StageRecord",
    "check_stage_name",
    "definition_from_document",
    "definition_from_text",
    "is_role_id",
    "is_stage_id",
    "looks_like_an_id",
    "new_role_id",
    "new_stage_id",
    "own_stage_id",
]
