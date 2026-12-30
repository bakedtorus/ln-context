"""DefinitionTemplates — 새 저장소가 골라 시작하는 정의.

template 하나는 파일 하나다(``lncontext/definition_templates/<이름>.json``): 이름, 한 줄 설명, 정의, 그리고 그 정의의 stage 가
따르는 안내 글. 파일의 stage 식별자는 제품이 정한 값이라, 같은 template 로 시작한 저장소들의 stage 는 같은 stage 다.

기본은 소프트웨어 설계이고 그 정의는 제품의 정의(:data:`~lncontext.body.product_stages.PRODUCT_DEFINITION`)와 같은 글이다 —
시험이 지킨다. 깨진 파일은 조용히 빠지지 않고 크게 실패한다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from typing import Any, Dict, Mapping, Tuple

from lncontext.body.stage_definition import StageDefinition, StageDefinitionError, definition_from_document
from lnportableio.text_file import decode_text

PACKAGE, DIRECTORY = "lncontext", "definition_templates"
SUFFIX = ".json"
DEFAULT_TEMPLATE = "software_design"
_KEYS = {"name", "title", "definition", "guides"}


@dataclass(frozen=True)
class DefinitionTemplate:
    """template 하나 — *guides* 는 그 정의의 stage 가 따르는 글이다(식별자 자리표시자로 적힌다)."""

    name: str
    title: str
    definition: StageDefinition
    guides: Mapping[str, str]


@lru_cache(maxsize=1)
def templates() -> Tuple[DefinitionTemplate, ...]:
    """고를 수 있는 template 전부 — 기본이 앞이고 나머지는 이름의 차례다."""
    found = [
        _read(one.name[: -len(SUFFIX)], decode_text(one.read_bytes()))
        for one in files(PACKAGE).joinpath(DIRECTORY).iterdir() if one.name.endswith(SUFFIX)
    ]
    return tuple(sorted(found, key=lambda one: (one.name != DEFAULT_TEMPLATE, one.name)))


def template_names() -> Tuple[str, ...]:
    return tuple(one.name for one in templates())


def template_of(name: str) -> DefinitionTemplate:
    """이름의 template — 없으면 고를 수 있는 이름을 싣고 :class:`KeyError` 다."""
    for one in templates():
        if one.name == name:
            return one
    raise KeyError(f"no stage definition template named {name!r}; templates are {', '.join(template_names())}")


@lru_cache(maxsize=1)
def template_guides() -> Mapping[str, str]:
    """template 의 stage 가 따르는 글 — stage 식별자마다."""
    return {stage_id: text for one in templates() for stage_id, text in one.guides.items()}


def _read(name: str, text: str) -> DefinitionTemplate:
    raw: Dict[str, Any] = json.loads(text)
    if set(raw) != _KEYS or raw["name"] != name:
        raise StageDefinitionError(f"the template file {name}{SUFFIX} has to hold {sorted(_KEYS)} and its own name")
    definition = definition_from_document(raw["definition"])
    faults = definition.chain_faults()
    strangers = sorted(set(raw["guides"]) - set(definition.stage_ids()))
    if faults or strangers:
        raise StageDefinitionError(f"the template {name} is out of place: {list(faults)} {strangers}")
    return DefinitionTemplate(name, str(raw["title"]), definition, {str(k): str(v) for k, v in raw["guides"].items()})


__all__ = [
    "DEFAULT_TEMPLATE",
    "DefinitionTemplate",
    "template_guides",
    "template_names",
    "template_of",
    "templates",
]
