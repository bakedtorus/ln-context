"""제품의 정의 — 기본 chain 과 기본 역할, 첫 이름.

다섯 chain 이다: 작업(generation 부터 reflection)과, 제 닫음을 가진 idea·probe·potential_problem·noun. potential_problem
은 물러난 stage 다(근거) — 리뷰가 찾은 문제는 열린 reflection 이다. noun 은 컨셉이 주어·목적어로 부르는
명사의 어휘이고, 열어 두고 쓰다가 고치거나 물릴 때만 noun_reflection 으로 닫는다. 설계자가 쓰고
리뷰어도 닫을 수 있으며 누구의 TODO 도 아니다.

역할은 셋이다. 설계자는 generation·concept·structure·behaviour 와 idea·probe chain 을 쓰고 순서를 정하며, 구현자는
implementation·integration 을, 리뷰어는 reflection 과 idea·probe 의 닫음을 쓴다. 대면 stage 에서 idea 를 참조하는 것은
설계자뿐이다. 설계자의 TODO 는 자식 없는 설계 node 와 열린 reflection 이고 idea 는 TODO 가 아니다.
"""

from __future__ import annotations

from typing import Dict, Tuple

from lncontext.body import product_stage_ids as ids
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.stage_definition import Retirement, RoleRecord, StageDefinition, StageRecord
from lncontext.body.stage_kinds import STAGE_KIND_DECISION, STAGE_KIND_DIVISION, STAGE_KIND_PROOF
from lncontext.interface_text import (
    RELIABILITY_OBSERVED,
    RELIABILITY_UNCONFIRMED,
    STAGE_BEHAVIOUR,
    STAGE_CONCEPT,
    STAGE_GENERATION,
    STAGE_IDEA,
    STAGE_IMPLEMENTATION,
    STAGE_INTEGRATION,
    STAGE_NOUN,
    STAGE_PROBE,
    STAGE_PROJECT,
    STAGE_REFLECTION,
    STAGE_STRUCTURE,
)

# The stage that the design took out of use; its name is spoken nowhere else.
_POTENTIAL_PROBLEM = "potential_problem"
CLOSING_NAME_SUFFIX = "_reflection"

_STAGES: Tuple[StageRecord, ...] = (
    StageRecord(ids.PROJECT_ID, STAGE_PROJECT),
    StageRecord(ids.GENERATION_ID, STAGE_GENERATION, kind=STAGE_KIND_DIVISION),
    StageRecord(ids.IDEA_ID, STAGE_IDEA, recursive=True, reliability=RELIABILITY_UNCONFIRMED),
    StageRecord(ids.IDEA_REFLECTION_ID, STAGE_IDEA + CLOSING_NAME_SUFFIX),
    StageRecord(ids.PROBE_ID, STAGE_PROBE, recursive=True, reliability=RELIABILITY_OBSERVED),
    StageRecord(ids.PROBE_REFLECTION_ID, STAGE_PROBE + CLOSING_NAME_SUFFIX),
    StageRecord(
        ids.POTENTIAL_PROBLEM_ID, _POTENTIAL_PROBLEM, recursive=True, reliability=RELIABILITY_UNCONFIRMED,
        retirement=Retirement(None, ids.REFLECTION_ID),
    ),
    StageRecord(ids.POTENTIAL_PROBLEM_REFLECTION_ID, _POTENTIAL_PROBLEM + CLOSING_NAME_SUFFIX),
    StageRecord(ids.CONCEPT_ID, STAGE_CONCEPT, kind=STAGE_KIND_DECISION, recursive=True),
    StageRecord(ids.STRUCTURE_ID, STAGE_STRUCTURE),
    StageRecord(ids.BEHAVIOUR_ID, STAGE_BEHAVIOUR),
    StageRecord(ids.IMPLEMENTATION_ID, STAGE_IMPLEMENTATION),
    StageRecord(ids.INTEGRATION_ID, STAGE_INTEGRATION, kind=STAGE_KIND_PROOF),
    StageRecord(ids.REFLECTION_ID, STAGE_REFLECTION),
    # the noun vocabulary, a chain of its own under the root like idea and probe, and its closing.
    StageRecord(ids.NOUN_ID, STAGE_NOUN, recursive=True),
    StageRecord(ids.NOUN_REFLECTION_ID, STAGE_NOUN + CLOSING_NAME_SUFFIX),
)

