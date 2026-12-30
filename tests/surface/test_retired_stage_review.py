"""What is left on a retired stage can be handled by the role it is named work of.

The definition here is the product's, and the stores had ``potential_problem`` in use before it, as the stores moved by
the migration have. The design says the open nodes left are the work of the role that writes the stage they go to,
and that moving or superseding them follows the rules there are. The rules judge a move by the node's own stage, and no
role of the product writes the retired stage.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, Iterator, Tuple

import pytest
from stage_definition_stage import lay
from surface_stage import BEHAVIOUR, CONCEPT, IMPLEMENTATION, INTEGRATION, REFLECTION, STRUCTURE, SurfaceStage

from lncontext.body import product_stage_ids as ids
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.retirement import Retirement
from lncontext.body.stage_definition import StageDefinition
from lncontext.interface_text import ROOT_NODE_NO

GONE, CLOSING = "potential_problem", "potential_problem_reflection"
EVERY = ["designer", "implementer", "reviewer"]


def _in_use(definition: StageDefinition) -> StageDefinition:
    """The definition before the retirement — the designer writes the stage."""
    return replace(
        definition,
        stages=tuple(replace(one, retirement=None) for one in definition.stages),
        roles=tuple(
            replace(one, writes=(*one.writes, ids.POTENTIAL_PROBLEM_ID)) if one.role_id == ids.DESIGNER_ID else one
            for one in definition.roles
        ),
    )


@pytest.fixture
def path(tmp_path: Path) -> str:
    return str(tmp_path / "store.sqlite3")


@pytest.fixture
def stage(path: str) -> Iterator[SurfaceStage]:
    built = SurfaceStage(path, initial_definition=_in_use(PRODUCT_DEFINITION))
    try:
        built.write.declare_roles({"role_names": EVERY})
        yield built
    finally:
        built.close()


def _scene(stage: SurfaceStage) -> Tuple[int, int]:
    """(an integration, a node on the stage that is going to be retired)."""
    behaviour = stage.number_of("동작", BEHAVIOUR, stage.number_of("구조", STRUCTURE, stage.number_of("결정", CONCEPT)))
    integration = stage.number_of("시험", INTEGRATION, stage.number_of("구현", IMPLEMENTATION, behaviour))
    return integration, stage.number_of("남은 문제", GONE, ROOT_NODE_NO)


def _move(stage: SurfaceStage, node_no: int, parent_no: int) -> Dict[str, Any]:
    body = stage.read.get_nodes({"node_nos": [node_no]})["result"]["entries"][0]["item"]["body_text"]
    return dict(stage.write.move_leaf_to_other_stage({
        "node_no": node_no, "new_parent_no": parent_no, "new_stage_name": REFLECTION, "expected_body_text": body,
        "reason_text": "갈 stage로 옮긴다",
    }))


def test_nothing_is_moved_onto_reflection_from_a_stage_in_use_either(stage: SurfaceStage) -> None:
    """A reflection is written against its chain's decisions; a move carries no such answer."""
    integration, left = _scene(stage)
    [fault] = _move(stage, left, integration)["rejection"]["faults"]
    assert (fault["code"], fault["tool"]) == ("USE_OTHER_TOOL", "create_draft")
    assert fault["arguments"] == {"stage_name": REFLECTION, "parent_no": integration}


def test_what_is_left_is_named_work_of_the_role_that_writes_where_it_goes(stage: SurfaceStage, path: str) -> None:
    _, left = _scene(stage)
    lay(path, lambda _: PRODUCT_DEFINITION)
    stage.write.declare_roles({"role_names": ["reviewer"]})
    [work] = stage.read.get_waiting_work({})["result"]["retired_work"]
    assert work["goes_to_stage_tag"] == REFLECTION and work["open_nos"] == str(left)


@pytest.mark.parametrize("roles", [["reviewer"], EVERY], ids=["the role it is work of", "every role at once"])
def test_what_is_left_is_rewritten_and_closed_and_the_refusals_say_so(stage: SurfaceStage, path: str, roles: Any) -> None:
    """what still lives is written anew as a reflection, and the old node is closed where it stands."""
    integration, left = _scene(stage)
    lay(path, lambda _: PRODUCT_DEFINITION)
    stage.write.declare_roles({"role_names": roles})
    [fault] = _move(stage, left, integration)["rejection"]["faults"]
    assert (fault["code"], fault["tool"], fault["expected"]) == ("USE_OTHER_TOOL", "create_draft", [REFLECTION])
    assert fault["arguments"] == {"stage_name": CLOSING, "parent_no": left}
    assert "has to be added to the stage definition" not in fault["manual_text"]
    [work] = stage.read.get_waiting_work({})["result"]["retired_work"]
    assert (work["goes_to_stage_tag"], work["closing_stage_tag"]) == (REFLECTION, CLOSING)

    anew = stage.draft("다시 적은 문제", REFLECTION, integration)
    assert anew["ok"], anew
    opened = stage.write.create_draft({"summary_text": "닫음", "body_text": "다시 적었다", **fault["arguments"]})
    closed = stage.write.commit_draft_as_verdict({"draft_no": opened["result"]["draft_no"], "parent_no": left})
    assert closed["ok"], closed
    assert "retired_work" not in stage.read.get_waiting_work({})["result"]


