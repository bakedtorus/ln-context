"""Each commit argument is judged as the tool of the act it does.

* every argument the four commit tools declare stands in :data:`COMMIT_ARGUMENT_ACTS` — a new one cannot pass unjudged;
* the role that may do the act does it through the commit: the designer takes legacy work over, and the designer's
  behaviour takes a reflection over, while the implementer's integration cites it but takes nothing over;
* the refusal names the argument and the designer's set, and leaves the draft open; an empty list is no argument.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator, List

import pytest
from surface_stage import BEHAVIOUR, CONCEPT, INTEGRATION, STRUCTURE, SurfaceStage
from test_commit_arguments import _legacy_scene, _reflection_scene, _tree, _write

from lncontext.interface_text import REASON_FOLLOWUP_STAGE_NOT_ELIGIBLE, TOOL_DECLARE_ROLES
from lncontextservice.surface.commit_argument_acts import (
    ACT_DESIGN,
    ACT_NODE_WRITE,
    COMMIT_ARGUMENT_ACTS,
    TAKEN_OVER_ARGUMENT,
)
from lncontextservice.surface.refusal_manual import case_paragraph
from lncontext.body.write_thresholds import BODY_MAX_CHARS_DEFAULT
from lncontextservice.surface.write_shapes import (
    COMMIT_DRAFT_AS_VERDICT_SHAPE,
    COMMIT_DRAFT_SHAPE,
    draft_text_shapes,
)

DESIGNER = ["designer"]
IMPLEMENTER = ["implementer"]
SHAPES = (
    COMMIT_DRAFT_SHAPE, draft_text_shapes(BODY_MAX_CHARS_DEFAULT).modify_and_commit_draft, COMMIT_DRAFT_AS_VERDICT_SHAPE,
    draft_text_shapes(BODY_MAX_CHARS_DEFAULT).modify_and_commit_draft_as_verdict,
)


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "store.sqlite3"))
    try:
        built.write.declare_roles({"role_names": [*DESIGNER, *IMPLEMENTER, "reviewer"]})
        yield built
    finally:
        built.close()


def _concept_above(stage: SurfaceStage, node_no: int) -> int:
    """The concept the chain of *node_no* stands under."""
    for _ in range(100):
        item = stage.read.get_nodes({"node_nos": [node_no]})["result"]["entries"][0]["item"]
        if item["stage_tag"] == CONCEPT:
            return int(node_no)
        node_no = item["current_parent_no"]
    raise AssertionError("no concept in 100 steps up the chain")


def test_every_commit_argument_is_classified() -> None:
    declared = {field.name for shape in SHAPES for field in shape.fields()}
    assert declared == set(COMMIT_ARGUMENT_ACTS), "name the act of a new commit argument in COMMIT_ARGUMENT_ACTS"
    assert {name for name, act in COMMIT_ARGUMENT_ACTS.items() if act == ACT_DESIGN} == {TAKEN_OVER_ARGUMENT}
    assert {name for name, act in COMMIT_ARGUMENT_ACTS.items() if act == ACT_NODE_WRITE} == {
        "followed_up_reflection_nos", "replacement_reason_no", "covers_parent_tag",
        "remaining_sibling_nos",
    }


def test_the_designer_takes_legacy_work_over_through_the_commit(stage: SurfaceStage) -> None:
    behaviour, _, old_concept = _legacy_scene(stage)
    stage.write.declare_roles({"role_names": DESIGNER})
    answer = _write(stage, CONCEPT, _concept_above(stage, behaviour), old_concept, taken_over_nos=[old_concept])
    assert answer["ok"] and answer["result"]["taken_over_nos"] == [old_concept], answer


def test_the_designers_behaviour_takes_a_reflection_over(stage: SurfaceStage) -> None:
    implementation, _, reflection = _reflection_scene(stage)
    structure = stage.number_of("고칠 구조", STRUCTURE, _concept_above(stage, implementation))
    stage.write.declare_roles({"role_names": DESIGNER})
    answer = _write(stage, BEHAVIOUR, structure, reflection, followed_up_reflection_nos=[reflection])
    assert answer["ok"] and answer["result"]["followed_up_reflection_nos"] == [reflection], answer


def test_the_implementers_integration_cites_a_reflection_and_takes_none_over(stage: SurfaceStage) -> None:
    """only a design stage or a reflection with a verdict takes a reflection's conclusion over."""
    implementation, _, reflection = _reflection_scene(stage)
    stage.write.declare_roles({"role_names": IMPLEMENTER})
    before = _tree(stage)
    answer = _write(stage, INTEGRATION, implementation, reflection, followed_up_reflection_nos=[reflection])
    [fault] = answer["rejection"]["faults"]
    assert (fault["argument_name"], fault["reason_tag"], fault["actual"]) == (
        "followed_up_reflection_nos", REASON_FOLLOWUP_STAGE_NOT_ELIGIBLE, INTEGRATION)
    assert _tree(stage) == before
    assert _write(stage, INTEGRATION, implementation, reflection)["ok"], "the plain citation stands"


@pytest.mark.parametrize("role", [IMPLEMENTER, ["reviewer"]])
def test_the_refusal_names_the_argument_and_keeps_the_draft(stage: SurfaceStage, role: List[str]) -> None:
    _, implementation, old_concept = _legacy_scene(stage)
    stage.write.declare_roles({"role_names": role})
    drafted = stage.draft("쓰는 글", INTEGRATION, implementation)
    commit = {"draft_no": drafted["result"]["draft_no"], "parent_no": implementation, "cited_nos": [old_concept]}
    before = _tree(stage)
    answer = stage.write.commit_draft({**commit, "taken_over_nos": [old_concept]})
    [fault] = answer["rejection"]["faults"]
    assert (fault["argument_name"], fault["expected"], fault["next_tool"]) == (
        TAKEN_OVER_ARGUMENT, DESIGNER, TOOL_DECLARE_ROLES)
    assert fault["manual_text"] == case_paragraph("role_order_outside")
    assert _tree(stage) == before
    assert stage.write.commit_draft({**commit, "taken_over_nos": [], "followed_up_reflection_nos": []})["ok"]
