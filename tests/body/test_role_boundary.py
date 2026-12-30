"""역할 표, stage 작업과 역할 경계 판정 — 순수 모듈들.

과녁:

- stage 작업 — 이전·다음 단계, 작업 축·창고 판별, 작업 축 첫 stage. 이름이 아니라 표가 답한다.
- 역할 표 — 여러 역할의 합, 쓰는 stage 는 대면에 듦, 사라진 역할은 빠짐, 쓰는 역할과 순서를 정하는 역할, 쓰는 역할이
  없는 stage.
- 경계 판정 — 미선언은 거절 · 쓰는 stage 안은 허용(verdict 는 그 chain 의 닫음을 쓰는 역할만) · 재현은 선언한 누구에게나
  허용 · 그 밖은 강도와 상관없이 거절.
- 선언 변경 — 빈 칸은 그대로 서고 같은 묶음은 무변경, 다른 묶음은 강도대로.
"""

from __future__ import annotations

import pytest

from lncontext.body import product_stage_ids as ids
from lncontext.body.product_stage_ids import (
    BEHAVIOUR_ID,
    CONCEPT_ID,
    GENERATION_ID,
    IDEA_ID,
    IDEA_REFLECTION_ID,
    IMPLEMENTATION_ID,
    INTEGRATION_ID,
    POTENTIAL_PROBLEM_ID,
    POTENTIAL_PROBLEM_REFLECTION_ID,
    PROBE_ID,
    PROBE_REFLECTION_ID,
    PROJECT_ID,
    REFLECTION_ID,
    STRUCTURE_ID,
)
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.product_stages import product_process_definition
from lncontext.body.role_boundary import (
    ALLOW,
    BASIS_VERDICT_OUTSIDE,
    BOUNDARY_REFUSE,
    BOUNDARY_WARN,
    BoundaryDecision,
    CHANGE_CHANGED,
    CHANGE_REFUSED,
    CHANGE_SET,
    CHANGE_UNCHANGED,
    REFUSE,
    judge,
    judge_change,
)
from lncontext.body.role_table import UNDECLARED, RoleId, RoleRecord, RoleSet, RoleTable
from lncontext.body.stage_id import StageId
from lncontext.body.stage_work import StageWork

PROCESS = product_process_definition()
WORK, TABLE = StageWork(PROCESS), PROCESS.roles()


# ------------------------------------------------------------ stage 작업


def test_the_default_chain_splits_into_work_and_storehouse() -> None:
    assert WORK.work_stages() == (
        CONCEPT_ID, STRUCTURE_ID, BEHAVIOUR_ID, IMPLEMENTATION_ID, INTEGRATION_ID, REFLECTION_ID,
    )
    # 구분 없는 chain 의 stage 는 제 닫음까지 작업 축이 아니다.
    assert WORK.storehouse_stages() == (
        IDEA_ID, IDEA_REFLECTION_ID, PROBE_ID, PROBE_REFLECTION_ID, POTENTIAL_PROBLEM_ID, POTENTIAL_PROBLEM_REFLECTION_ID,
        ids.NOUN_ID, ids.NOUN_REFLECTION_ID,
    )
    assert WORK.first_work_stage() == CONCEPT_ID
    assert WORK.terminal_stages() == (REFLECTION_ID,)
    assert WORK.before_terminal_stages() == (INTEGRATION_ID,)


def test_previous_and_next_stages_come_from_the_table() -> None:
    assert WORK.previous_stages(IMPLEMENTATION_ID) == (BEHAVIOUR_ID,)
    assert WORK.previous_stages(CONCEPT_ID) == (GENERATION_ID, CONCEPT_ID)
    assert WORK.next_stages(CONCEPT_ID) == (STRUCTURE_ID, CONCEPT_ID)
    assert WORK.next_stages(REFLECTION_ID) == ()
    # 창고 아래에는 작업 축 stage 가 서지 않는다.
    assert WORK.next_stages(IDEA_ID) == ()
    assert WORK.previous_stages("unknown") == ()


def test_an_injected_linear_domain_answers_by_the_same_computation() -> None:
    linear = StageWork(ProcessDefinition(
        ["root", "volume", "chapter", "draft", "review"], None,
        disposition_tags=("review",),
    ))
    assert linear.work_stages() == ("chapter", "draft", "review")
    assert linear.first_work_stage() == "chapter"
    assert linear.terminal_stages() == ("review",)
    assert linear.before_terminal_stages() == ("draft",)
    assert linear.storehouse_stages() == ()


# ------------------------------------------------------------ 역할 표