def test_a_retirement_of_the_product_points_at_no_node_of_another_store(tmp_path: Path) -> None:
    stage = SurfaceStage(str(tmp_path / "another.sqlite3"))
    try:
        stage.write.declare_roles({"role_names": EVERY})
        answer = stage.write.create_draft({
            "summary_text": "요지", "body_text": "본문", "stage_name": GONE, "parent_no": ROOT_NODE_NO,
        })
        [fault] = answer["rejection"]["faults"]
        named = fault.get("decision_no") or None
        found = None if named is None else stage.read.get_nodes({"node_nos": [named]})["result"]["entries"][0]["kind_tag"]
        assert found in (None, "current"), f"the refusal names decision {named}, which is {found} here"
    finally:
        stage.close()


def _with_the_closing_retired(definition: StageDefinition) -> StageDefinition:
    return replace(definition, stages=tuple(
        replace(one, retirement=Retirement(None, None))
        if one.stage_id in (ids.POTENTIAL_PROBLEM_ID, ids.POTENTIAL_PROBLEM_REFLECTION_ID) else one
        for one in definition.stages
    ))


def _closing_draft(stage: SurfaceStage, parent_no: int) -> Dict[str, Any]:
    return dict(stage.write.create_draft({
        "summary_text": "닫음", "body_text": "닫는 글", "stage_name": CLOSING, "parent_no": parent_no,
    }))


def _closed_scene(stage: SurfaceStage, path: str) -> int:
    _, left = _scene(stage)
    lay(path, _with_the_closing_retired)
    opened = _closing_draft(stage, left)
    assert opened["ok"], opened
    closed = stage.write.commit_draft_as_verdict({"draft_no": opened["result"]["draft_no"], "parent_no": left})
    assert closed["ok"], closed
    return left


def test_a_retired_closing_closes_an_open_node_of_its_retired_chain(stage: SurfaceStage, path: str) -> None:
    left = _closed_scene(stage, path)
    assert stage.read.get_waiting_work({})["result"].get("retired_work") is None
    assert stage.read.get_nodes({"node_nos": [left]})["result"]["entries"][0]["kind_tag"] == "current"


def test_a_retired_closing_is_not_written_under_a_closed_node(stage: SurfaceStage, path: str) -> None:
    left = _closed_scene(stage, path)
    again = _closing_draft(stage, left)
    assert again["ok"] is False, again


@pytest.mark.parametrize("door", ["move_leaf", "move_subtree", "supersede", "split"])
def test_every_door_that_rearranges_names_the_closing_and_changes_nothing(stage: SurfaceStage, path: str, door: str) -> None:
    """moving, dividing and superseding a node of a retired stage no role writes get one answer."""
    _, left = _scene(stage)
    other = stage.number_of("다른 남은 문제", GONE, ROOT_NODE_NO)
    body = stage.body_of(left)
    before = stage.read.get_subtree({"subtree_root_no": 0})["result"]["rows"]
    lay(path, lambda _: PRODUCT_DEFINITION)
    stage.write.declare_roles({"role_names": EVERY})
    doors = {
        "move_leaf": lambda: stage.write.move_leaf_to_other_stage({
            "node_no": left, "new_parent_no": 0, "new_stage_name": "idea", "expected_body_text": body, "reason_text": "옮긴다",
        }),
        "move_subtree": lambda: stage.write.move_subtree_if_none_resolved({
            "node_no": left, "new_parent_no": other, "expected_body_text": body, "reason_text": "옮긴다",
        }),
        "supersede": lambda: stage.write.supersede_node_by_newer_leaf({
            "node_no": left, "leaf_no": other, "reason_no": other,
            "target_expected_body_text": body, "successor_expected_body_text": stage.body_of(other),
        }),
        "split": lambda: stage.write.split_node_by_chunks({
            "node_no": left, "expected_body_text": body,
            "successor_summary_text": "앞", "successor_addition_text": "앞이다.", "successor_chunk_texts": [body],
            "sibling_summary_text": "뒤", "sibling_addition_text": "뒤다.", "sibling_chunk_texts": [body],
        }),
    }
    answer = doors[door]()
    [fault] = answer["rejection"]["faults"]
    assert (fault["code"], fault["tool"], fault["expected"]) == ("USE_OTHER_TOOL", "create_draft", [REFLECTION]), answer
    assert fault["arguments"] == {"stage_name": CLOSING, "parent_no": left}
    assert stage.read.get_subtree({"subtree_root_no": 0})["result"]["rows"] == before


def test_a_role_that_writes_the_retired_stage_moves_what_is_on_it(stage: SurfaceStage, path: str) -> None:
    """the answer above is for a stage no role writes; with a role that writes it the rules there are hold."""
    _, left = _scene(stage)
    body = stage.body_of(left)
    lay(path, lambda definition: replace(definition, stages=tuple(
        replace(one, retirement=Retirement(None, ids.REFLECTION_ID)) if one.stage_id == ids.POTENTIAL_PROBLEM_ID else one
        for one in definition.stages
    )))
    stage.write.declare_roles({"role_names": ["designer"]})
    moved = stage.write.move_leaf_to_other_stage({
        "node_no": left, "new_parent_no": 0, "new_stage_name": "idea", "expected_body_text": body, "reason_text": "옮긴다",
    })
    assert moved["ok"], moved
    assert stage.read.get_nodes({"node_nos": [left]})["result"]["entries"][0]["item"]["stage_tag"] == "idea"
