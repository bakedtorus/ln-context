"""구분 없는 chain 이 제 reflection 으로 닫힌다 — idea chain 에 닫음을 둔 정의로."""

from __future__ import annotations

import pytest
from write_stage import CONCEPT, INTEGRATION, IMPLEMENTATION, STRUCTURE, WriteStage

from lncontext.body.confrontation_plan import SECTION_SIMILAR, plan_for
from lncontext.body.product_stage_ids import (
    GENERATION_ID,
    IDEA_ID,
    IDEA_REFLECTION_ID,
    IMPLEMENTER_ID,
    NOUN_REFLECTION_ID,
    POTENTIAL_PROBLEM_REFLECTION_ID,
    PROBE_REFLECTION_ID,
    REFLECTION_ID,
)
from lncontext.body.product_stages import product_process_definition
from lncontext.body.register_request import RegisterRequest
from lncontext.body.reliability_levels import ReliabilityLevels
from lncontext.body.role_boundary import ALLOW, REFUSE, judge
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.stage_work import StageWork
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import VERDICT_DONE

STAGE_IDEA, IDEA_REFLECTION, STAGE_REFLECTION = IDEA_ID, IDEA_REFLECTION_ID, REFLECTION_ID


@pytest.fixture
def stage() -> WriteStage:
    return WriteStage()


def _state(stage: WriteStage, node_no: int) -> str:
    states = {row.item_no: row.state for row in stage.ctx.tree_state().each()}
    survey = {one.item_no: one.state for one in stage.ctx.projection().tree_survey(ROOT_ITEM_NO).each()}
    assert states == survey
    return states[node_no]


def _close(stage: WriteStage, node_no: int) -> int:
    return stage.plant("아이디어 반성", IDEA_REFLECTION, node_no, disposition=VERDICT_DONE)


# ------------------------------------------------------------ 닫힘


def test_an_idea_closes_on_its_own_reflection_and_opens_again_under_a_new_child(stage: WriteStage) -> None:
    idea = stage.plant("아이디어", STAGE_IDEA)
    assert _state(stage, idea) == "open"
    _close(stage, idea)
    assert _state(stage, idea) == "resolved"
    child = stage.plant("아이디어의 아이디어", STAGE_IDEA, idea)
    assert _state(stage, idea) == "open"
    _close(stage, child)
    assert _state(stage, idea) == "resolved"


def test_a_verdict_does_not_close_an_idea_whose_child_is_open(stage: WriteStage) -> None:
    idea = stage.plant("아이디어", STAGE_IDEA)
    stage.plant("열린 자식", STAGE_IDEA, idea)
    _close(stage, idea)
    assert _state(stage, idea) == "open"


def test_the_other_chain_s_closing_does_not_stand_under_an_idea(stage: WriteStage) -> None:
    idea = stage.plant("아이디어", STAGE_IDEA)
    with pytest.raises(WriteRejection) as caught:
        stage.plant("엉뚱한 반성", STAGE_REFLECTION, idea, disposition=VERDICT_DONE)
    assert caught.value.refusals()[0].values["expected"] == [STAGE_IDEA, IDEA_REFLECTION]


def test_a_verdict_stands_only_on_a_closing_of_either_chain(stage: WriteStage) -> None:
    idea = stage.plant("아이디어", STAGE_IDEA)
    reserved = stage.reserve("자식", STAGE_IDEA, idea)
    with pytest.raises(WriteRejection) as caught:
        stage.register(RegisterRequest(
            reservation_no=reserved.reservation_no, gist="자식", body="자식의 본문", stage_tag=STAGE_IDEA,
            derivation_ref=idea, disposition=VERDICT_DONE, actor="시험",
        ))
    assert caught.value.refusals()[0].values["expected"] == [
        IDEA_REFLECTION, PROBE_REFLECTION_ID, POTENTIAL_PROBLEM_REFLECTION_ID, STAGE_REFLECTION, NOUN_REFLECTION_ID,
    ]
    assert _state(stage, idea) == "open"


# ------------------------------------------------------------ 대체의 근거


