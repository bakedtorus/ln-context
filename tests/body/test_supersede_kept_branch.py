"""supersede의 근거 가지(kept)와 integration 근거 — 설계.

- 리뷰 없이 쓴 integration도 근거다. 단 대상 X의 자손이어야 한다.
- 근거를 품은 X의 자식(kept)은 후계로 옮기지 않고 X 아래 남는다 — 이행의 기록이고,
  그 integration은 리뷰어의 대기다.
- reflection 근거는 X 밖에 서도 된다(설계의 merge) — 그때 kept는 없다.
- 접기는 X 아래 남은 kept를 «이행 뒤의 새 파생»(구조 위반)으로 세지 않는다.
- 지도의 경로가 물러난 X를 지나면 그 요지에 후계 번호가 붙는다.
"""

from __future__ import annotations

import pytest
from write_stage import BEHAVIOUR, CONCEPT, INTEGRATION, REFLECTION, STRUCTURE, WriteStage

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
    IMPLEMENTATION_ID,
    INTEGRATION_ID,
)
from lncontext.body.refusal import Refusal
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.supersede_outcome import SupersedeOutcome
from lncontext.body.todo_map import TodoMap
from lncontext.body.tree_status import OPEN, RESOLVED, SUPERSEDED
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import (
    REASON_REASON_NOT_UNDER_TARGET,
    REFUSAL_COMMIT_FIRST,
)


def _table_equals_survey(stage: WriteStage) -> None:
    survey = stage.ctx.projection().tree_survey(ROOT_ITEM_NO)
    assert {
        state.item_no: (state.state, state.close_no, state.is_open_leaf)
        for state in survey.each()
    } == {
        row.item_no: (row.state, row.close_no, row.is_open_leaf)
        for row in stage.ctx.tree_state().each()
    }


def _scene(stage: WriteStage) -> dict:
    """구조 X 아래 동작 둘 — 하나(cause) 아래에 재검토 사슬을 integration까지 쓴다."""
    concept = stage.plant("컨셉", CONCEPT)
    target = stage.plant("설계 X", STRUCTURE, concept, body="X의 본문")
    cause = stage.plant("원인 동작", BEHAVIOUR, target)
    other = stage.plant("다른 동작", BEHAVIOUR, target)
    implementation, integration = stage.ladder(cause, prefix="재검토")
    successor = stage.plant("설계 N", STRUCTURE, concept, body="N의 본문")
    return {
        CONCEPT_ID: concept,
        "target": target,
        "cause": cause,
        "other": other,
        IMPLEMENTATION_ID: implementation,
        INTEGRATION_ID: integration,
        "successor": successor,
    }


def test_an_integration_under_the_target_grounds_it_and_its_branch_stays() -> None:
    stage = WriteStage()
    scene = _scene(stage)

    outcome = stage.supersede(scene["target"], scene["successor"], scene[INTEGRATION_ID])

    assert outcome == SupersedeOutcome(
        target_no=scene["target"],
        successor_no=scene["successor"],
        ground_knot_no=scene[INTEGRATION_ID],
        migrated_children=1,
        kept_child_no=scene["cause"],
    )
    projection = stage.ctx.projection()
    assert projection.is_withdrawn(scene["target"]) is True
    # 근거 가지는 제자리 — 그 아래 사슬도 그대로다.
    assert projection.current_parent_of(scene["cause"]) == scene["target"]
    assert projection.current_parent_of(scene[IMPLEMENTATION_ID]) == scene["cause"]
    assert stage.ctx.edges().migrations_of(scene["cause"]) == ()
    # 다른 자식만 후계로 갔다.
    assert projection.current_parent_of(scene["other"]) == scene["successor"]
    assert stage.ctx.edges().children_current(scene["successor"]) == (scene["other"],)
    _table_equals_survey(stage)


def test_an_integration_outside_the_target_is_refused_with_its_place() -> None:
    stage = WriteStage()
    # X 밖의 사슬을 후계보다 먼저 세운다 — 순서 거절이 아니라 자리 거절을 보려고.
    elsewhere = stage.plant("설계 Y", STRUCTURE, stage.plant("딴 컨셉", CONCEPT))
    rungs = stage.ladder(stage.plant("Y의 동작", BEHAVIOUR, elsewhere), prefix="Y")
    outside = rungs[-1]
    scene = _scene(stage)
    calls_before = tuple(stage.corpus.calls)

    with pytest.raises(WriteRejection) as caught:
        stage.supersede(scene["target"], scene["successor"], outside)

    (refusal,) = caught.value.refusals()
    assert isinstance(refusal, Refusal)
    assert refusal.code == REFUSAL_COMMIT_FIRST
    assert refusal.values["argument_name"] == "reason_no"
    assert refusal.values["reason_tag"] == REASON_REASON_NOT_UNDER_TARGET
    assert refusal.values["reason_no"] == outside
    assert refusal.values["node_no"] == scene["target"]
    assert refusal.values["requirements"] == {
        "stage_name": BEHAVIOUR,
        "parent_no": scene["target"],
    }
    explanation = refusal.values["explanation_text"]
    assert f"reason_no {outside}" in explanation and f"node_no {scene['target']}" in explanation
    # 아무것도 눕지 않았다.
    assert stage.ctx.edges().superseded_by(scene["target"]) is None
    assert tuple(stage.corpus.calls) == calls_before