def test_the_sum_of_roles_is_the_union_in_the_definition_s_order() -> None:
    both = TABLE.role_set([ids.REVIEWER_ID, ids.IMPLEMENTER_ID])
    assert both.role_ids == (ids.IMPLEMENTER_ID, ids.REVIEWER_ID)
    assert both.writes == (
        IDEA_REFLECTION_ID, PROBE_REFLECTION_ID, POTENTIAL_PROBLEM_REFLECTION_ID, IMPLEMENTATION_ID, INTEGRATION_ID,
        REFLECTION_ID, ids.NOUN_REFLECTION_ID,
    )
    assert both.todo == (BEHAVIOUR_ID, IMPLEMENTATION_ID, INTEGRATION_ID)
    assert both.orders_work is False
    assert TABLE.role_set([ids.DESIGNER_ID, ids.REVIEWER_ID]).orders_work is True


def test_a_written_stage_is_confronted_even_when_the_role_does_not_list_it() -> None:
    table = RoleTable((RoleRecord("role_writer0000", "writer", (IDEA_ID,), (CONCEPT_ID,), ()),), (IDEA_ID, CONCEPT_ID))
    assert table.role_set(["role_writer0000"]).confronts == (IDEA_ID, CONCEPT_ID)


def test_a_role_that_is_not_in_the_table_is_dropped_and_nothing_left_is_undeclared() -> None:
    assert TABLE.canonical(["role_gone000000", ids.REVIEWER_ID]) == (ids.REVIEWER_ID,)
    gone = TABLE.role_set(["role_gone000000"])
    assert gone == UNDECLARED and not gone.is_declared()
    assert TABLE.role_set(["role_gone000000", ids.REVIEWER_ID]).role_ids == (ids.REVIEWER_ID,)


def test_who_writes_a_stage_and_who_orders_work() -> None:
    for stage in (GENERATION_ID, CONCEPT_ID, STRUCTURE_ID, BEHAVIOUR_ID, IDEA_ID, PROBE_ID):
        assert TABLE.writers_of(stage) == (ids.DESIGNER_ID,)
    for stage in (IMPLEMENTATION_ID, INTEGRATION_ID):
        assert TABLE.writers_of(stage) == (ids.IMPLEMENTER_ID,)
    assert TABLE.writers_of(REFLECTION_ID) == (ids.REVIEWER_ID,)
    assert TABLE.writers_of(IDEA_REFLECTION_ID) == (ids.DESIGNER_ID, ids.REVIEWER_ID)
    # 물러난 stage 에는 쓰는 역할이 없다.
    assert TABLE.writers_of(POTENTIAL_PROBLEM_ID) == () and TABLE.writers_of("nope") == ()
    assert TABLE.orderers() == (ids.DESIGNER_ID,)
    assert TABLE.unwritten(PROCESS.chain_order()[1:]) == (POTENTIAL_PROBLEM_ID,)


def test_the_product_s_roles_keep_the_idea_a_matter_of_comparison_not_of_work() -> None:
    by_name = {one.name: one for one in TABLE.each()}
    assert IDEA_ID in by_name["designer"].confronts and IDEA_ID not in by_name["designer"].todo
    assert IDEA_ID not in by_name["implementer"].confronts and IDEA_ID not in by_name["reviewer"].confronts


# ------------------------------------------------------------ 경계 판정


