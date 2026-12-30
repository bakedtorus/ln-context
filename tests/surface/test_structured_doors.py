"""the noun and concept doors, their specs and citations, and the bypass refusals.

Every store, draft and argument is built inside the test through the surface's doors. A refusal is checked for its
code and values and for the store it leaves: no draft number spent, the draft still open and committable, no node.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

import pytest
from stage_definition_stage import definition_of
from surface_stage import CONCEPT, GENERATION, SurfaceStage

from lncontext.body.schema import ROOT_ITEM_NO

NOUN = "noun"


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "store.db"))
    built.declare("designer")
    try:
        yield built
    finally:
        built.close()


def _fault(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert answer["ok"] is False, answer
    faults: List[Dict[str, Any]] = answer["rejection"]["faults"]
    return faults[0]


def _rows(stage: SurfaceStage, query: str, *values: Any) -> List[Tuple[Any, ...]]:
    database = stage.assembly.database_path()
    assert database is not None
    connection = sqlite3.connect(database)
    try:
        return list(connection.execute(query, values))
    finally:
        connection.close()


def _reservations(stage: SurfaceStage) -> int:
    return int(_rows(stage, "SELECT COUNT(DISTINCT res_no) FROM reservation_event")[0][0])


def _roles(stage: SurfaceStage, from_no: int) -> List[Tuple[int, str]]:
    return sorted((int(to_no), str(role)) for to_no, role in _rows(
        stage, "SELECT c.to_no, r.role FROM citation_role_event r JOIN citation c ON c.seq = r.citation_seq "
        "WHERE c.from_no = ?", from_no))


def _item(stage: SurfaceStage, node_no: int) -> Dict[str, Any]:
    answer = stage.read.get_nodes({"node_nos": [node_no]})
    assert answer["ok"], answer
    item: Dict[str, Any] = answer["result"]["entries"][0]["item"]
    return item


def _noun(stage: SurfaceStage, **payload: Any) -> Dict[str, Any]:
    full = {"parent_no": ROOT_ITEM_NO, "term_text": "배송지", "number_tag": "singular",
            "definition_text": "물건을 받는 곳", **payload}
    opened: Dict[str, Any] = stage.write.create_noun_draft(full)
    return opened


# ------------------------------------------------------------------ nouns


def test_a_noun_stands_under_the_root_and_under_a_noun_with_its_spec(stage: SurfaceStage) -> None:
    opened = _noun(stage)
    assert opened["ok"], opened
    result = opened["result"]
    assert set(result["commit_calls"]) == {"commit_draft", "modify_and_commit_noun_draft"}
    assert "relation_tag_by_no" not in json.dumps(result) and "relation_answer_nos" not in result
    committed = stage.write.commit_draft({"draft_no": result["draft_no"], "parent_no": ROOT_ITEM_NO})
    assert committed["ok"], committed
    singular = int(committed["result"]["node_no"])
    item = _item(stage, singular)
    assert item["stage_tag"] == NOUN and item["summary_text"] == "배송지 (singular)"
    assert item["noun_spec"] == {"term_text": "배송지", "number_tag": "singular", "definition_text": "물건을 받는 곳",
                                 "singular_noun_no": None}
    plural = stage.noun("배송지들", "plural", parent=singular, singular_no=singular)
    assert _item(stage, plural)["noun_spec"]["singular_noun_no"] == singular
    assert _roles(stage, plural) == [(singular, "singular_noun")]


def test_a_noun_under_a_generation_is_refused_by_the_transition(stage: SurfaceStage) -> None:
    generation = stage.generation()
    before = _reservations(stage)
    fault = _fault(_noun(stage, parent_no=generation))
    assert (fault["code"], fault["argument_name"]) == ("FIX_ARGUMENT", "parent_no"), fault
    assert _reservations(stage) == before


@pytest.mark.parametrize("make, case, argument", [
    (lambda stage: {"number_tag": "singular", "singular_noun_no": stage.noun("말")},
     "structured_argument_invalid", "singular_noun_no"),
    (lambda stage: {"number_tag": "plural", "singular_noun_no": stage.noun("말들", "plural")},
     "singular_noun_not_singular", "singular_noun_no"),
    (lambda stage: {"number_tag": "plural", "singular_noun_no": 9999}, "node_absent", "singular_noun_no"),
])
def test_a_plural_names_only_a_current_singular_noun(stage: SurfaceStage, make: Any, case: str,
                                                     argument: str) -> None:
    payload = make(stage)
    before = _reservations(stage)
    fault = _fault(_noun(stage, **payload))
    assert (fault["code"], fault["argument_name"]) == ("FIX_ARGUMENT", argument), fault
    assert fault.get("manual_text"), fault
    assert _reservations(stage) == before


def test_a_plural_naming_a_concept_is_refused_as_no_noun(stage: SurfaceStage) -> None:
    concept = int(stage.plant("배송 규칙", CONCEPT)["result"]["node_no"])
    fault = _fault(_noun(stage, number_tag="plural", singular_noun_no=concept))
    assert fault["code"] == "FIX_ARGUMENT" and fault["node_no"] == concept and fault["actual"] == CONCEPT, fault


def test_an_edited_noun_commit_renders_its_new_spec(stage: SurfaceStage) -> None:
    opened = _noun(stage)["result"]
    committed = stage.write.modify_and_commit_noun_draft({
        "draft_no": opened["draft_no"], "parent_no": ROOT_ITEM_NO, "term_text": "수령지", "number_tag": "singular",
        "definition_text": "물건을 받는 사람이 있는 곳"})
    assert committed["ok"], committed
    item = _item(stage, int(committed["result"]["node_no"]))
    assert item["summary_text"] == "수령지 (singular)" and "물건을 받는 사람이 있는 곳" in item["body_text"]
    assert item["noun_spec"]["term_text"] == "수령지"


# ---------------------------------------------------------------- concepts


def test_a_concept_of_many_subjects_and_no_object_lays_its_spec_and_role_citations(stage: SurfaceStage) -> None:
    buyer, seller, rule = stage.noun("구매자"), stage.noun("판매자"), stage.noun("규칙")
    premise = int(stage.plant("거래는 서로 약속한다", CONCEPT)["result"]["node_no"])
    opened = stage.concept_draft([buyer, seller], "합의한다", "둘이 함께 정해야 거래가 선다",
                                 reason_node_nos=[premise], assumption_texts=["둘 다 연락된다"],
                                 assumption_node_nos=[rule])
    assert opened["ok"], opened
    result = opened["result"]
    assert set(result["commit_calls"]) == {"commit_draft", "modify_and_commit_concept_draft"}
    assert "relation_tag_by_no" not in json.dumps(result)
    for name in ("similar_nos", "sibling_nos"):
        assert name in result["similarity_report"] or "sibling_count" in result["similarity_report"]
    committed = stage.write.commit_draft({"draft_no": result["draft_no"], "parent_no": stage.generation(),
                                          "cited_nos": [buyer]})
    assert committed["ok"], committed
    node = int(committed["result"]["node_no"])
    item = _item(stage, node)
    assert item["summary_text"] == "구매자, 판매자 합의한다"
    assert item["concept_spec"]["object_noun_nos"] == [] and item["concept_spec"]["reason_node_nos"] == [premise]
    assert _roles(stage, node) == sorted([(buyer, "subject_noun"), (seller, "subject_noun"), (premise, "reason"),
                                          (rule, "assumption")])
    edges = _rows(stage, "SELECT to_no FROM citation WHERE from_no = ?", node)
    assert sorted(int(one[0]) for one in edges) == sorted([buyer, seller, premise, rule])


def test_an_edited_concept_commit_renders_its_object(stage: SurfaceStage) -> None:
    buyer, goods = stage.noun("구매자"), stage.noun("물건")
    opened = stage.concept_draft([buyer], "산다", "필요해서")["result"]
    committed = stage.write.modify_and_commit_concept_draft({
        "draft_no": opened["draft_no"], "parent_no": stage.generation(), "subject_noun_nos": [buyer],
        "verb_text": "주문한다", "object_noun_nos": [goods], "reason_text": "필요해서 미리"})
    assert committed["ok"], committed
    node = int(committed["result"]["node_no"])
    assert _item(stage, node)["summary_text"] == "구매자 주문한다 물건"
    assert _roles(stage, node) == sorted([(buyer, "subject_noun"), (goods, "object_noun")])


@pytest.mark.parametrize("parts, case, argument", [
    ({"subject_noun_nos": "concept"}, "noun_reference_not_a_noun", "subject_noun_nos"),
    ({"subject_noun_nos": [9999]}, "node_absent", "subject_noun_nos"),
    ({"object_noun_nos": "concept"}, "noun_reference_not_a_noun", "object_noun_nos"),
    ({"assumption_node_nos": [9999]}, "node_absent", "assumption_node_nos"),
    ({"reason_node_nos": [9999]}, "node_absent", "reason_node_nos"),
    ({"subject_noun_nos": "twice"}, "structured_argument_invalid", "subject_noun_nos"),
    ({"verb_text": "가" * 130}, "structured_text_too_long", "verb_text"),
    ({"verb_text": "   "}, "arg_blank", "verb_text"),
    ({"assumption_texts": ["  "]}, "structured_argument_invalid", "assumption_texts"),
])
def test_a_concept_names_only_standing_nouns_and_nodes(stage: SurfaceStage, parts: Dict[str, Any], case: str,
                                                      argument: str) -> None:
    buyer = stage.noun("구매자")
    concept = int(stage.plant("배송 규칙", CONCEPT)["result"]["node_no"])
    given = {name: ([concept] if value == "concept" else [buyer, buyer] if value == "twice" else value)
             for name, value in parts.items()}
    payload = {"subject_noun_nos": [buyer], "verb_text": "산다", "reason_text": "필요해서", **given}
    before = _reservations(stage)
    fault = _fault(stage.concept_draft(payload.pop("subject_noun_nos"), payload.pop("verb_text"),
                                       payload.pop("reason_text"), **payload))
    assert (fault["code"], fault["argument_name"]) == ("FIX_ARGUMENT", argument), fault
    assert _reservations(stage) == before


def test_a_concept_without_a_reason_is_refused_by_its_shape(stage: SurfaceStage) -> None:
    buyer = stage.noun("구매자")
    fault = _fault(stage.write.create_concept_draft({"parent_no": stage.generation(), "subject_noun_nos": [buyer],
                                                     "verb_text": "산다"}))
    assert (fault["code"], fault["argument_name"]) == ("FIX_ARGUMENT", "reason_text"), fault


# ------------------------------------------------------------ bypass blocks


@pytest.mark.parametrize("stage_name, tool", [(NOUN, "create_noun_draft"), (CONCEPT, "create_concept_draft")])
def test_create_draft_on_the_noun_and_concept_stages_goes_to_their_doors(stage: SurfaceStage, stage_name: str,
                                                                        tool: str) -> None:
    parent = ROOT_ITEM_NO if stage_name == NOUN else stage.generation()
    before = _reservations(stage)
    fault = _fault(stage.write.create_draft({"summary_text": "자유 글", "body_text": "자유 본문",
                                             "stage_name": stage_name, "parent_no": parent}))
    assert (fault["code"], fault["tool"]) == ("USE_OTHER_TOOL", tool), fault
    assert _reservations(stage) == before


# The role judgement runs first (as it did before these doors): a designer's verdict passes it only on the noun chain,
# whose closing the designer writes, so the verdict door reaches the bypass refusal there.
@pytest.mark.parametrize("door, kind, stage_name", [
    *(("modify_and_commit_draft", kind, name) for kind, name in ((NOUN, NOUN), (NOUN, "structure"), (CONCEPT, CONCEPT),
                                                                (CONCEPT, "structure"))),
    ("modify_and_commit_draft_as_verdict", NOUN, NOUN),
])
def test_an_edited_generic_commit_of_a_structured_draft_goes_to_its_door(stage: SurfaceStage, door: str, kind: str,
                                                                        stage_name: str) -> None:
    if kind == NOUN:
        opened, parent = _noun(stage)["result"], ROOT_ITEM_NO
    else:
        parent = stage.generation()
        opened = stage.concept_draft([stage.noun("구매자")], "산다", "필요해서")["result"]
    fault = _fault(getattr(stage.write, door)({
        "draft_no": opened["draft_no"], "parent_no": parent, "summary_text": "자유 글", "body_text": "자유 본문",
        "stage_name": stage_name}))
    assert (fault["code"], fault["tool"], fault["arguments"]) == (
        "USE_OTHER_TOOL", f"modify_and_commit_{kind}_draft", {"draft_no": opened["draft_no"]}), fault
    still = stage.write.commit_draft({"draft_no": opened["draft_no"], "parent_no": parent})
    assert still["ok"], still


def test_an_edited_commit_onto_the_concept_stage_of_a_plain_draft_goes_to_the_concept_door(
        stage: SurfaceStage) -> None:
    opened = stage.draft("구조", "structure", int(stage.plant("배송 규칙", CONCEPT)["result"]["node_no"]))
    assert opened["ok"], opened
    fault = _fault(stage.write.modify_and_commit_draft({
        "draft_no": opened["result"]["draft_no"], "parent_no": stage.generation(), "summary_text": "자유 글",
        "body_text": "자유 본문", "stage_name": CONCEPT}))
    assert (fault["code"], fault["tool"]) == ("USE_OTHER_TOOL", "modify_and_commit_concept_draft"), fault


def test_a_noun_door_does_not_commit_a_concept_draft(stage: SurfaceStage) -> None:
    opened = stage.concept_draft([stage.noun("구매자")], "산다", "필요해서")["result"]
    fault = _fault(stage.write.modify_and_commit_noun_draft({
        "draft_no": opened["draft_no"], "parent_no": stage.generation(), "term_text": "말", "number_tag": "singular",
        "definition_text": "정의"}))
    assert fault["code"] == "USE_OTHER_TOOL", fault
    assert stage.write.commit_draft({"draft_no": opened["draft_no"], "parent_no": stage.generation()})["ok"]


def test_a_store_without_the_noun_stage_keeps_create_draft_for_concepts(tmp_path: Path) -> None:
    order = ("project", GENERATION, CONCEPT, "structure", "behaviour", "implementation", "integration", "reflection")
    custom = SurfaceStage(str(tmp_path / "custom.db"), initial_definition=definition_of(order))
    try:
        custom.declare("everyone")
        planted = custom.plant("자유 산문 컨셉", CONCEPT)
        assert planted["ok"], planted
        assert planted["result"]["stage_tag"] == CONCEPT
        refused = custom.write.create_concept_draft({"parent_no": custom.generation(), "subject_noun_nos": [1],
                                                     "verb_text": "산다", "reason_text": "필요해서"})
        assert _fault(refused)["reason_tag"] == "structured_specs_not_taken", refused
    finally:
        custom.close()
