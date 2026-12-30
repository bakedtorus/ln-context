"""설계자의 stage 는 정의가 선언한 역할에서 계산한다."""

from __future__ import annotations

from dataclasses import replace
from typing import Sequence, Tuple

import pytest

from lncontext.body import product_stage_ids as ids
from lncontext.body.definition_templates import template_of
from lncontext.body.designer_stages import designer_stages
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.role_table import RoleRecord
from lncontext.body.stage_definition import StageDefinition


def _names(definition: StageDefinition) -> Tuple[str, ...]:
    names = definition.names_by_stage_id()
    return tuple(names[one] for one in designer_stages(definition.process_definition()))


def _with_roles(*roles: RoleRecord) -> StageDefinition:
    return replace(PRODUCT_DEFINITION, roles=tuple(roles))


def _role(which: str, writes: Sequence[str], orders_work: bool = False) -> RoleRecord:
    return RoleRecord(which, f"role {which[-4:]}", writes=tuple(writes), confronts=(), todo=(), orders_work=orders_work)


@pytest.mark.parametrize("template, stages", [
    ("software_design", ("concept", "structure", "behaviour")),
    ("project", ("goal", "plan")),
    ("research", ("question", "method")),
])
def test_the_designer_s_stages_of_each_template(template: str, stages: Tuple[str, ...]) -> None:
    assert _names(template_of(template).definition) == stages


def test_the_division_the_storehouse_the_proof_and_the_closing_are_not_the_designer_s() -> None:
    everything = PRODUCT_DEFINITION.stage_ids()[1:]
    one = _with_roles(_role(ids.DESIGNER_ID, everything, orders_work=True))
    assert _names(one) == ("concept", "structure", "behaviour", "implementation")


def test_a_stage_another_role_writes_too_is_not_the_designer_s() -> None:
    shared = _with_roles(
        _role(ids.DESIGNER_ID, (ids.CONCEPT_ID, ids.STRUCTURE_ID, ids.BEHAVIOUR_ID), orders_work=True),
        _role(ids.IMPLEMENTER_ID, (ids.BEHAVIOUR_ID, ids.IMPLEMENTATION_ID)),
    )
    assert _names(shared) == ("concept", "structure")


def test_two_roles_that_both_order_the_work_are_both_designers() -> None:
    both = _with_roles(
        _role(ids.DESIGNER_ID, (ids.CONCEPT_ID, ids.STRUCTURE_ID), orders_work=True),
        _role(ids.IMPLEMENTER_ID, (ids.STRUCTURE_ID, ids.BEHAVIOUR_ID), orders_work=True),
    )
    assert _names(both) == ("concept", "structure", "behaviour")


def test_a_stage_no_role_writes_is_not_the_designer_s() -> None:
    assert _names(_with_roles(_role(ids.DESIGNER_ID, (ids.CONCEPT_ID,), orders_work=True))) == ("concept",)


def test_a_definition_where_no_role_orders_the_work_has_none() -> None:
    plain = _with_roles(*(replace(one, orders_work=False) for one in PRODUCT_DEFINITION.roles))
    assert _names(plain) == ()
    assert _names(replace(PRODUCT_DEFINITION, roles=())) == ()
