"""A stage that holds the product's identity follows the product's text.

The table is one a project may keep: the product's chain under the names the product used before, and storehouses of its
own (no ``idea``). A stage with the product's identity reads that stage's text, another reads the
general text of its place. The implementer's item calls ``idea`` by name, so both of its stages fall to the general text
and the implementer of such a store is told none of its role's rules, which it was told before the change.
"""

from __future__ import annotations

from typing import Dict, List

import pytest

from lncontext.body import product_stage_ids as ids
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.stage_definition import StageDefinition
from lncontext.body.stage_definition_migration import plan_for_names
from lncontext.interface_text import text
from lncontextservice.surface.stage_guides import followed_template, named_stages, named_text

WORK = ["세대", "컨셉", "구조설계", "동작설계", "구현", "통합", "반성"]
OWN = ["창고", "매뉴얼", "프로브"]


def _renamed_definition() -> StageDefinition:
    table: Dict[str, List[str]] = {one: [below] for one, below in zip(WORK, WORK[1:])}
    table.update({"반성": [], "프로젝트": ["세대", *OWN], **{one: [one] for one in OWN}})
    old = ProcessDefinition(["프로젝트", *WORK, *OWN], table, disposition_tags=["반성"])
    return plan_for_names(old, {}, store_id="store-of-the-test").definition


def _general() -> List[str]:
    return [text(f"tool.stage_guide.general.{place}") for place in ("division", "decision", "proof", "closing", "design", "other")]


@pytest.mark.parametrize("stage_id", [ids.CONCEPT_ID, ids.BEHAVIOUR_ID, ids.REFLECTION_ID])
def test_the_designer_and_the_reviewer_of_such_a_store_read_the_product_s_text(stage_id: str) -> None:
    assert followed_template(_renamed_definition().process_definition(), stage_id) not in _general()


def test_the_stages_of_its_own_read_the_general_text() -> None:
    definition = _renamed_definition()
    process = definition.process_definition()
    own = [one.stage_id for one in definition.stages if one.name in OWN]
    assert all(followed_template(process, one) in _general() for one in own)


@pytest.mark.parametrize("stage_id", [ids.IMPLEMENTATION_ID, ids.INTEGRATION_ID])
def test_the_implementer_of_such_a_store_reads_the_product_s_text(stage_id: str) -> None:
    assert followed_template(_renamed_definition().process_definition(), stage_id) not in _general()


@pytest.mark.parametrize("stage_id", [ids.CONCEPT_ID, ids.IMPLEMENTATION_ID, ids.INTEGRATION_ID, ids.REFLECTION_ID])
def test_the_text_calls_no_stage_the_definition_lacks_and_leaves_no_placeholder(stage_id: str) -> None:
    definition = _renamed_definition()
    process = definition.process_definition()
    template = followed_template(process, stage_id)
    assert all(process.is_known(one) for one in named_stages(template))
    said = named_text(template, {one.stage_id: one.name for one in definition.stages})
    assert "{" not in said and not any(line.strip() in ("", "-") for line in said.strip().split("\n") if line.startswith("-"))


def test_a_definition_that_lacks_a_stage_of_the_head_line_reads_the_general_text() -> None:
    """The head line says which stages the role writes; it cannot be cut, so the whole text is another store's."""
    whole = _renamed_definition().process_definition()
    order = [one for one in whole.chain_order() if one != ids.INTEGRATION_ID]
    table = {one: [below for below in whole.allowed_from(one) if below != ids.INTEGRATION_ID] for one in order}
    table[ids.IMPLEMENTATION_ID] = [ids.REFLECTION_ID]
    lacking = ProcessDefinition(order, table, disposition_tags=[ids.REFLECTION_ID])
    assert followed_template(lacking, ids.IMPLEMENTATION_ID) in _general()
