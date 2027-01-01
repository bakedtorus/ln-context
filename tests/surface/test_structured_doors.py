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
# The verb a concept of haf-rif-1 was really written with, and a premise sentence made up for this test.
POLLUTED_VERB = ("직접 수행하며 외부 포트를 열어 각 구성요소를 배선하고 외부 릴레이 클라이언트·고립 내장 모드의 "
                 "이분법을 제거한다")
PREMISES = ["외부 릴레이는 이미 배포되어 있다"]
# What a new concept may not say: the change to a sound payload, and the argument the refusal names.
# ``None`` takes the argument out.
LAUNDERED: Tuple[Tuple[Dict[str, Any], str], ...] = (
    ({"verb_text": POLLUTED_VERB}, "verb_text"),
    ({"verb_text": POLLUTED_VERB, "assumption_texts": PREMISES}, "verb_text"),
    ({"assumption_texts": ["  "]}, "assumption_texts"),
    ({"source_text": None}, "source_text"),
    ({"source_text": "   "}, "source_text"),
    ({"verb_text": "배선하고 제거한다"}, "verb_text"),
    ({"verb_text": "opens and wires"}, "verb_text"),
    ({"verb_text": "연다,배선한다"}, "verb_text"),
    # Blanks around the verb, and the marks a list of punctuation let through.
    ({"verb_text": "\n취소한다\n"}, "verb_text"),
    ({"verb_text": "  연결한다  "}, "verb_text"),
    *(({"verb_text": f"읽고{mark}쓴다"}, "verb_text") for mark in "…ㆍ‧･|~_―／＋＆．。\"'《》\u200b\u2060"),
)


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
                                 reason_node_nos=[premise], assumption_node_nos=[rule])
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
        "verb_text": "주문한다", "object_noun_nos": [goods], "reason_text": "필요해서 미리",
        "source_text": "시험 결정"})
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
    ({"verb_text": "가" * 130}, "structured_argument_invalid", "verb_text"),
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


def test_both_concept_doors_take_premise_sentences_and_premise_nodes_together(stage: SurfaceStage) -> None:
    """선행 사실은 문장으로도 노드로도 적고, 한정어는 동사 밖에 선다."""
    buyer, rule = stage.noun("구매자"), stage.noun("규칙")
    parts = {"assumption_texts": PREMISES, "assumption_node_nos": [rule], "verb_qualifier_texts": ["결제 전에만"]}
    kept = stage.concept_draft([buyer], "산다", "필요해서", **parts)
    assert kept["ok"], kept
    unchanged = stage.write.commit_draft({"draft_no": kept["result"]["draft_no"], "parent_no": stage.generation()})
    opened = stage.concept_draft([buyer], "판다", "남아서")
    edited = stage.write.modify_and_commit_concept_draft({
        "draft_no": opened["result"]["draft_no"], "parent_no": stage.generation(), "subject_noun_nos": [buyer],
        "verb_text": "되판다", "reason_text": "남아서", "source_text": "시험 결정", **parts})
    for committed, verb in ((unchanged, "산다"), (edited, "되판다")):
        assert committed["ok"], committed
        node = int(committed["result"]["node_no"])
        item = _item(stage, node)
        spec = item["concept_spec"]
        assert f"Assumption: {PREMISES[0]}\nAssumption nodes: [{rule}]" in item["body_text"]
        assert spec["verb_text"] == verb and {name: spec[name] for name in parts} == parts
        assert _roles(stage, node) == sorted([(buyer, "subject_noun"), (rule, "assumption")])


@pytest.mark.parametrize("verb", ["취소한다", "stores", "pre-sign", "re-exports"])
def test_the_verb_stands_in_the_node_as_it_was_sent_on_one_line(stage: SurfaceStage, verb: str) -> None:
    """두 문이 확정한 node 의 동사·요지·본문은 보낸 한 단어 그대로다."""
    buyer, parent = stage.noun("구매자"), stage.generation()
    kept = stage.concept_draft([buyer], verb, "필요해서")["result"]["draft_no"]
    unchanged = stage.write.commit_draft({"draft_no": kept, "parent_no": parent})
    opened = stage.concept_draft([buyer], "산다", "남아서")["result"]["draft_no"]
    edited = stage.write.modify_and_commit_concept_draft({
        "draft_no": opened, "parent_no": parent, "subject_noun_nos": [buyer], "verb_text": verb,
        "reason_text": "필요해서", "source_text": "시험 결정"})
    for committed in (unchanged, edited):
        assert committed["ok"], committed
        item = _item(stage, int(committed["result"]["node_no"]))
        assert (item["concept_spec"]["verb_text"], item["summary_text"]) == (verb, f"구매자 {verb}")
        assert item["body_text"] == f"Subject: 구매자 [{buyer}]\nVerb: {verb}\nReason: 필요해서\nSource: 시험 결정"


