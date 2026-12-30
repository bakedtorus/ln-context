"""Two copies of one store, each moved to stage ids on its own machine, are still of one chain.

The migration gives a stage of the store's own a new random identity wherever it runs, so the same stage of the same
project has two identities after two copies are moved. The design leaves what the machine cannot know to the person,
and the design is about stores that could never be merged; here the person has no answer that joins them.
"""

from __future__ import annotations

from typing import Dict, List

import pytest

from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.stage_definition import StageDefinition
from lncontext.body.stage_definition_change import FormerNames
from lncontext.body.stage_definition_migration import plan_for_names
from lncontext.recovery.stage_matching import AnswerRefused, match_stages, read_answers

WORK = ["세대", "컨셉", "구조설계", "동작설계", "구현", "통합", "반성"]
OWN = "창고"


def _moved() -> StageDefinition:
    table: Dict[str, List[str]] = {one: [below] for one, below in zip(WORK, WORK[1:])}
    table.update({"반성": [], "프로젝트": ["세대", OWN], OWN: [OWN]})
    return plan_for_names(ProcessDefinition(["프로젝트", *WORK, OWN], table, disposition_tags=["반성"]), {}, store_id="store-of-the-test").definition


def _id(definition: StageDefinition, name: str) -> str:
    return next(one.stage_id for one in definition.stages if one.name == name)


def test_the_chain_of_the_product_is_one_in_both_copies() -> None:
    here, there = _moved(), _moved()
    assert [_id(here, one) for one in WORK] == [_id(there, one) for one in WORK]


def test_a_stage_of_its_own_is_one_in_both_copies_or_the_person_can_say_so() -> None:
    here, there = _moved(), _moved()
    if _id(here, OWN) == _id(there, OWN):
        return
    match = match_stages(
        used=[_id(there, OWN)], nestings=(), source=there, target=here, base_revision_no=1, answers={},
        former=FormerNames(dict((name, one) for one, name in here.names_by_stage_id().items()), {}),
    )
    assert [one.kind for one in match.questions] == ["stage_name_taken"]
    try:
        answers = read_answers({OWN: OWN}, words=[_id(there, OWN)], source=there, target=here, standing={})
    except AnswerRefused as refused:
        pytest.fail(f"the person's answer «the same stage» is refused: {refused.detail}")
    assert [one.stage_id for one in answers] == [_id(here, OWN)]
