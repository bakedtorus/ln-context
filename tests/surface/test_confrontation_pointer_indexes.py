"""The draft confrontation's pointer fields are node indexes.

A signpost's ``node_nos``, ``adopted_by_nos``, ``current_parent_no`` and a card's ``parent_no`` name nodes; in the
draft confrontation's answer they carry the state letter, read for the numbers the confrontation did not meet in one
batch. ``commit_calls`` keeps plain numbers, and recall (``retrieve_nodes``) is unchanged.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    GENERATION,
    IMPLEMENTATION,
    INTEGRATION,
    REFLECTION,
    STOREHOUSE,
    STRUCTURE,
    SurfaceStage,
    stage_settings,
)

from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.confrontation_result import ConfrontationResult
from lncontext.body.map_prose import MapProse
from lncontextservice.surface.response_wire import confrontation_dict

TOPIC = "가리킴 칸 인덱스 마바사아"
INDEX = re.compile(r"^\d+[ovfclt]$")


def _report(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert answer["ok"], answer
    report = answer["result"]["similarity_report"]
    assert isinstance(report, dict)
    return report


# ------------------------------------------------------------------ the wire


class _Reader:
    def __init__(self, states: Mapping[int, Optional[str]]) -> None:
        self.states = states
        self.asked: List[List[int]] = []

    def __call__(self, numbers: Sequence[int]) -> Mapping[int, Optional[str]]:
        self.asked.append(list(numbers))
        return {number: self.states.get(number) for number in numbers}


def _hit(number: int, state: str) -> ConfrontationHit:
    return ConfrontationHit(item_no=number, gist=f"{number}", excerpt="", stage_tag=None, current_parent=None,
                            similarity_ground="vector", node_state=state)


def test_a_signpost_names_met_and_unmet_nodes_with_their_letters_in_one_batch_read() -> None:
    """First and fourth conditions at the wire: the hit's state comes from the result, the others from one batch
    read; a node without a row (deleted) is its bare number; the signpost's order is kept."""
    result = ConfrontationResult(hits=(_hit(5, "open"),), above_threshold=1)
    reader = _Reader({6: "verdict", 7: None})
    folded = MapProse(bundle_key="k", content_address="a", numbers=(7, 5, 6), text="")
    payload = confrontation_dict(result, {}, levels={}, already=[5], maps=[folded], states_of=reader)
    assert payload["signposts"] == [{"node_nos": ["7", "5o", "6v"]}]
    assert reader.asked == [[6, 7]]


# ------------------------------------------------------------------ the surface


def _close_chain(stage: SurfaceStage, concept: int) -> None:
    """A concept closed by its children: one whole chain ending in a verdict."""
    structure = stage.number_of("닫는 구조", STRUCTURE, concept)
    behaviour = stage.number_of("닫는 동작", BEHAVIOUR, structure)
    implementation = stage.number_of("닫는 구현", IMPLEMENTATION, behaviour)
    integration = stage.number_of("닫는 시험", INTEGRATION, implementation)
    closed = stage.plant("닫는 반성", REFLECTION, integration, verdict="done")
    assert closed["ok"], closed


def test_an_unconfirmed_line_points_at_its_closed_adopter_with_a_letter_and_parents_are_indexes(
        tmp_path: Path) -> None:
    """Second and third conditions — adopted_by_nos «<n>c», current_parent_no and card parent_no are indexes, and
    commit_calls keeps plain numbers."""
    path = str(tmp_path / "pointers.sqlite3")
    stage = SurfaceStage(path, settings=stage_settings())
    try:
        idea = stage.number_of(f"{TOPIC} 아이디어", STOREHOUSE, 0)
        home = stage.number_of("이 세대", GENERATION, 0)
        other = stage.number_of("다른 세대", GENERATION, 0)
        adopter = stage.number_of(f"{TOPIC} 받은 결정", CONCEPT, other, cited=[idea])
        _close_chain(stage, adopter)
    finally:
        stage.close()
    stage = SurfaceStage(path, settings=stage_settings(quote_total=200, card_total=4_000))
    try:
        answer = stage.draft("정한다", CONCEPT, home, body=f"{TOPIC} 새 결정의 본문")
        report = _report(answer)
    finally:
        stage.close()
    line = next(row for row in report["unconfirmed_nodes"] if row["node_no"] == idea)
    assert line["adopted_by_nos"] == [f"{adopter}c"]
    assert line["current_parent_no"] == "0o"
    rows = report.get("similar_nodes", []) + report.get("unconfirmed_nodes", [])
    assert all(INDEX.match(row["current_parent_no"]) for row in rows if "current_parent_no" in row)
    assert all(INDEX.match(card["parent_no"]) for card in report.get("nodes_by_parent", []) if "parent_no" in card)
    assert isinstance(answer["result"]["commit_calls"]["commit_draft"]["arguments"]["parent_no"], int)


def test_a_folded_signpost_on_the_surface_carries_letters(tmp_path: Path) -> None:
    """First condition on the real surface — the second carriage of a signpost is folded to numbers, with letters."""
    from test_map_prose import _무대

    stage = _무대(tmp_path, map_total=2_000)
    try:
        stage.lay()
        stage.reserve()
        folded = stage.reserve()
    finally:
        stage.close()
    posts = folded.get("signposts", [])
    assert posts and "text" not in posts[0]
    assert posts[0]["node_nos"] and all(INDEX.match(one) for one in posts[0]["node_nos"])


def test_recall_keeps_plain_numbers(tmp_path: Path) -> None:
    """Fifth condition — retrieve_nodes is another surface and is not changed."""
    stage = SurfaceStage(str(tmp_path / "recall.sqlite3"), settings=stage_settings())
    try:
        concept = stage.number_of(f"{TOPIC} 결정", CONCEPT)
        stage.number_of(f"{TOPIC} 구조", STRUCTURE, concept)
        stage.new_reading_context()  # 심은 node 는 다른 컨텍스트가 쓴 것이다
        answer = stage.read.retrieve_nodes({"query_text": TOPIC})
    finally:
        stage.close()
    assert answer["ok"], answer
    rows = answer["result"].get("similar_nodes", [])
    assert rows and all(isinstance(row.get("current_parent_no", 0), int) for row in rows)


def test_the_description_names_the_pointer_fields() -> None:
    from lncontext.interface_text import _TOOL_CREATE_DRAFT as description

    assert "current_parent_no and a card's parent_no are one node index each" in description
    assert "as node_nos: a sequence of node indexes" in description
    assert "commit_calls already carries plain numbers" in description
