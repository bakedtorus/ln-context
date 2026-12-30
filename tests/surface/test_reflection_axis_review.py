"""A reflection's body never goes out without what it stands on, and what went out counts.

The design names the invariant «no closing body without its axis in any answer» and a gate over every door that
gives a body. The gate built calls the reading doors once each, at their full size. The design says an axis whose
same revision already went out whole in this context stands by its number, and that a search gives the body of a closing
node whose axis has all gone out.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator

import pytest
from surface_stage import BEHAVIOUR, CONCEPT, INTEGRATION, REFLECTION, STRUCTURE, SurfaceStage
from test_reflection_axis import BODIES, _axis, _chain, _read

AXIS = tuple(BODIES[one] for one in (CONCEPT, STRUCTURE, BEHAVIOUR))


@pytest.fixture
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _given(answer: Dict[str, Any]) -> tuple[bool, bool]:
    """(the reflection's body, every body of its axis) — whether each stands in the answer."""
    said = str(answer)
    return BODIES[REFLECTION] in said, all(one in said for one in AXIS)


def test_get_nodes_gives_both(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    stage.new_reading_context()
    assert _given(stage.read.get_nodes({"node_nos": [chain[REFLECTION]]})) == (True, True)


def test_the_refusal_of_a_wrong_body_gives_the_designer_no_reflection_alone(stage: SurfaceStage) -> None:
    """The designer's own door: taking over a reflection's conclusion with a body that was not read."""
    chain = _chain(stage)
    follow = stage.number_of("이어받은 동작", BEHAVIOUR, chain[STRUCTURE], cited=[chain[REFLECTION]])
    stage.new_reading_context()
    stage.write.declare_roles({"role_names": ["designer"]})
    answer = stage.write.mark_citation_as_reflection_followup({
        "reflection_no": chain[REFLECTION], "followup_no": follow,
        "reflection_expected_body_text": "읽지 않고 지어낸 본문", "followup_expected_body_text": stage.body_of(follow),
    })
    assert not answer["ok"]
    given, with_axis = _given(answer)
    assert with_axis or not given


def test_the_refusal_of_a_move_gives_no_reflection_alone(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    stage.new_reading_context()
    stage.write.declare_roles({"role_names": ["reviewer"]})
    answer = stage.write.move_subtree_if_none_resolved({
        "node_no": chain[REFLECTION], "new_parent_no": chain[INTEGRATION], "expected_body_text": "읽지 않고 지어낸 본문",
        "reason_text": "옮긴다",
    })
    assert not answer["ok"]
    given, with_axis = _given(answer)
    assert with_axis or not given


def test_a_whole_upstream_report_gives_both(stage: SurfaceStage) -> None:
    chain = _chain(stage, "", 600)
    stage.new_reading_context()
    answer = stage.read.get_upstream_report({"node_no": chain[REFLECTION]})
    assert answer["result"]["complete_flag"] and _given(answer) == (True, True)


def test_a_cut_piece_of_the_upstream_report_gives_no_reflection_alone(stage: SurfaceStage) -> None:
    chain = _chain(stage, "", 600)
    stage.new_reading_context()
    answer = stage.read.get_upstream_report({"node_no": chain[REFLECTION], "char_max": 2000})
    assert not answer["result"]["complete_flag"]
    given, with_axis = _given(answer)
    assert with_axis or not given


def test_an_axis_a_search_gave_whole_is_not_sent_again(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    stage.new_reading_context()
    stage.read.retrieve_nodes({"query_text": "본문", "stage_names": [CONCEPT, STRUCTURE, BEHAVIOUR]})
    result, _ = _read(stage, chain[REFLECTION])
    assert "axis_nodes" not in result


@pytest.mark.parametrize("door", ["get_nodes", "get_upstream_report"])
def test_an_axis_read_whole_by_number_is_not_sent_again(stage: SurfaceStage, door: str) -> None:
    chain = _chain(stage)
    stage.new_reading_context()
    asked = {"node_nos": _axis(chain)} if door == "get_nodes" else {"node_no": chain[BEHAVIOUR]}
    read = getattr(stage.read, door)(asked)
    assert all(one in str(read) for one in AXIS)
    result, _ = _read(stage, chain[REFLECTION])
    assert "axis_nodes" not in result


def test_a_search_gives_a_reflection_whose_axis_was_read_by_number(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    stage.new_reading_context()
    _read(stage, *_axis(chain))
    found = stage.read.retrieve_nodes({"query_text": BODIES[REFLECTION], "stage_names": [REFLECTION]})["result"]
    [hit] = [one for one in found["similar_nodes"] if one["node_no"] == chain[REFLECTION]]
    assert hit["body_state"] == "whole"
