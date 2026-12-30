"""TODO 지도와 역할 — 행은 작업 축의 열린 잎이고 선언한 역할의 TODO stage 가 거른다.

과녁:

- 역할이 없으면 작업 축 stage 전부가 행이다(기점 있는 판과 없는 판이 같다). 구분 없는 chain 의 잎은 계수다.
- 역할이 있으면 그 TODO stage 의 잎만 행이고, 밖의 것은 수로도 싣지 않는다.
- 역할의 TODO stage 에 든 idea 는 행이다.
- 행마다 ``next_stage_tags``, 경계에 ``role_names``(미선언이면 ``None``).
"""

from __future__ import annotations

from typing import Tuple

from write_stage import (
    BEHAVIOUR,
    CONCEPT,
    IMPLEMENTATION,
    INTEGRATION,
    REFLECTION,
    STRUCTURE,
    WriteStage,
)

from lncontext.body import product_stage_ids as ids
from lncontext.body.product_stage_ids import (
    BEHAVIOUR_ID,
    CONCEPT_ID,
    IDEA_ID,
    IDEA_REFLECTION_ID,
    IMPLEMENTATION_ID,
    INTEGRATION_ID,
    REFLECTION_ID,
    STRUCTURE_ID,
)
from lncontext.body.role_table import RoleId, RoleSet
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.stage_id import StageId
from lncontext.body.todo_map import TodoMap
from lncontext.body.todo_report import TodoReport

WIDE = 10_000


def _rows(report: TodoReport) -> Tuple[int, ...]:
    return tuple(entry.item_no for entry in report.entries())


def _tree(stage: WriteStage) -> dict:
    """열린 잎이 층마다 하나씩 서는 나무 — concept·behaviour·integration·verdict 없는 reflection."""
    concept = stage.plant("빈 컨셉", CONCEPT)
    other = stage.plant("다른 컨셉", CONCEPT)
    structure = stage.plant("구조", STRUCTURE, other)
    behaviour = stage.plant("동작", BEHAVIOUR, structure)
    third = stage.plant("셋째 컨셉", CONCEPT)
    s3 = stage.plant("구조 셋", STRUCTURE, third)
    b3 = stage.plant("동작 셋", BEHAVIOUR, s3)
    i3 = stage.plant("구현 셋", IMPLEMENTATION, b3)
    integration = stage.plant("통합 셋", INTEGRATION, i3)
    fourth = stage.plant("넷째 컨셉", CONCEPT)
    s4 = stage.plant("구조 넷", STRUCTURE, fourth)
    b4 = stage.plant("동작 넷", BEHAVIOUR, s4)
    i4 = stage.plant("구현 넷", IMPLEMENTATION, b4)
    g4 = stage.plant("통합 넷", INTEGRATION, i4)
    reflection = stage.plant("반성 넷", REFLECTION, g4)
    return {
        CONCEPT_ID: concept, BEHAVIOUR_ID: behaviour,
        INTEGRATION_ID: integration, REFLECTION_ID: reflection,
    }


def _roles(stage: WriteStage, *role_ids: str) -> RoleSet:
    return stage.ctx.process_definition().roles().role_set(role_ids)


def test_without_a_role_every_work_stage_is_a_row() -> None:
    stage = WriteStage()
    leaves = _tree(stage)
    stage.plant("아이디어", IDEA_ID)
    for origin in (None, stage.generation()):
        report = TodoMap(stage.ctx).build(max_chars=WIDE, origin=origin)
        assert set(_rows(report)) == set(leaves.values())
        assert report.boundary()["role_names"] is None
        assert report.boundary()["extras"]["on_other_chains"] == 1


def test_a_role_keeps_its_todo_stages_and_counts_nothing_else() -> None:
    stage = WriteStage()
    leaves = _tree(stage)
    stage.plant("아이디어", IDEA_ID)
    for origin in (None, stage.generation()):
        developer = TodoMap(stage.ctx).build(
            max_chars=WIDE, origin=origin, roles=_roles(stage, ids.IMPLEMENTER_ID)
        )
        assert _rows(developer) == (leaves[BEHAVIOUR_ID],)
        assert developer.boundary()["role_names"] == [ids.IMPLEMENTER_ID]
        assert "extras" not in developer.boundary()
        assert "roles implementer: only open leaves on their todo stages are rows (behaviour, implementation)" in (
            developer.boundary_statement()
        )
        reviewer = TodoMap(stage.ctx).build(
            max_chars=WIDE, origin=origin, roles=_roles(stage, ids.REVIEWER_ID)
        )
        assert _rows(reviewer) == (leaves[INTEGRATION_ID],)


def test_the_designer_also_receives_open_reflections_and_no_idea() -> None:
    stage = WriteStage()
    leaves = _tree(stage)
    idea = stage.plant("아이디어", IDEA_ID)
    for origin in (ROOT_ITEM_NO, None):
        report = TodoMap(stage.ctx).build(max_chars=WIDE, origin=origin, roles=_roles(stage, ids.DESIGNER_ID))
        assert set(_rows(report)) == {leaves[CONCEPT_ID], leaves[REFLECTION_ID]}
        assert idea not in _rows(report)


def test_an_idea_is_a_row_for_a_role_that_has_it_as_its_todo() -> None:
    stage = WriteStage()
    _tree(stage)
    idea = stage.plant("아이디어", IDEA_ID)
    curator = RoleSet((RoleId("role_curator000"),), (), (), (StageId(IDEA_ID),))
    for origin in (ROOT_ITEM_NO, None):
        report = TodoMap(stage.ctx).build(max_chars=WIDE, origin=origin, roles=curator)
        assert _rows(report) == (idea,)
        assert report.entries()[0].next_stage_tags == (IDEA_ID, IDEA_REFLECTION_ID)


def test_each_row_names_the_stages_that_come_next() -> None:
    stage = WriteStage()
    leaves = _tree(stage)
    report = TodoMap(stage.ctx).build(max_chars=WIDE, origin=stage.generation())
    following = {entry.item_no: entry.next_stage_tags for entry in report.entries()}
    assert following[leaves[CONCEPT_ID]] == (STRUCTURE_ID, CONCEPT_ID)
    assert following[leaves[BEHAVIOUR_ID]] == (IMPLEMENTATION_ID,)
    assert following[leaves[INTEGRATION_ID]] == (REFLECTION_ID,)
    assert following[leaves[REFLECTION_ID]] == ()

    recent = TodoMap(stage.ctx).build(max_chars=WIDE, recent_written_nos=(leaves[BEHAVIOUR_ID],))
    assert recent.entries()[0].next_stage_tags == (IMPLEMENTATION_ID,)
