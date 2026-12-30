"""the noun chain through the real write and read surfaces.

The designer writes nouns under the root and under one another, never under a generation; the implementer writes no
noun; the reviewer closes a noun on its noun_reflection but writes no noun; ``declare_roles(["designer"])`` answers
the noun guide; and open nouns stand on no one's work map (``get_unresolved_leaves``, ``get_waiting_work``). Each
refusal is built inside the test and leaves the store unchanged.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterator, Set

import pytest
from surface_stage import CONCEPT, SurfaceStage

from lncontext.body.schema import ROOT_ITEM_NO

NOUN, NOUN_REFLECTION = "noun", "noun_reflection"


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "nouns.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _numbers(value: Any, found: Set[int] | None = None) -> Set[int]:
    """Every node number a map answer names, as a number or a node index."""
    found = set() if found is None else found
    if isinstance(value, dict):
        for key, one in value.items():
            if key in ("node_no", "node_nos") or key.endswith("_nos"):
                for item in one if isinstance(one, list) else [one]:
                    text = str(item).rstrip("ovfclt")
                    if text.isdigit():
                        found.add(int(text))
            _numbers(one, found)
    elif isinstance(value, list):
        for one in value:
            _numbers(one, found)
    return found


def _committed(answer: dict) -> int:
    assert answer["ok"], answer
    return int(answer["result"]["node_no"])


def test_the_designer_writes_nouns_under_the_root_and_under_nouns_only(stage: SurfaceStage) -> None:
    stage.declare("designer")
    single = stage.noun("사용자", parent=ROOT_ITEM_NO)
    plural = stage.noun("사용자들", "plural", parent=single)
    assert plural > single
    refused = stage.write.create_noun_draft({"parent_no": stage.generation(), "term_text": "세대 아래 명사",
                                             "number_tag": "singular", "definition_text": "정의"})
    assert refused["ok"] is False, refused
    assert refused["rejection"]["faults"][0]["argument_name"] == "parent_no", refused


def test_the_implementer_writes_no_noun_and_the_reviewer_only_closes_one(stage: SurfaceStage) -> None:
    stage.declare("designer")
    noun = stage.noun("주문", parent=ROOT_ITEM_NO)
    stage.declare("implementer")
    assert stage.write.create_noun_draft({"parent_no": ROOT_ITEM_NO, "term_text": "구현자의 명사", "number_tag": "singular",
                                          "definition_text": "정의"})["ok"] is False
    stage.declare("reviewer")
    assert stage.write.create_noun_draft({"parent_no": ROOT_ITEM_NO, "term_text": "리뷰어의 명사", "number_tag": "singular",
                                          "definition_text": "정의"})["ok"] is False
    closing = stage.draft("명사 폐기", NOUN_REFLECTION, noun)
    assert closing["ok"], closing
    committed = stage.write.commit_draft_as_verdict(closing["result"]["commit_calls"]["commit_draft_as_verdict"]
                                                    ["arguments"])
    assert committed["ok"], committed


def test_declaring_the_designer_answers_the_noun_guide(tmp_path: Path) -> None:
    fresh = SurfaceStage(str(tmp_path / "guides.sqlite3"), declared_roles=())
    try:
        answer = fresh.write.declare_roles({"role_names": ["designer"]})
    finally:
        fresh.close()
    assert answer["ok"], answer
    rows = answer["result"].get("stage_guides", [])
    noun_rows = [row for row in rows if NOUN in row["stage_names"]]
    assert noun_rows and "{" not in noun_rows[0]["text"] and "noun_reflection" in noun_rows[0]["text"]


def test_open_nouns_stand_on_no_work_map(stage: SurfaceStage) -> None:
    stage.declare("designer")
    noun = stage.noun("결제", parent=ROOT_ITEM_NO)
    concept = stage.number_of("결제 컨셉", CONCEPT)
    for role in ("designer", "implementer", "reviewer"):
        stage.declare(role)
        leaves = stage.read.get_unresolved_leaves({})
        waiting = stage.read.get_waiting_work({})
        assert leaves["ok"] and waiting["ok"], (leaves, waiting)
        assert noun not in _numbers(leaves["result"]) | _numbers(waiting["result"]), role
    stage.declare("designer")
    assert concept in _numbers(stage.read.get_unresolved_leaves({})["result"])


# 설계 (closing): a noun is superseded on its open noun_reflection, as any chain's closing.


def _state(stage: SurfaceStage, node_no: int) -> dict:
    answer = stage.read.get_nodes({"node_nos": [node_no]})
    assert answer["ok"], answer
    return answer["result"]["entries"][0]["item"]["node_state"]


def _noun_and_open_reflection(stage: SurfaceStage) -> tuple[int, int]:
    stage.declare("designer")
    noun = stage.noun("배송지", parent=ROOT_ITEM_NO)
    stage.declare("reviewer")
    reason = _committed(stage.plant("배송지 정의가 낡았다", NOUN_REFLECTION, noun))
    return noun, reason


def test_a_noun_is_superseded_on_its_open_noun_reflection(stage: SurfaceStage) -> None:
    noun, reason = _noun_and_open_reflection(stage)
    stage.declare("designer")
    successor = stage.noun("수령지", parent=ROOT_ITEM_NO)
    retired = stage.supersede(noun, successor, reason)
    assert retired["ok"], retired
    state = _state(stage, noun)
    assert state["superseded_flag"] is True
    assert state["successor_no"] == successor


def test_a_successor_written_before_the_reason_asks_for_a_new_leaf_first(stage: SurfaceStage) -> None:
    stage.declare("designer")
    noun = stage.noun("배송지", parent=ROOT_ITEM_NO)
    early = stage.noun("수령지", parent=ROOT_ITEM_NO)
    stage.declare("reviewer")
    reason = _committed(stage.plant("배송지 정의가 낡았다", NOUN_REFLECTION, noun))
    stage.declare("designer")
    refused = stage.supersede(noun, early, reason)
    assert refused["ok"] is False, refused
    fault = refused["rejection"]["faults"][0]
    assert (fault["code"], fault["argument_name"]) == ("COMMIT_FIRST", "leaf_no"), fault
    assert "superseded_flag" not in _state(stage, noun)


def test_the_reviewer_cannot_supersede_a_noun(stage: SurfaceStage) -> None:
    noun, reason = _noun_and_open_reflection(stage)
    stage.declare("designer")
    successor = stage.noun("수령지", parent=ROOT_ITEM_NO)
    stage.declare("reviewer")
    refused = stage.supersede(noun, successor, reason)
    assert refused["ok"] is False, refused
    fault = refused["rejection"]["faults"][0]
    assert (fault["code"], fault["argument_name"]) == ("FIX_ARGUMENT", "node_no"), fault
    assert "superseded_flag" not in _state(stage, noun)
