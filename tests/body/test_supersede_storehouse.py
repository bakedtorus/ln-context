"""idea chain 의 대체 — 모든 chain 이 작업 chain 과 같은 근거 규칙 하나를 쓴다.

과녁:

- 근거는 대상의 chain 의 닫음 node다 — 같은 stage 의 새 자식은 근거가 아니다.
- 후계가 대상의 자손이면 거절이다 — 직속 자식을 올려 세우던 승격은 없다.
- 근거를 품은 닫음 가지는 대상 아래 남고, 나머지 자식은 후계 아래로 간다.
- 각 경우 뒤에 **파생 상태 표 = 전량 재계산**.
"""

from __future__ import annotations

import pytest
from write_stage import (
    BEHAVIOUR,
    CONCEPT,
    STOREHOUSE,
    STRUCTURE,
    WriteStage,
)

from lncontext.body.product_stage_ids import IDEA_REFLECTION_ID, INTEGRATION_ID, REFLECTION_ID
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.supersede_op import SupersedeWithExistingOp
from lncontext.body.supersede_outcome import SupersedeOutcome
from lncontext.body.refusal import Refusal
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import (
    REFUSAL_COMMIT_FIRST,
    VERDICT_CHANGED,
)


def _supersede(
    stage: WriteStage, target: int, successor: int, reason: int
) -> SupersedeOutcome:
    return SupersedeWithExistingOp(
        target_no=target,
        successor_no=successor,
        target_current_body=stage.body_of(target),
        successor_current_body=stage.body_of(successor),
        knot_no=reason,
        corpus=stage.corpus,
        now=stage.tick(),
        actor="시험",
    ).apply(stage.ctx)


def _reason_refusal(rejection: WriteRejection) -> Refusal:
    return next(
        one
        for one in rejection.refusals()
        if one.values.get("argument_name") == "reason_no"
    )


def _assert_table_equals_survey(stage: WriteStage) -> None:
    """파생 상태 표 전량 = 루트 후위 훑기 — 이행·승격 뒤에도 같은 오라클."""
    survey = stage.ctx.projection().tree_survey(ROOT_ITEM_NO)
    assert {
        state.item_no: (state.state, state.close_no, state.is_open_leaf)
        for state in survey.each()
    } == {
        row.item_no: (row.state, row.close_no, row.is_open_leaf)
        for row in stage.ctx.tree_state().each()
    }


def _parent_of(stage: WriteStage, item_no: int) -> int | None:
    return stage.ctx.projection().current_parent_of(item_no)


# ----------------------------------------------------------- 작업 축은 그대로


def test_a_work_axis_target_still_needs_a_reflection() -> None:
    """직속 자식이라도 작업 축의 대상이면 근거가 못 된다 — 창고 규칙이 새지 않는다."""
    stage = WriteStage()
    concept = stage.plant("컨셉", CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept)
    child = stage.plant("A의 동작", BEHAVIOUR, target)
    successor = stage.plant("설계 A′", STRUCTURE, concept)

    with pytest.raises(WriteRejection) as caught:
        _supersede(stage, target, successor, child)

    refusal = _reason_refusal(caught.value)
    assert refusal.code == REFUSAL_COMMIT_FIRST
    assert refusal.values["requirements"] == {
        "stage_name": REFLECTION_ID,
        "alternative": {"stage_name": INTEGRATION_ID, "descendant_of_no": target},
    }
    assert "actual_verdict_tag" not in refusal.values
    assert f"reason_no {child}" in refusal.values["explanation_text"]
    assert stage.ctx.edges().superseded_by(target) is None


def test_a_work_axis_target_accepts_a_changed_reflection_anywhere() -> None:
    stage = WriteStage()
    elsewhere = stage.plant("근거 컨셉", CONCEPT)
    knot = stage.knot_under(elsewhere, disposition=VERDICT_CHANGED)
    concept = stage.plant("컨셉", CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept)
    successor = stage.plant("설계 A′", STRUCTURE, concept)

    outcome = _supersede(stage, target, successor, knot)

    assert outcome.ground_knot_no == knot
    assert _parent_of(stage, successor) == concept
    _assert_table_equals_survey(stage)


# ------------------------------------------------------------ idea chain


def _closed_idea(stage: WriteStage, gist: str = "옛 아이디어") -> tuple[int, int]:
    target = stage.plant(gist, STOREHOUSE)
    return target, stage.plant("닫음", IDEA_REFLECTION_ID, target)


def test_an_idea_is_superseded_on_its_closing_and_its_other_children_move() -> None:
    stage = WriteStage()
    target, closing = _closed_idea(stage)
    child = stage.plant("자식", STOREHOUSE, target)
    successor = stage.plant("새 아이디어", STOREHOUSE)

    outcome = _supersede(stage, target, successor, closing)

    assert (outcome.ground_knot_no, outcome.migrated_children, outcome.kept_child_no) == (closing, 1, closing)
    assert _parent_of(stage, child) == successor
    assert _parent_of(stage, closing) == target
    _assert_table_equals_survey(stage)


@pytest.mark.parametrize("depth", [1, 2])
def test_a_successor_under_the_target_is_refused_however_deep(depth: int) -> None:
    stage = WriteStage()
    target, closing = _closed_idea(stage)
    successor = target
    for step in range(depth):
        successor = stage.plant(f"자손 {step}", STOREHOUSE, successor)

    with pytest.raises(WriteRejection) as caught:
        _supersede(stage, target, successor, closing)

    refusal = next(one for one in caught.value.refusals() if one.case == "successor_inside_target")
    assert refusal.values["requirements"] == {"stage_name": STOREHOUSE, "parent_no": ROOT_ITEM_NO}
    assert stage.ctx.edges().superseded_by(target) is None
    _assert_table_equals_survey(stage)


def test_a_closing_numbered_after_the_successor_does_not_ground_it() -> None:
    stage = WriteStage()
    target = stage.plant("옛 아이디어", STOREHOUSE)
    successor = stage.plant("새 아이디어", STOREHOUSE)
    closing = stage.plant("늦은 닫음", IDEA_REFLECTION_ID, target)

    with pytest.raises(WriteRejection) as caught:
        _supersede(stage, target, successor, closing)

    assert [one.case for one in caught.value.refusals()] == ["successor_not_after_reason"]
    assert stage.ctx.edges().superseded_by(target) is None


def test_a_superseded_closing_does_not_ground_the_target() -> None:
    stage = WriteStage()
    target, closing = _closed_idea(stage)
    newer = stage.plant("더 새 닫음", IDEA_REFLECTION_ID, target)
    stage.ctx.edges().add_parallel(
        from_no=newer, to_no=closing, attr="supersedes", ground_knot=newer, at=stage.tick()
    )
    successor = stage.plant("새 아이디어", STOREHOUSE)

    with pytest.raises(WriteRejection) as caught:
        _supersede(stage, target, successor, closing)

    assert _reason_refusal(caught.value).case == "node_superseded"
    assert stage.ctx.edges().superseded_by(target) is None