def test_an_idea_is_superseded_on_its_own_chain_s_reflection(stage: WriteStage) -> None:
    target = stage.plant("옛 아이디어", STAGE_IDEA)
    knot = _close(stage, target)
    successor = stage.plant("새 아이디어", STAGE_IDEA)
    stage.supersede(target, successor, knot)
    edge = stage.ctx.edges().superseded_by(target)
    assert edge is not None and (edge.from_no, edge.ground_knot) == (successor, knot)


def test_a_same_stage_child_no_longer_grounds_a_supersession(stage: WriteStage) -> None:
    target = stage.plant("옛 아이디어", STAGE_IDEA)
    child = stage.plant("자식", STAGE_IDEA, target)
    successor = stage.plant("새 아이디어", STAGE_IDEA)
    with pytest.raises(WriteRejection) as caught:
        stage.supersede(target, successor, child)
    assert caught.value.refusals()[0].values["requirements"] == {"stage_name": IDEA_REFLECTION}
    assert stage.ctx.edges().superseded_by(target) is None


def test_another_chain_s_reflection_does_not_ground_a_supersession(stage: WriteStage) -> None:
    idea = stage.plant("아이디어", STAGE_IDEA)
    other_chain = _close(stage, idea)
    concept = stage.plant("컨셉", CONCEPT)
    target = stage.plant("설계", STRUCTURE, concept)
    successor = stage.plant("새 설계", STRUCTURE, concept)
    with pytest.raises(WriteRejection) as caught:
        stage.supersede(target, successor, other_chain)
    # a reflection anywhere, or as its alternative an integration among the target's descendants.
    assert caught.value.refusals()[0].values["requirements"] == {
        "stage_name": STAGE_REFLECTION, "alternative": {"stage_name": INTEGRATION, "descendant_of_no": target},
    }


# ------------------------------------------------------------ 판정


def test_the_chain_without_a_division_is_not_work() -> None:
    work = StageWork(product_process_definition())
    assert work.work_stages()[0] == CONCEPT and work.work_stages()[-1] == STAGE_REFLECTION
    assert IDEA_REFLECTION in work.storehouse_stages()
    assert work.conclusion_stages() == (
        INTEGRATION, IDEA_REFLECTION, PROBE_REFLECTION_ID, POTENTIAL_PROBLEM_REFLECTION_ID, STAGE_REFLECTION,
        NOUN_REFLECTION_ID,
    )
    assert product_process_definition().generation_tags() == (GENERATION_ID,)


def test_an_idea_under_an_idea_is_no_reproduction() -> None:
    process = product_process_definition()
    implementer = process.roles().role_set([IMPLEMENTER_ID])
    assert judge(process, implementer, STAGE_IDEA, STAGE_IDEA, False, reproduces=True).kind == REFUSE
    assert judge(process, implementer, INTEGRATION, IMPLEMENTATION, False, reproduces=True).kind == ALLOW


def test_an_idea_draft_is_compared_with_its_whole_chain() -> None:
    definition = product_process_definition()
    plan = plan_for(definition, STAGE_IDEA)
    assert plan is not None
    assert plan.order[0] == SECTION_SIMILAR
    assert plan.similar_stage_tags == (STAGE_IDEA, IDEA_REFLECTION)
    assert plan_for(definition, IDEA_REFLECTION) is None  # a closing is compared inside its own tree


def test_the_ninth_idea_under_one_idea_stands(stage: WriteStage) -> None:
    idea = stage.plant("아이디어", STAGE_IDEA)
    for number in range(9):
        stage.plant(f"자식 {number}", STAGE_IDEA, idea)
    assert len(stage.ctx.edges().children_current(idea)) == 9


def test_an_idea_is_adopted_by_the_decision_stage_that_cites_it(stage: WriteStage) -> None:
    idea = stage.plant("아이디어", STAGE_IDEA)
    concept = stage.plant("컨셉", CONCEPT, citations=(idea,))
    stage.plant("구조", STRUCTURE, concept, citations=(idea,))
    levels = ReliabilityLevels(stage.ctx)
    assert levels.adopted_by_nos(idea) == (concept,)


def test_an_open_idea_reflection_needs_no_decision_relevance(stage: WriteStage) -> None:
    """결정이 없는 chain 의 열린 reflection 은 관련도를 묻지 않고 선다."""
    idea = stage.plant("아이디어", STAGE_IDEA)
    reflection = stage.plant("열린 반성", IDEA_REFLECTION, idea)
    assert _state(stage, reflection) == "open"