_TRANSITIONS: Dict[str, Tuple[str, ...]] = {
    ids.PROJECT_ID: (ids.GENERATION_ID, ids.IDEA_ID, ids.PROBE_ID, ids.POTENTIAL_PROBLEM_ID, ids.NOUN_ID),
    ids.GENERATION_ID: (ids.CONCEPT_ID,),
    ids.IDEA_ID: (ids.IDEA_ID, ids.IDEA_REFLECTION_ID),
    ids.IDEA_REFLECTION_ID: (),
    ids.PROBE_ID: (ids.PROBE_ID, ids.PROBE_REFLECTION_ID),
    ids.PROBE_REFLECTION_ID: (),
    ids.POTENTIAL_PROBLEM_ID: (ids.POTENTIAL_PROBLEM_ID, ids.POTENTIAL_PROBLEM_REFLECTION_ID),
    ids.POTENTIAL_PROBLEM_REFLECTION_ID: (),
    ids.CONCEPT_ID: (ids.STRUCTURE_ID, ids.CONCEPT_ID),
    ids.STRUCTURE_ID: (ids.BEHAVIOUR_ID,),
    ids.BEHAVIOUR_ID: (ids.IMPLEMENTATION_ID,),
    ids.IMPLEMENTATION_ID: (ids.INTEGRATION_ID,),
    ids.INTEGRATION_ID: (ids.REFLECTION_ID,),
    ids.REFLECTION_ID: (),
    ids.NOUN_ID: (ids.NOUN_ID, ids.NOUN_REFLECTION_ID),
    ids.NOUN_REFLECTION_ID: (),
}

_WORK = (
    ids.GENERATION_ID, ids.CONCEPT_ID, ids.STRUCTURE_ID, ids.BEHAVIOUR_ID, ids.IMPLEMENTATION_ID, ids.INTEGRATION_ID,
    ids.REFLECTION_ID,
)
_PROBES = (ids.PROBE_ID, ids.PROBE_REFLECTION_ID)
_IDEAS = (ids.IDEA_ID, ids.IDEA_REFLECTION_ID)
_NOUNS = (ids.NOUN_ID, ids.NOUN_REFLECTION_ID)

_ROLES: Tuple[RoleRecord, ...] = (
    RoleRecord(
        ids.DESIGNER_ID, "designer",
        writes=(ids.GENERATION_ID, ids.CONCEPT_ID, ids.STRUCTURE_ID, ids.BEHAVIOUR_ID, *_IDEAS, *_PROBES, *_NOUNS),
        confronts=(*_WORK, *_IDEAS, *_PROBES, ids.POTENTIAL_PROBLEM_ID, ids.POTENTIAL_PROBLEM_REFLECTION_ID,
                   *_NOUNS),
        todo=(ids.CONCEPT_ID, ids.STRUCTURE_ID, ids.REFLECTION_ID),
        orders_work=True,
    ),
    RoleRecord(
        ids.IMPLEMENTER_ID, "implementer",
        writes=(ids.IMPLEMENTATION_ID, ids.INTEGRATION_ID),
        confronts=(*_WORK, *_PROBES, *_NOUNS),
        todo=(ids.BEHAVIOUR_ID, ids.IMPLEMENTATION_ID),
    ),
    RoleRecord(
        ids.REVIEWER_ID, "reviewer",
        writes=(ids.REFLECTION_ID, ids.IDEA_REFLECTION_ID, ids.PROBE_REFLECTION_ID, ids.POTENTIAL_PROBLEM_REFLECTION_ID,
                ids.NOUN_REFLECTION_ID),
        confronts=(*_WORK, *_PROBES, ids.IDEA_REFLECTION_ID, ids.POTENTIAL_PROBLEM_REFLECTION_ID, *_NOUNS),
        todo=(ids.INTEGRATION_ID,),
    ),
)

PRODUCT_DEFINITION = StageDefinition(stages=_STAGES, transitions=_TRANSITIONS, roles=_ROLES)

_PRODUCT_PROCESS: ProcessDefinition = PRODUCT_DEFINITION.process_definition()


def product_process_definition() -> ProcessDefinition:
    """제품의 정의가 판정에 쓰는 표(공유 한 벌 — 조회만 있고 변경자가 없다)."""
    return _PRODUCT_PROCESS


# 기본 층별 산문이 이름을 적는 stage — 산문의 자리표시자마다 식별자다.
PROSE_STAGES: Dict[str, str] = {
    one.name: one.stage_id for one in _STAGES[1:]
    if one.retirement is None and one.stage_id != ids.POTENTIAL_PROBLEM_REFLECTION_ID
}


def _prose_reference() -> ProcessDefinition:
    """산문이 말하는 chain 들만의 표 — 물러난 stage 의 chain 은 산문에 없다."""
    spoken = {ids.PROJECT_ID, *PROSE_STAGES.values()}
    return StageDefinition(
        tuple(one for one in _STAGES if one.stage_id in spoken),
        {one: tuple(child for child in _TRANSITIONS[one] if child in spoken) for one in _TRANSITIONS if one in spoken},
    ).process_definition()


_PROSE_REFERENCE = _prose_reference()


def embeds_product(definition: ProcessDefinition) -> bool:
    """기본 층별 산문이 말하는 chain 들이 이 표에 온전히 들어 있는가 — 그 산문이 이 저장소에서도 참인 조건."""
    return definition.embeds(_PROSE_REFERENCE)


def is_product(definition: ProcessDefinition) -> bool:
    """제품의 정의 그 표인가."""
    return definition.equals(_PRODUCT_PROCESS)


__all__ = ["CLOSING_NAME_SUFFIX", "PRODUCT_DEFINITION", "PROSE_STAGES", "embeds_product", "is_product", "product_process_definition"]
