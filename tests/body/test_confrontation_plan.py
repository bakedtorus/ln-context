"""초안 stage마다의 대면 계획 — 기본 정의표로 잰다."""

from __future__ import annotations

import pytest

from lncontext.body.product_stage_ids import (
    BEHAVIOUR_ID,
    CONCEPT_ID,
    GENERATION_ID,
    IDEA_ID,
    IDEA_REFLECTION_ID,
    IMPLEMENTATION_ID,
    INTEGRATION_ID,
    NOUN_ID,
    POTENTIAL_PROBLEM_ID,
    PROBE_ID,
    REFLECTION_ID,
    STRUCTURE_ID,
)
from lncontext.body.confrontation_plan import (
    SECTION_ANCESTOR,
    SECTION_OPEN_REFLECTION,
    SECTION_SIBLING,
    SECTION_SIMILAR,
    plan_for,
)
from lncontext.body.product_stages import product_process_definition

TREE_FIRST = (SECTION_ANCESTOR, SECTION_SIBLING, SECTION_SIMILAR)


def test_a_concept_draft_reads_similar_then_tree_then_open_reflections() -> None:
    plan = plan_for(product_process_definition(), CONCEPT_ID)

    assert plan is not None
    assert plan.order == (SECTION_SIMILAR, SECTION_SIBLING, SECTION_ANCESTOR, SECTION_OPEN_REFLECTION)
    assert set(plan.similar_stage_tags) == {
        CONCEPT_ID, STRUCTURE_ID, BEHAVIOUR_ID, IMPLEMENTATION_ID, IDEA_ID, PROBE_ID, POTENTIAL_PROBLEM_ID,
        NOUN_ID,
    }
    assert plan.open_reflection_stage_tags == (REFLECTION_ID,)


@pytest.mark.parametrize(
    ("stage_tag", "similar"),
    [
        (STRUCTURE_ID, (STRUCTURE_ID, BEHAVIOUR_ID, IMPLEMENTATION_ID)),
        (BEHAVIOUR_ID, (BEHAVIOUR_ID, IMPLEMENTATION_ID)),
        (IMPLEMENTATION_ID, (IMPLEMENTATION_ID,)),
    ],
)
def test_a_design_or_implementation_draft_reads_the_tree_first(stage_tag: str, similar: tuple) -> None:
    plan = plan_for(product_process_definition(), stage_tag)

    assert plan is not None
    assert plan.order == TREE_FIRST
    assert plan.similar_stage_tags == similar
    assert plan.open_reflection_stage_tags == ()


@pytest.mark.parametrize("stage_tag", [INTEGRATION_ID, REFLECTION_ID, IDEA_REFLECTION_ID, GENERATION_ID])
def test_conclusion_and_generation_drafts_have_no_plan(stage_tag: str) -> None:
    assert plan_for(product_process_definition(), stage_tag) is None


def test_a_draft_of_a_chain_without_a_division_is_compared_with_its_whole_chain() -> None:
    """idea 초안은 idea chain 전체를 본다."""
    plan = plan_for(product_process_definition(), IDEA_ID)

    assert plan is not None
    assert plan.order == (SECTION_SIMILAR, SECTION_SIBLING, SECTION_ANCESTOR)
    assert plan.similar_stage_tags == (IDEA_ID, IDEA_REFLECTION_ID)
