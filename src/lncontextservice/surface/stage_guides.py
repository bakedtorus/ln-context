"""StageGuides — stage 마다의 안내 문구: 제품을 따르는 글과 저장소가 지정한 글.

저장소가 지정하지 않은 stage 는 제품의 글을 **따른다** — 글을 저장하지 않고 선언할 때마다 고르므로, 제품이 바뀌면 정의의 판을
올리지 않고 다음 선언부터 새 글이 나간다. 고르는 규칙은 하나다: 제품의 식별자를 가진 stage 면 그 stage 의 글이고(작업의
stage 들은 역할 지침 ``references/roles.md`` 의 항목을 함께 쓴다), template 의 stage 면 그 template 의 글이며, 다른 식별자의 stage 면 그 성격과 chain 안의 자리(구분, 결정,
증명, 닫음, 설계자의 stage, 그 밖)의 일반 글이다. 설계의 밀도는 설계자의 stage 의 글만 말한다. 그래서 제 이름을 쓰는 저장소에 소프트웨어용 글이 가지 않는다.

지정한 글은 바탕으로 삼은 제품 글의 digest 를 함께 쥔다 — 제품의 글이 그 뒤 바뀌었으면 그 사실을 알린다.

글 속의 다른 stage 는 식별자 자리표시자(``{stg_…}``)로 적히고 출구에서 지금 이름이 된다.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from lncontext.body import product_stage_ids as ids
from lncontext.body.definition_templates import template_guides
from lncontext.body.designer_stages import designer_stages
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.product_stages import PROSE_STAGES
from lncontext.body.stage_definition import CustomText, StageDefinition
from lncontext.interface_text import ENGLISH, TEMPLATE_TABLES, placeholders, text
from lncontextservice.plugin_skill import role_guidance
from lncontextservice.surface.role_manual import ROLE_HEADINGS, role_items

# 선언의 답이 안내를 싣는 칸.
STAGE_GUIDES = "stage_guides"
SOURCE_FOLLOWS = "follows"
SOURCE_CUSTOM = "custom"
SOURCE_TOKENS: Tuple[str, ...] = (SOURCE_FOLLOWS, SOURCE_CUSTOM)

# 역할 지침의 항목이 말하는 제품의 stage — 항목의 차례(리뷰어, 설계자, 구현자)다.
_ITEM_STAGES: Tuple[Tuple[str, ...], ...] = (
    (ids.REFLECTION_ID,),
    (ids.CONCEPT_ID, ids.STRUCTURE_ID, ids.BEHAVIOUR_ID),
    (ids.IMPLEMENTATION_ID, ids.INTEGRATION_ID),
)
# 그 밖의 제품 stage 의 글.
_PRODUCT_KEYS: Mapping[str, str] = {
    ids.GENERATION_ID: "tool.stage_guide.product.generation",
    ids.IDEA_ID: "tool.stage_guide.product.idea",
    ids.PROBE_ID: "tool.stage_guide.product.probe",
    ids.IDEA_REFLECTION_ID: "tool.stage_guide.product.own_chain_closing",
    ids.PROBE_REFLECTION_ID: "tool.stage_guide.product.own_chain_closing",
    ids.POTENTIAL_PROBLEM_ID: "tool.stage_guide.product.retired_risk",
    ids.POTENTIAL_PROBLEM_REFLECTION_ID: "tool.stage_guide.product.own_chain_closing",
    # the noun vocabulary and its closing.
    ids.NOUN_ID: "tool.stage_guide.product.noun",
    ids.NOUN_REFLECTION_ID: "tool.stage_guide.product.own_chain_closing",
}
_PLACEHOLDER = re.compile(r"\{(stg_[0-9a-z]{10})\}")
# 문장의 끝 — 안내 글의 한 조항은 한 문장이다.
_SENTENCE = re.compile(r"(?<=[.!?]) (?=[A-Z`(])")
_PROSE_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


@dataclass(frozen=True)
class StageGuide:
    """stage 하나의 안내 — *template* 은 식별자 자리표시자가 든 글이다."""

    stage_id: str
    source: str
    template: str
    # 지정한 글의 바탕이 된 제품 글이 그 뒤 바뀌었는가.
    base_changed: bool = False


def digest_of(template: str) -> str:
    """글 하나의 판 — 지정한 글이 바탕으로 쥐는 값."""
    return hashlib.sha256(template.encode("utf-8")).hexdigest()[:16]


def followed_template(process: ProcessDefinition, stage_id: str) -> str:
    """제품을 따르는 글 — 식별자가 제품의 것이면 그 stage 의 글, 아니면 성격과 자리의 일반 글이다.

    그 글이 이 정의에 없는 stage 를 부르는 문장은 뺀다(일부만 제품의 stage 를 쓰는 정의). 머리 줄이 부르면 일반 글이다.
    """
    own = _own_template(stage_id)
    cut = None if own is None else _without_absent(own, process)
    if cut is not None:
        return cut
    return text(f"tool.stage_guide.general.{stage_place(process, stage_id)}")


def _without_absent(template: str, process: ProcessDefinition) -> Optional[str]:
    """이 정의에 없는 stage 를 부르는 문장을 뺀 글 — 머리 줄이 부르면 ``None``(뺄 수 없다)."""
    absent = {one for one in named_stages(template) if not process.is_known(one)}
    if not absent:
        return template
    head, *rest = template.split("\n")
    if absent & set(named_stages(head)):
        return None
    kept: List[str] = [head]
    for line in rest:
        sentences = [one for one in _SENTENCE.split(line) if not absent & set(named_stages(one))]
        if any(one.strip(" -") for one in sentences):
            left = " ".join(sentences)
            kept.append(left if left.startswith("-") or not line.startswith("-") else f"- {left}")
    return "\n".join(kept)


def _own_template(stage_id: str) -> Optional[str]:
    """제품이 그 식별자에 둔 글 — 제품의 식별자가 아니면 ``None``."""
    for stages, item in zip(_ITEM_STAGES, role_items(role_guidance())):
        if stage_id in stages:
            return _with_ids(item)
    of_template = template_guides().get(stage_id)
    if of_template is not None:
        return of_template
    if stage_id in _PRODUCT_KEYS:
        key = _PRODUCT_KEYS[stage_id]
        named = {name: "{" + PROSE_STAGES[name] + "}" for name in placeholders(TEMPLATE_TABLES[ENGLISH][key])}
        return text(key, **named)
    return None


def guide_of(process: ProcessDefinition, custom: Optional[CustomText], stage_id: str) -> StageGuide:
    followed = followed_template(process, stage_id)
    if custom is None:
        return StageGuide(stage_id, SOURCE_FOLLOWS, followed)
    return StageGuide(stage_id, SOURCE_CUSTOM, custom.text, base_changed=custom.base_digest != digest_of(followed))


def guides_of(definition: StageDefinition, process: ProcessDefinition, stage_ids: Iterable[str]) -> Tuple[StageGuide, ...]:
    """stage 들의 안내 — 받은 차례 그대로다."""
    return tuple(guide_of(process, definition.custom_texts.get(one), one) for one in stage_ids)


def grouped(guides: Iterable[StageGuide]) -> Tuple[Tuple[StageGuide, ...], ...]:
    """글과 출처가 같은 안내끼리 — 한 글을 여러 stage 가 쓰면 한 번만 나간다."""
    groups: Dict[Tuple[str, str, bool], List[StageGuide]] = {}
    for one in guides:
        groups.setdefault((one.source, one.template, one.base_changed), []).append(one)
    return tuple(tuple(group) for group in groups.values())


def named_text(template: str, names: Mapping[str, str]) -> str:
    """식별자 자리표시자를 지금 이름으로 — 모르는 식별자는 그대로 남긴다(적용이 막는다)."""
    return _PLACEHOLDER.sub(lambda found: names.get(found.group(1), found.group(0)), template)


def named_stages(template: str) -> Tuple[str, ...]:
    """글이 자리표시자로 부르는 stage 의 식별자들."""
    return tuple(dict.fromkeys(_PLACEHOLDER.findall(template)))


def guide_rows(groups: Iterable[Tuple[StageGuide, ...]], names: Mapping[str, str]) -> List[Dict[str, Any]]:
    """응답이 싣는 꼴 — stage 의 이름들, 추종인가 지정인가, 글."""
    rows: List[Dict[str, Any]] = []
    for group in groups:
        row: Dict[str, Any] = {
            "stage_names": [names.get(one.stage_id, one.stage_id) for one in group],
            "source_tag": group[0].source,
            "text": named_text(group[0].template, names),
        }
        if group[0].base_changed:
            row["base_changed_flag"] = True
        rows.append(row)
    return rows


def guide_address(row: Mapping[str, Any]) -> str:
    """문맥의 장부가 이 안내를 기억하는 자리 — 글과 출처의 값이다(이름이 바뀌면 다시 나간다)."""
    content = f"{row['source_tag']}\n{row.get('base_changed_flag', False)}\n{row['text']}"
    return "stage_guide:" + hashlib.sha256(content.encode("utf-8")).hexdigest()


def _with_ids(item: str) -> str:
    """제품 글의 자리표시자(``{concept}``)를 식별자 자리표시자로."""
    def placed(found: "re.Match[str]") -> str:
        stage_id = PROSE_STAGES.get(found.group(1))
        return found.group(0) if stage_id is None else "{" + stage_id + "}"

    return _PROSE_PLACEHOLDER.sub(placed, item)


def stage_place(process: ProcessDefinition, stage_id: str) -> str:
    """성격과 chain 안의 자리 — 해당하는 글이 없는 stage 는 생기지 않는다."""
    if stage_id in process.generation_tags():
        return "division"
    if stage_id in process.concept_tags():
        return "decision"
    if stage_id in process.proof_tags():
        return "proof"
    if process.allows_disposition(stage_id):
        return "closing"
    design = _design_stages(process)
    if stage_id not in design:
        return "other"
    return _design_place(process, design, stage_id)


def _design_stages(process: ProcessDefinition) -> Tuple[str, ...]:
    """설계의 글을 받는 stage — 설계자의 stage 가운데 앞의 자리(구분·결정·증명·닫음)에 먼저 걸리지 않는 것.

    :func:`designer_stages` 는 결정의 stage(컨셉)도 싣는다. 설계 stage 의 수는 실제로 설계의 글에 닿는 stage 로 센다 —
    그래야 «컨셉 → 설계» 한 단의 정의가 단일 설계 stage 로 남는다.
    """
    earlier = {*process.generation_tags(), *process.concept_tags(), *process.proof_tags()}
    return tuple(one for one in designer_stages(process) if one not in earlier and not process.allows_disposition(one))


def _design_place(process: ProcessDefinition, design: Tuple[str, ...], stage_id: str) -> str:
    """설계자의 stage 의 자리 — 설계 stage 가 둘 이상이면 구조와 동작으로 가른다.

    직접 부모(그 stage 를 자식으로 허용하는 stage) 가운데 결정의 stage 가 있으면 구조(design_structure)가 먼저이고,
    다른 설계 stage 가 있으면 동작(design_behaviour)이다. 설계 stage 가 하나뿐이거나 둘 다 아니면 design 이다.
    """
    if len(design) <= 1:
        return "design"
    parents = {one for one in process.names() if one != stage_id and process.allows(one, stage_id)}
    if parents & set(process.concept_tags()):
        return "design_structure"
    if parents & set(design):
        return "design_behaviour"
    return "design"


@dataclass(frozen=True)
class StageSummary:
    """사람에게 stage 를 설명하는 한 줄의 재료 — 이름, 성격과 자리, 안내의 첫 문장."""

    name: str
    place: str
    first_sentence: str


def stage_summaries(definition: StageDefinition) -> Tuple[StageSummary, ...]:
    """정의의 stage 마다 그 재료 — 뿌리와 물러난 stage 는 빠지고, 정의의 차례 그대로다.

    글은 선언이 내는 것과 같은 규칙(:func:`guide_of`)으로 고르므로 지정한 글이면 그 글의 첫 문장이다.
    """
    process = definition.process_definition()
    names = process.names()
    summaries: List[StageSummary] = []
    for record in definition.stages:
        if record.stage_id == definition.root_id() or record.retirement is not None:
            continue
        guide = guide_of(process, definition.custom_texts.get(record.stage_id), record.stage_id)
        summaries.append(StageSummary(record.name, stage_place(process, record.stage_id),
                                      first_sentence(named_text(guide.template, names))))
    return tuple(summaries)


def first_sentence(guide: str) -> str:
    """안내 글의 첫 줄의 첫 문장 — 머리의 강조 표시와 줄머리 «- » 는 걷는다."""
    head = guide.strip().split("\n", 1)[0].strip()
    head = head[2:] if head.startswith("- ") else head
    return _SENTENCE.split(head, 1)[0].replace("**", "").strip()


assert len(_ITEM_STAGES) == len(ROLE_HEADINGS)

__all__ = [
    "SOURCE_CUSTOM",
    "SOURCE_FOLLOWS",
    "SOURCE_TOKENS",
    "STAGE_GUIDES",
    "StageGuide",
    "StageSummary",
    "digest_of",
    "first_sentence",
    "followed_template",
    "grouped",
    "guide_address",
    "guide_of",
    "guide_rows",
    "guides_of",
    "named_stages",
    "named_text",
    "stage_place",
    "stage_summaries",
]