@pytest.mark.parametrize(
    "roles, stage, parent, verdict, expected",
    [
        # 선언하지 않은 호출자는 어느 역할도 수행하지 않는다 — 재현 integration 도.
        ((), CONCEPT_ID, GENERATION_ID, False, REFUSE),
        ((), INTEGRATION_ID, IMPLEMENTATION_ID, False, REFUSE),
        ((ids.IMPLEMENTER_ID,), IMPLEMENTATION_ID, BEHAVIOUR_ID, False, ALLOW),
        ((ids.IMPLEMENTER_ID,), CONCEPT_ID, GENERATION_ID, False, REFUSE),
        ((ids.IMPLEMENTER_ID,), BEHAVIOUR_ID, STRUCTURE_ID, False, REFUSE),
        # 위로 올리는 길은 재현 integration 하나다.
        ((ids.REVIEWER_ID,), INTEGRATION_ID, IMPLEMENTATION_ID, False, ALLOW),
        ((ids.DESIGNER_ID,), INTEGRATION_ID, IMPLEMENTATION_ID, False, ALLOW),
        # reflection 은 그것을 쓰는 역할만 쓴다 — verdict 없어도.
        ((ids.IMPLEMENTER_ID,), REFLECTION_ID, INTEGRATION_ID, False, REFUSE),
        ((ids.IMPLEMENTER_ID,), REFLECTION_ID, INTEGRATION_ID, True, REFUSE),
        ((ids.REVIEWER_ID,), REFLECTION_ID, INTEGRATION_ID, False, ALLOW),
        ((ids.REVIEWER_ID,), REFLECTION_ID, INTEGRATION_ID, True, ALLOW),
        ((ids.DESIGNER_ID,), REFLECTION_ID, INTEGRATION_ID, True, REFUSE),
        ((ids.DESIGNER_ID,), GENERATION_ID, PROJECT_ID, False, ALLOW),
        ((ids.REVIEWER_ID,), GENERATION_ID, PROJECT_ID, False, REFUSE),
        # 구분 없는 chain — 쓰는 stage 의 목록이 말한다.
        ((ids.DESIGNER_ID,), IDEA_ID, PROJECT_ID, False, ALLOW),
        ((ids.DESIGNER_ID,), PROBE_ID, PROBE_ID, False, ALLOW),
        ((ids.IMPLEMENTER_ID,), IDEA_ID, PROJECT_ID, False, REFUSE),
        ((ids.REVIEWER_ID,), IDEA_ID, PROJECT_ID, False, REFUSE),
        ((ids.REVIEWER_ID,), IDEA_REFLECTION_ID, IDEA_ID, True, ALLOW),
        ((ids.DESIGNER_ID,), IDEA_REFLECTION_ID, IDEA_ID, True, ALLOW),
        ((ids.IMPLEMENTER_ID, ids.REVIEWER_ID), REFLECTION_ID, INTEGRATION_ID, True, ALLOW),
    ],
)
def test_the_boundary(roles, stage, parent, verdict, expected) -> None:
    assert judge(PROCESS, TABLE.role_set(roles), stage, parent, verdict, reproduces=True).kind == expected


def test_a_verdict_needs_the_closing_of_that_chain() -> None:
    """다른 chain 의 닫음을 쓰는 역할은 이 chain 의 verdict 를 달지 못한다."""
    half = RoleSet((RoleId("role_half000000"),), (StageId(INTEGRATION_ID), StageId(IDEA_REFLECTION_ID)))
    assert judge(PROCESS, half, INTEGRATION_ID, IMPLEMENTATION_ID, True, reproduces=False) == BoundaryDecision(
        REFUSE, BASIS_VERDICT_OUTSIDE,
    )
    assert judge(PROCESS, half, IDEA_REFLECTION_ID, IDEA_ID, True, reproduces=False).kind == ALLOW


def test_an_unknown_boundary_is_loud() -> None:
    with pytest.raises(ValueError):
        judge_change((ids.DESIGNER_ID,), (ids.REVIEWER_ID,), "maybe")


# ------------------------------------------------------------ 선언 변경


def test_the_change_rules() -> None:
    one, other = (ids.DESIGNER_ID,), (ids.REVIEWER_ID,)
    assert judge_change((), (), BOUNDARY_REFUSE) == CHANGE_UNCHANGED
    assert judge_change((), one, BOUNDARY_REFUSE) == CHANGE_SET
    assert judge_change(one, one, BOUNDARY_REFUSE) == CHANGE_UNCHANGED
    assert judge_change(one, other, BOUNDARY_WARN) == CHANGE_CHANGED
    assert judge_change(one, (), BOUNDARY_WARN) == CHANGE_CHANGED
    assert judge_change(one, other, BOUNDARY_REFUSE) == CHANGE_REFUSED
    assert judge_change(one, (*one, *other), BOUNDARY_REFUSE) == CHANGE_REFUSED


@pytest.mark.parametrize("role", [ids.DESIGNER_ID, ids.REVIEWER_ID])
def test_the_way_up_is_open_only_to_a_new_reproduction(role) -> None:
    """남의 integration 을 바꾸는 일에는 면제가 없다 — 새 재현에만 선다."""
    held = TABLE.role_set([role])
    assert judge(PROCESS, held, INTEGRATION_ID, IMPLEMENTATION_ID, False, reproduces=True).kind == ALLOW
    assert judge(PROCESS, held, INTEGRATION_ID, IMPLEMENTATION_ID, False, reproduces=False).kind == REFUSE
    both = TABLE.role_set([role, ids.IMPLEMENTER_ID])
    assert judge(PROCESS, both, INTEGRATION_ID, IMPLEMENTATION_ID, False, reproduces=False).kind == ALLOW