def _laundered(sound: Dict[str, Any], change: Dict[str, Any]) -> Dict[str, Any]:
    return {name: value for name, value in {**sound, **change}.items() if value is not None}


def _nodes(stage: SurfaceStage) -> Tuple[Any, ...]:
    return (_rows(stage, "SELECT item_no, MAX(ordinal) FROM item_revision GROUP BY item_no ORDER BY item_no"),
            _rows(stage, "SELECT * FROM item_structured_spec ORDER BY 1, 2"),
            _rows(stage, "SELECT COUNT(*) FROM citation"))


@pytest.mark.parametrize("change, argument", LAUNDERED)
def test_a_new_concept_that_launders_a_decision_spends_no_number(stage: SurfaceStage, change: Dict[str, Any],
                                                                 argument: str) -> None:
    sound = {"parent_no": stage.generation(), "subject_noun_nos": [stage.noun("구매자")], "verb_text": "산다",
             "reason_text": "필요해서", "source_text": "사람: «산다»"}
    before, nodes = _reservations(stage), _nodes(stage)
    fault = _fault(stage.write.create_concept_draft(_laundered(sound, change)))
    assert (fault["code"], fault["argument_name"]) == ("FIX_ARGUMENT", argument), fault
    assert fault.get("manual_text"), fault
    assert (_reservations(stage), _nodes(stage)) == (before, nodes)
    # The same call without the fault opens.
    assert stage.write.create_concept_draft(sound)["ok"]


@pytest.mark.parametrize("change, argument", LAUNDERED)
def test_an_edited_commit_that_launders_a_decision_leaves_the_draft_open(stage: SurfaceStage, change: Dict[str, Any],
                                                                         argument: str) -> None:
    buyer = stage.noun("구매자")
    draft_no = stage.concept_draft([buyer], "산다", "필요해서", source_text="사람: «산다»")["result"]["draft_no"]
    sound = {"draft_no": draft_no, "parent_no": stage.generation(), "subject_noun_nos": [buyer], "verb_text": "주문한다",
             "reason_text": "필요해서 미리", "source_text": "사람: «주문한다»"}
    before, nodes = _reservations(stage), _nodes(stage)
    fault = _fault(stage.write.modify_and_commit_concept_draft(_laundered(sound, change)))
    assert (fault["code"], fault["argument_name"]) == ("FIX_ARGUMENT", argument), fault
    assert (_reservations(stage), _nodes(stage)) == (before, nodes)
    # The draft is still the one that was opened, and commits under its own number.
    committed = stage.write.commit_draft({"draft_no": draft_no, "parent_no": stage.generation()})
    assert committed["ok"] and committed["result"]["node_no"] == draft_no, committed
    spec = _item(stage, draft_no)["concept_spec"]
    assert (spec["verb_text"], spec["source_text"], spec["assumption_texts"]) == ("산다", "사람: «산다»", [])


def _lay_as_before_the_rules(path: str, draft_no: int, change: Dict[str, Any]) -> None:
    """Write *change* over the spec the draft's ``opened`` event holds: the row a server before the write rules laid.

    The door no longer opens such a draft, so the test builds the row itself. Nothing of the product is altered.
    """
    connection = sqlite3.connect(path)
    try:
        with connection:
            (text,) = connection.execute("SELECT payload FROM reservation_event WHERE res_no = ? AND kind = 'opened'",
                                         (draft_no,)).fetchone()
            payload = json.loads(text)
            spec = {**json.loads(payload["structured_spec"]["spec_json"]), **change}
            payload["structured_spec"]["spec_json"] = json.dumps(spec, sort_keys=True, ensure_ascii=False)
            connection.execute("UPDATE reservation_event SET payload = ? WHERE res_no = ? AND kind = 'opened'",
                               (json.dumps(payload, ensure_ascii=False), draft_no))
    finally:
        connection.close()


def _mend(stage: SurfaceStage, draft_no: int, parent: int, noun: int, *, restarted: bool = False) -> None:
    """The refused draft is still open and its own door commits it with a sound spec.

    A server that did not open the draft shows its neighbours first and asks for the same call once more.
    """
    call = {"draft_no": draft_no, "parent_no": parent, "subject_noun_nos": [noun], "verb_text": "주문한다",
            "reason_text": "필요해서 미리", "source_text": "사람: «주문한다»"}
    if restarted:
        assert _fault(stage.write.modify_and_commit_concept_draft(call))["code"] == "RETRY_SAME"
    committed = stage.write.modify_and_commit_concept_draft(call)
    assert committed["ok"] and committed["result"]["node_no"] == draft_no, committed
    spec = _item(stage, draft_no)["concept_spec"]
    assert (spec["verb_text"], spec["source_text"], spec["assumption_texts"]) == ("주문한다", "사람: «주문한다»", [])