def test_a_behaviour_reason_is_refused_with_both_ways_in_requirements() -> None:
    """requirements 첫 칸은 어디에나 설 reflection, alternative는 X의 자손인 integration."""
    stage = WriteStage()
    scene = _scene(stage)
    calls_before = tuple(stage.corpus.calls)

    with pytest.raises(WriteRejection) as caught:
        stage.supersede(scene["target"], scene["successor"], scene["cause"])

    (refusal,) = caught.value.refusals()
    assert refusal.code == REFUSAL_COMMIT_FIRST
    assert refusal.case == "reason_not_reflection"
    assert refusal.values["reason_no"] == scene["cause"]
    assert refusal.values["node_no"] == scene["target"]
    assert refusal.values["requirements"] == {
        "stage_name": REFLECTION,
        "alternative": {"stage_name": INTEGRATION, "descendant_of_no": scene["target"]},
    }
    # 거절은 아무것도 눕히지 않았다 — 그 뒤 같은 장면에서 integration 근거는 통과한다.
    assert stage.ctx.edges().superseded_by(scene["target"]) is None
    assert tuple(stage.corpus.calls) == calls_before
    outcome = stage.supersede(scene["target"], scene["successor"], scene[INTEGRATION_ID])
    assert outcome.kept_child_no == scene["cause"]


def test_a_reflection_outside_the_target_still_grounds_and_moves_every_child() -> None:
    """한 reflection이 여러 대상을 물린다; X 밖이라 kept는 없다."""
    stage = WriteStage()
    knot = stage.knot_under(stage.plant("근거 컨셉", CONCEPT), prefix="근거길")
    scene = _scene(stage)

    outcome = stage.supersede(scene["target"], scene["successor"], knot)

    assert outcome.kept_child_no is None
    assert outcome.migrated_children == 2
    projection = stage.ctx.projection()
    assert projection.current_parent_of(scene["cause"]) == scene["successor"]
    assert projection.current_parent_of(scene["other"]) == scene["successor"]
    _table_equals_survey(stage)


def test_a_kept_branch_is_not_a_structural_anomaly() -> None:
    stage = WriteStage()
    scene = _scene(stage)
    stage.supersede(scene["target"], scene["successor"], scene[INTEGRATION_ID])

    survey = stage.ctx.projection().tree_survey(scene[CONCEPT_ID])
    retired = survey.of(scene["target"])
    assert retired is not None
    assert retired.state == SUPERSEDED
    assert retired.anomalies == ()
    assert survey.anomalies() == ()
    # 남은 사슬은 보통처럼 계산된다 — integration은 열린 잎이다(리뷰어의 대기).
    integration = survey.of(scene[INTEGRATION_ID])
    assert integration is not None and integration.is_open_leaf is True
    _table_equals_survey(stage)


def test_a_verdict_under_the_kept_integration_leaves_the_successor_open() -> None:
    """리뷰어의 verdict는 kept 사슬만 닫고 X에도 후계에도 오르지 않는다."""
    stage = WriteStage()
    scene = _scene(stage)
    stage.supersede(scene["target"], scene["successor"], scene[INTEGRATION_ID])

    verdict = stage.plant(
        "리뷰어 매듭", REFLECTION, scene[INTEGRATION_ID], disposition="done"
    )

    survey = stage.ctx.projection().tree_survey(scene[CONCEPT_ID])
    # kept 사슬은 닫혔다 — integration과 그 위의 원인 동작까지.
    integration = survey.of(scene[INTEGRATION_ID])
    assert integration is not None and integration.state == RESOLVED
    assert integration.close_no == verdict and integration.is_open_leaf is False
    cause = survey.of(scene["cause"])
    assert cause is not None and cause.state == RESOLVED and cause.close_no == verdict
    # X는 그대로 물러난 채이고, 후계는 열린 채다(그 아래 옮겨 간 자식도 열린 잎).
    retired = survey.of(scene["target"])
    assert retired is not None and retired.state == SUPERSEDED and retired.close_no is None
    successor = survey.of(scene["successor"])
    assert successor is not None and successor.state == OPEN and successor.close_no is None
    other = survey.of(scene["other"])
    assert other is not None and other.is_open_leaf is True
    assert survey.anomalies() == ()
    _table_equals_survey(stage)


def test_the_map_marks_a_superseded_ancestor_with_its_successor() -> None:
    stage = WriteStage()
    scene = _scene(stage)
    stage.supersede(scene["target"], scene["successor"], scene[INTEGRATION_ID])

    report = TodoMap(stage.ctx).build(
        max_chars=4000, recent_written_nos=(scene[INTEGRATION_ID],)
    )
    entry = next(one for one in report.entries() if one.item_no == scene[INTEGRATION_ID])
    assert entry.ancestor_gists == (
        "기본 세대",
        "컨셉",
        f"설계 X (superseded by {scene['successor']})",
        "원인 동작",
        f"재검토 {IMPLEMENTATION_ID}",
    )
