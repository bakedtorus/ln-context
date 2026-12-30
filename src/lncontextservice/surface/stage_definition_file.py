"""정의의 작업 사본 — 내보낸 파일의 꼴과, 파일을 정의로 읽는 일.

정본은 저장소의 정의이고 파일은 작업 사본이다. 파일은 식별자와 이름을 각자의 칸에 싣고, 다른 stage 는 식별자로 가리키며,
바탕이 된 판의 번호와 저장소를 함께 쥔다. 새 stage 와 역할은 식별자 자리에 ``new:`` 뒤에 아무 낱말이나 적는다 — 미리 보기가
식별자를 만들어 파일의 모든 자리에 채우고 ``new_ids`` 에 적어 둔다 — 적용까지 같은 식별자다.

안내 문구는 stage 마다 ``source`` 가 말한다. ``follows`` 면 저장소에 글을 저장하지 않으므로 파일의 글은 지금 제품의 글을
보여 줄 뿐이고, 그 글을 고쳤으면 거절한다(고치려면 ``custom`` 으로 적는다). 글 속의 다른 stage 는 ``{stg_…}`` 자리표시자다.

파일의 꼴이 틀린 자리는 :class:`DefinitionFileError` 하나로 모아 올린다. 저장소를 모르는 순수 모듈이다.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, Callable, Dict, FrozenSet, List, Mapping, Optional, Tuple

from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.retirement import Retirement
from lncontext.body.stage_definition import (
    CustomText,
    StageDefinition,
    StageDefinitionError,
    definition_from_document,
    new_role_id,
    new_stage_id,
)
from lncontextservice.surface.stage_guides import (
    SOURCE_CUSTOM,
    SOURCE_FOLLOWS,
    SOURCE_TOKENS,
    digest_of,
    followed_template,
    guide_of,
    named_stages,
)

FILE_FORMAT = 1
FORMAT_KEY = "ln_context_stage_definition"
NEW_ID_PREFIX = "new:"
FAULT_TEXT_EDITED_WHILE_FOLLOWING = "text_edited_while_following"
FAULT_TEXT_NAMES_UNKNOWN_STAGE = "text_names_unknown_stage"

_TOP_KEYS = (FORMAT_KEY, "store_id", "revision_no", "consultation", "stages", "roles", "new_ids", "exported_digest")
_STAGE_KEYS = ("id", "name", "kind", "recursive", "reliability", "retired", "children", "guide")
_OPTIONAL_STAGE_KEYS = ("confront",)
_GUIDE_KEYS = ("source", "text", "base_digest")


class DefinitionFileError(ValueError):
    """파일을 정의로 읽을 수 없다 — *faults* 는 (종류, 이름들, 설명)의 목록이다."""

    def __init__(self, faults: List[Dict[str, Any]]) -> None:
        super().__init__("; ".join(str(one["detail"]) for one in faults))
        self.faults = faults


@dataclass(frozen=True)
class ReadDefinition:
    """파일 하나에서 읽은 것 — 정의, 바탕 판, 저장소, 이 읽기가 만든 식별자."""

    definition: StageDefinition
    revision_no: int
    store_id: str
    created: FrozenSet[str]


def file_document(definition: StageDefinition, revision_no: int, store_id: str) -> Dict[str, Any]:
    """정의 하나를 파일의 꼴로 — ``exported_digest`` 는 이 내용의 값이라, 사람이 고쳤는지를 나중에 알 수 있다."""
    process = definition.process_definition()
    stages: List[Dict[str, Any]] = []
    for one in definition.stages:
        guide = guide_of(process, definition.custom_texts.get(one.stage_id), one.stage_id)
        row: Dict[str, Any] = {
            "id": one.stage_id,
            "name": one.name,
            "kind": one.kind,
            "recursive": one.recursive,
            "reliability": one.reliability,
            "retired": _retired_document(one.retirement),
            "children": list(definition.transitions[one.stage_id]),
            "guide": None if one.stage_id == definition.root_id() else {
                "source": guide.source, "text": guide.template,
                "base_digest": digest_of(followed_template(process, one.stage_id)) if guide.source == SOURCE_FOLLOWS
                else definition.custom_texts[one.stage_id].base_digest,
            },
        }
        if not one.confront:
            row["confront"] = False
        stages.append(row)
    document: Dict[str, Any] = {
        FORMAT_KEY: FILE_FORMAT,
        "store_id": store_id,
        "revision_no": revision_no,
        "consultation": definition.consultation,
        "stages": stages,
        "roles": definition.document()["roles"],
        "new_ids": [],
    }
    return {**document, "exported_digest": content_digest(document)}


def file_text(document: Mapping[str, Any]) -> str:
    """파일에 적는 글 — 사람이 고치는 것이라 들여 쓴다."""
    return json.dumps(document, ensure_ascii=False, indent=2) + "\n"


def content_digest(document: Mapping[str, Any]) -> str:
    """``exported_digest`` 를 뺀 내용의 값."""
    content = {key: value for key, value in document.items() if key != "exported_digest"}
    return hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()[:32]


def is_edited(document: Mapping[str, Any]) -> bool:
    """내보낸 뒤 사람이 고친 파일인가."""
    return document.get("exported_digest") != content_digest(document)


def document_of_text(text: str) -> Dict[str, Any]:
    """파일의 글을 문서로 — JSON 이 아니거나 최상위 꼴이 다르면 거절한다."""
    try:
        parsed = json.loads(text)
    except ValueError as broken:
        raise DefinitionFileError([_fault("file_not_json", f"the file is not JSON — {broken}")]) from broken
    if not isinstance(parsed, dict) or parsed.get(FORMAT_KEY) != FILE_FORMAT:
        raise DefinitionFileError([_fault(
            "file_not_a_stage_definition",
            f"the file is not a stage definition of format {FILE_FORMAT} ({FORMAT_KEY}); export one first",
        )])
    unknown = sorted(str(key) for key in parsed if key not in _TOP_KEYS)
    missing = [key for key in _TOP_KEYS if key not in parsed and key != "exported_digest"]
    if unknown or missing:
        raise DefinitionFileError([_fault(
            "file_keys", f"the file has missing keys {missing} and unknown keys {unknown}; keys are {list(_TOP_KEYS)}",
        )])
    return parsed


def read_document(document: Mapping[str, Any]) -> Tuple[ReadDefinition, Dict[str, Any]]:
    """문서를 정의로 — (읽은 것, 식별자를 채운 문서). 꼴이 틀리면 :class:`DefinitionFileError` 다."""
    filled, created = _with_new_ids(document)
    definition = _definition(filled)
    faults = [*_text_faults(filled, definition), *_unknown_placeholders(filled, definition)]
    if faults:
        raise DefinitionFileError(faults)
    read = ReadDefinition(definition, _revision_of(filled), str(filled["store_id"]), created)
    return read, filled


def _definition(document: Mapping[str, Any]) -> StageDefinition:
    stages: List[Dict[str, Any]] = []
    transitions: Dict[str, Any] = {}
    custom: Dict[str, Any] = {}
    for index, one in enumerate(_rows(document, "stages")):
        _require_keys(one, _STAGE_KEYS, f"stages[{index}]", optional=_OPTIONAL_STAGE_KEYS)
        stage_row = {key: one[key] for key in ("id", "name", "kind", "recursive", "reliability", "retired")}
        if "confront" in one:
            stage_row["confront"] = one["confront"]
        stages.append(stage_row)
        transitions[str(one["id"])] = one["children"]
        guide = one["guide"]
        if guide is None:
            continue
        _require_keys(guide, _GUIDE_KEYS, f"stages[{index}].guide")
        if guide["source"] not in SOURCE_TOKENS:
            raise DefinitionFileError([_fault(
                "guide_source", f"stage {one['name']!r} has guide source {guide['source']!r}; it is one of {list(SOURCE_TOKENS)}",
                [str(one["name"])],
            )])
        if guide["source"] == SOURCE_CUSTOM:
            custom[str(one["id"])] = {"text": guide["text"], "base_digest": guide["base_digest"]}
    try:
        return definition_from_document({
            "format": 1, "consultation": document["consultation"], "stages": stages, "transitions": transitions,
            "roles": document["roles"], "custom_texts": custom,
        })
    except StageDefinitionError as wrong:
        raise DefinitionFileError([_fault("definition_form", str(wrong))]) from wrong


def _text_faults(document: Mapping[str, Any], definition: StageDefinition) -> List[Dict[str, Any]]:
    """추종인 채 글만 고친 stage — 글이 지금 제품의 글도, 내보낼 때의 글도 아니다."""
    process = definition.process_definition()
    faults: List[Dict[str, Any]] = []
    for one in document["stages"]:
        guide = one["guide"]
        if guide is None or guide["source"] != SOURCE_FOLLOWS:
            continue
        text = guide["text"]
        if text in (None, "") or text == followed_template(process, str(one["id"])):
            continue
        if digest_of(str(text)) != guide["base_digest"]:
            faults.append(_fault(
                FAULT_TEXT_EDITED_WHILE_FOLLOWING,
                f"the text of stage {one['name']!r} was edited while its source still says it follows the product; "
                "write its source as custom, or take the edit back", [str(one["name"])],
            ))
    return faults


def _unknown_placeholders(document: Mapping[str, Any], definition: StageDefinition) -> List[Dict[str, Any]]:
    known = set(definition.stage_ids())
    faults: List[Dict[str, Any]] = []
    for one in document["stages"]:
        custom = definition.custom_texts.get(str(one["id"]))
        unknown = [] if custom is None else [stage for stage in named_stages(custom.text) if stage not in known]
        if unknown:
            faults.append(_fault(
                FAULT_TEXT_NAMES_UNKNOWN_STAGE,
                f"the text of stage {one['name']!r} names ids that are no stage here: {', '.join(unknown)}",
                [str(one["name"])],
            ))
    return faults


# ---------------------------------------------------------------- 새 식별자


def _with_new_ids(document: Mapping[str, Any]) -> Tuple[Dict[str, Any], FrozenSet[str]]:
    """``new:`` 자리마다 식별자를 만들어 파일의 모든 자리에 채운다 — 같은 낱말은 같은 식별자다."""
    earlier = document.get("new_ids", [])
    if not isinstance(earlier, list) or not all(isinstance(one, str) for one in earlier):
        raise DefinitionFileError([_fault("file_form", "new_ids has to be an array of strings")])
    given: Dict[str, str] = {}
    for key, made in (("stages", new_stage_id), ("roles", new_role_id)):
        for one in _rows(document, key):
            _take_new(one, made, given)
    if not given:
        return dict(document), frozenset(earlier)
    filled = json.loads(json.dumps(document))
    for one in [*filled["stages"], *filled["roles"]]:
        _fill(one, given)
    filled["new_ids"] = [*earlier, *given.values()]
    return filled, frozenset(filled["new_ids"])


def _take_new(one: Mapping[str, Any], made: Callable[[], str], given: Dict[str, str]) -> None:
    value = one.get("id") if isinstance(one, Mapping) else None
    if isinstance(value, str) and value.startswith(NEW_ID_PREFIX):
        if value in given:
            raise DefinitionFileError([_fault("new_id_repeats", f"{value!r} names two new entries", [value])])
        given[value] = made()


def _fill(one: Dict[str, Any], given: Mapping[str, str]) -> None:
    for key in ("id", "goes_to"):
        if isinstance(one.get(key), str):
            one[key] = given.get(one[key], one[key])
    for key in ("children", "writes", "confronts", "todo"):
        if isinstance(one.get(key), list):
            one[key] = [given.get(value, value) if isinstance(value, str) else value for value in one[key]]
    if isinstance(one.get("retired"), dict):
        _fill(one["retired"], given)
    guide = one.get("guide")
    if isinstance(guide, dict) and isinstance(guide.get("text"), str):
        for word, made in given.items():
            guide["text"] = guide["text"].replace("{" + word + "}", "{" + made + "}")


# ---------------------------------------------------------------- 형태


def _rows(document: Mapping[str, Any], key: str) -> List[Any]:
    rows = document.get(key)
    if not isinstance(rows, list) or not all(isinstance(one, dict) for one in rows):
        raise DefinitionFileError([_fault("file_form", f"{key} has to be an array of objects")])
    return rows


def _require_keys(one: Any, keys: Tuple[str, ...], where: str, optional: Tuple[str, ...] = ()) -> None:
    found = set(one) if isinstance(one, dict) else set()
    allowed = set(keys) | set(optional)
    missing = [key for key in keys if key not in found]
    unknown = sorted(found - allowed)
    if missing or unknown:
        raise DefinitionFileError([_fault(
            "file_form", f"{where} has missing keys {missing} and unknown keys "
            f"{unknown}; keys are {list(keys)}",
        )])


def _revision_of(document: Mapping[str, Any]) -> int:
    value = document["revision_no"]
    if isinstance(value, bool) or not isinstance(value, int):
        raise DefinitionFileError([_fault("file_form", "revision_no has to be an integer")])
    return value


def _fault(kind: str, detail: str, names: Optional[List[str]] = None) -> Dict[str, Any]:
    return {"kind": kind, "names": names or [], "detail": detail}


def _retired_document(one: Optional[Retirement]) -> Optional[Dict[str, Any]]:
    return None if one is None else {"decision_no": one.decision_no, "goes_to": one.goes_to}


def custom_from(process: ProcessDefinition, stage_id: str, text: str) -> CustomText:
    """지금 제품의 글을 바탕으로 지정하는 글 하나."""
    return CustomText(text, digest_of(followed_template(process, stage_id)))


__all__ = [
    "DefinitionFileError",
    "FAULT_TEXT_EDITED_WHILE_FOLLOWING",
    "FAULT_TEXT_NAMES_UNKNOWN_STAGE",
    "FILE_FORMAT",
    "FORMAT_KEY",
    "NEW_ID_PREFIX",
    "ReadDefinition",
    "content_digest",
    "custom_from",
    "document_of_text",
    "file_document",
    "file_text",
    "is_edited",
    "read_document",
]
