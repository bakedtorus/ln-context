"""같은 stage 자식 상한의 판정 — 잎 함수 하나를 명시 인자로 민다."""

from __future__ import annotations

from typing import Any, Dict

from lncontext.body.product_stage_ids import (
    BEHAVIOUR_ID,
    CONCEPT_ID,
    GENERATION_ID,
    IDEA_ID,
    INTEGRATION_ID,
    PROBE_ID,
    REFLECTION_ID,
    STRUCTURE_ID,
)
from lncontext.body.child_cap import SAME_STAGE_CHILDREN_MAX, child_cap_refusal
from lncontext.interface_text import (
    REASON_CHILDREN_AT_CAP,
    REFUSAL_COMMIT_FIRST,
    REFUSAL_FIX_ARGUMENT,
)

EXEMPT = {INTEGRATION_ID, REFLECTION_ID, IDEA_ID, PROBE_ID, GENERATION_ID}


def _args(**overrides: Any) -> Dict[str, Any]:
    args: Dict[str, Any] = {
        "stage_tag": BEHAVIOUR_ID,
        "parent_no": 30,
        "parent_stage_tag": STRUCTURE_ID,
        "grandparent_no": 20,
        "same_stage_child_nos": tuple(range(31, 31 + SAME_STAGE_CHILDREN_MAX - 1)),
        "generation_concept_nos": (),
        "exempt_stage_tags": EXEMPT,
        "generation_stage_tags": {GENERATION_ID},
        "argument_name": "parent_no",
    }
    args.update(overrides)
    return args


def test_seven_children_pass() -> None:
    assert child_cap_refusal(**_args()) is None


def test_eight_children_point_at_splitting_the_parent_first() -> None:
    """형제 자리(requirements) 대신 과다한 부모를 가르는 문을 가리킨다."""
    children = tuple(range(31, 39))
    refusal = child_cap_refusal(**_args(same_stage_child_nos=children))

    assert refusal is not None
    assert refusal.code == REFUSAL_COMMIT_FIRST
    assert refusal.values == {
        "argument_name": "parent_no",
        "reason_tag": REASON_CHILDREN_AT_CAP,
        "node_no": 30,
        "child_nos": list(children),
        "next_tool": "split_node_by_chunks",
    }


def test_exempt_stages_are_never_capped() -> None:
    many = tuple(range(100, 120))
    for tag in (INTEGRATION_ID, REFLECTION_ID, IDEA_ID):
        assert child_cap_refusal(**_args(stage_tag=tag, same_stage_child_nos=many)) is None


def test_a_full_generation_points_at_its_concepts() -> None:
    concepts = tuple(range(11, 19))
    refusal = child_cap_refusal(
        **_args(
            stage_tag=CONCEPT_ID,
            parent_no=10,
            parent_stage_tag=GENERATION_ID,
            grandparent_no=0,
            same_stage_child_nos=concepts,
            generation_concept_nos=concepts,
        )
    )

    assert refusal is not None
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert refusal.values["reason_tag"] == REASON_CHILDREN_AT_CAP
    assert refusal.values["actual"] == 8
    assert refusal.values["expected"] == {"max": 8, "parent_nos": list(concepts)}


def test_the_argument_name_is_the_door_s() -> None:
    refusal = child_cap_refusal(
        **_args(same_stage_child_nos=tuple(range(31, 39)), argument_name="new_parent_no")
    )
    assert refusal is not None
    assert refusal.values["argument_name"] == "new_parent_no"
