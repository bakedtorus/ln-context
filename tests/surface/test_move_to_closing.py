"""A leaf that becomes an open reflection says which decision it is about (the case).

The design ask an open reflection's commit for its relevance to a decision. A leaf moved onto
the reflection stage becomes an open reflection as well.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator

import pytest
from surface_stage import BEHAVIOUR, CONCEPT, IMPLEMENTATION, INTEGRATION, REFLECTION, STOREHOUSE, STRUCTURE, SurfaceStage

from lncontext.interface_text import ROOT_NODE_NO


@pytest.fixture
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _integration(stage: SurfaceStage) -> int:
    behaviour = stage.number_of("동작", BEHAVIOUR, stage.number_of("구조", STRUCTURE, stage.number_of("결정", CONCEPT)))
    return int(stage.number_of("시험", INTEGRATION, stage.number_of("구현", IMPLEMENTATION, behaviour)))


def test_an_open_reflection_is_not_committed_without_its_relevance(stage: SurfaceStage) -> None:
    integration = _integration(stage)
    opened = stage.assembly.write().create_draft({
        "summary_text": "문제", "body_text": "문제의 본문", "stage_name": REFLECTION, "parent_no": integration,
    })["result"]
    fits = {str(no).rstrip("ovfclt"): "fits" for no in opened["similarity_report"].get("decision_fit_nos", [])}
    answer = stage.assembly.write().commit_draft({
        "draft_no": opened["draft_no"], "parent_no": integration, "decision_fit_by_no": fits,
    })
    assert answer["ok"] is False
    assert "decision_relevance_tag" in [one.get("argument_name") for one in answer["rejection"]["faults"]], answer


def test_a_leaf_is_not_moved_onto_reflection_without_its_relevance(stage: SurfaceStage) -> None:
    integration = _integration(stage)
    leaf = stage.number_of("남은 문제", STOREHOUSE, ROOT_NODE_NO)
    moved: Dict[str, Any] = stage.write.move_leaf_to_other_stage({
        "node_no": leaf, "new_parent_no": integration, "new_stage_name": REFLECTION, "reason_text": "옮긴다",
        "expected_body_text": stage.body_of(leaf),
    })
    assert moved["ok"] is False, moved


def _everything(stage: SurfaceStage) -> Any:
    return stage.read.get_subtree({"subtree_root_no": ROOT_NODE_NO})["result"]["rows"]


def test_the_refusal_names_the_draft_changes_nothing_and_that_draft_opens(stage: SurfaceStage) -> None:
    """what is refused is the move; the same text is written anew by the call the refusal carries."""
    integration = _integration(stage)
    leaf = stage.number_of("남은 문제", STOREHOUSE, ROOT_NODE_NO)
    before = _everything(stage)
    [fault] = stage.write.move_leaf_to_other_stage({
        "node_no": leaf, "new_parent_no": integration, "new_stage_name": REFLECTION, "reason_text": "옮긴다",
        "expected_body_text": stage.body_of(leaf),
    })["rejection"]["faults"]
    assert (fault["code"], fault["tool"]) == ("USE_OTHER_TOOL", "create_draft")
    assert _everything(stage) == before
    anew = stage.write.create_draft({"summary_text": "남은 문제", "body_text": stage.body_of(leaf), **fault["arguments"]})
    assert anew["ok"], anew


def test_a_closing_of_a_chain_without_decisions_still_takes_a_move(stage: SurfaceStage) -> None:
    """such a closing answers to no decision, so nothing is skipped by moving a leaf onto it."""
    above = stage.number_of("생각", STOREHOUSE, ROOT_NODE_NO)
    leaf = stage.number_of("그 생각을 살펴본 글", STOREHOUSE, above)
    moved: Dict[str, Any] = stage.write.move_leaf_to_other_stage({
        "node_no": leaf, "new_parent_no": above, "new_stage_name": f"{STOREHOUSE}_reflection", "reason_text": "닫음이다",
        "expected_body_text": stage.body_of(leaf),
    })
    assert moved["ok"], moved


def test_a_closing_still_changes_its_parent(stage: SurfaceStage) -> None:
    first, second = _integration(stage), _integration(stage)
    leaf = stage.number_of("열린 문제", REFLECTION, first)
    moved: Dict[str, Any] = stage.write.move_leaf_to_other_stage({
        "node_no": leaf, "new_parent_no": second, "new_stage_name": REFLECTION, "reason_text": "자리를 고친다",
        "expected_body_text": stage.body_of(leaf),
    })
    assert moved["ok"], moved