_BEFORE_THE_RULES = pytest.mark.parametrize("change, argument", [
    ({"source_text": None}, "source_text"),
    ({"verb_text": POLLUTED_VERB}, "verb_text"),
    ({"verb_text": "지우고 만든다"}, "verb_text"),
    ({"verb_text": "연다,배선한다"}, "verb_text"),
    ({"assumption_texts": PREMISES, "source_text": None, "verb_text": POLLUTED_VERB}, "source_text"),
])


@_BEFORE_THE_RULES
def test_a_draft_laid_before_the_rules_is_not_committed_as_it_was_opened(tmp_path: Path, change: Dict[str, Any],
                                                                         argument: str) -> None:
    """commit_draft 는 명세를 싣지 않으므로 초안 장부의 명세가 확정에서 다시 판정된다."""
    path = str(tmp_path / "before.db")
    stage = SurfaceStage(path)
    try:
        stage.declare("designer")
        buyer, parent = stage.noun("구매자"), stage.generation()
        draft_no = int(stage.concept_draft([buyer], "산다", "필요해서")["result"]["draft_no"])
        _lay_as_before_the_rules(path, draft_no, change)
        before, nodes = _reservations(stage), _nodes(stage)
        for _ in range(2):  # a refusal leaves the draft as it was, so the same call is refused the same way
            fault = _fault(stage.write.commit_draft({"draft_no": draft_no, "parent_no": parent}))
            assert (fault["code"], fault.get("argument_name")) == ("FIX_ARGUMENT", argument), fault
            assert str(fault["expected"]).startswith(f"{argument} "), fault
        assert (_reservations(stage), _nodes(stage)) == (before, nodes)
        _mend(stage, draft_no, parent, buyer)
    finally:
        stage.close()


@_BEFORE_THE_RULES
def test_such_a_draft_met_after_a_restart_goes_to_its_own_door(tmp_path: Path, change: Dict[str, Any],
                                                               argument: str) -> None:
    """재기동 뒤의 서버는 초안의 글을 들고 있지 않아 명세보다 먼저 제 문을 가리킨다 — 확정되지 않는 것은 같다."""
    path = str(tmp_path / "restarted.db")
    opened = SurfaceStage(path)
    try:
        opened.declare("designer")
        buyer, parent = opened.noun("구매자"), opened.generation()
        draft_no = int(opened.concept_draft([buyer], "산다", "필요해서")["result"]["draft_no"])
    finally:
        opened.close()
    _lay_as_before_the_rules(path, draft_no, change)
    after = SurfaceStage(path)
    try:
        after.declare("designer")
        before, nodes = _reservations(after), _nodes(after)
        fault = _fault(after.write.commit_draft({"draft_no": draft_no, "parent_no": parent}))
        assert (fault["code"], fault["tool"], fault["arguments"]) == (
            "USE_OTHER_TOOL", "modify_and_commit_concept_draft", {"draft_no": draft_no}), (argument, fault)
        assert (_reservations(after), _nodes(after)) == (before, nodes)
        _mend(after, draft_no, parent, buyer, restarted=True)
    finally:
        after.close()


def test_a_sound_draft_laid_the_same_way_commits_unchanged(tmp_path: Path) -> None:
    """위 시험의 대조 — 같은 길로 장부에 놓인 명세가 규칙에 맞으면 commit_draft 가 그대로 확정한다."""
    path = str(tmp_path / "sound.db")
    stage = SurfaceStage(path)
    try:
        stage.declare("designer")
        buyer, parent = stage.noun("구매자"), stage.generation()
        draft_no = int(stage.concept_draft([buyer], "산다", "필요해서")["result"]["draft_no"])
        _lay_as_before_the_rules(path, draft_no, {"verb_text": "읽는다", "assumption_texts": PREMISES})
        committed = stage.write.commit_draft({"draft_no": draft_no, "parent_no": parent})
        assert committed["ok"] and committed["result"]["node_no"] == draft_no, committed
        spec = _item(stage, draft_no)["concept_spec"]
        assert (spec["verb_text"], spec["source_text"], spec["assumption_texts"]) == ("읽는다", "시험 결정", PREMISES)
    finally:
        stage.close()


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
                                                     "verb_text": "산다", "reason_text": "필요해서",
                                                     "source_text": "시험 결정"})
        assert _fault(refused)["reason_tag"] == "structured_specs_not_taken", refused
    finally:
        custom.close()
