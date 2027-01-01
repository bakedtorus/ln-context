"""the pure leaf ``structured_specs`` — NounSpec and ConceptSpec checks, canonical JSON, rendering.

Every refusal is built inside the test: blank texts, an unknown number tag, a singular naming a
singular, no subject, a blank reason, repeated or non-positive node numbers, unknown fields and broken JSON. What only a
new write may not say is refused by ``validate_for_write`` while a stored row that says it still reads.
"""

from __future__ import annotations

import ast
import json
import unicodedata
from pathlib import Path
from typing import Any, Dict, Tuple

import pytest

from lncontext.body import structured_specs
from lncontext.body.structured_specs import (CONCEPT_VERB_MAX_CHARS, KIND_CONCEPT, KIND_NOUN, NUMBER_PLURAL,
                                              NUMBER_SINGULAR, NUMBER_TAGS, ConceptSpec, NounSpec, StructuredSpecError,
                                              spec_of)

# The verb a concept of haf-rif-1 was really written with: four verbs, punctuation and 15 words.
POLLUTED_VERB = ("직접 수행하며 외부 포트를 열어 각 구성요소를 배선하고 외부 릴레이 클라이언트·고립 내장 모드의 "
                 "이분법을 제거한다")
NAMES = {3: "사용자", 4: "주문", 9: "결제 수단"}


def _concept(**overrides: Any) -> ConceptSpec:
    values: Dict[str, Any] = {"subject_noun_nos": (3,), "object_noun_nos": (4, 9), "verb_text": "취소한다",
                              "reason_text": "잘못 넣은 주문을 되돌릴 길이 필요하다"}
    values.update(overrides)
    return ConceptSpec(**values)


def test_the_constants_name_the_two_kinds_and_numbers() -> None:
    assert (KIND_NOUN, KIND_CONCEPT, NUMBER_SINGULAR, NUMBER_PLURAL) == ("noun", "concept", "singular", "plural")
    assert NUMBER_TAGS == ("singular", "plural")


def test_the_leaf_imports_the_standard_library_only() -> None:
    tree = ast.parse(Path(structured_specs.__file__).read_text(encoding="utf-8"))
    imported = {alias.name.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.Import)
                for alias in node.names}
    imported |= {(node.module or "").split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert imported <= {"__future__", "json", "dataclasses", "typing", "unicodedata"}, imported


def test_a_singular_and_a_plural_noun_round_trip_and_render_the_same_each_time() -> None:
    single = NounSpec("사용자", NUMBER_SINGULAR, "서비스에 가입한 사람 하나")
    plural = NounSpec("사용자들", NUMBER_PLURAL, "가입한 사람의 모임", singular_noun_no=3)
    for spec in (single, plural):
        assert NounSpec.from_json(spec.to_json()) == spec
        assert json.loads(spec.to_json()) == spec.to_dict()
        assert spec.to_json() == json.dumps(spec.to_dict(), sort_keys=True, ensure_ascii=False)
    assert plural.render_summary() == "사용자들 (plural)"
    assert plural.render_body() == "Term: 사용자들\nNumber: plural\nDefinition: 가입한 사람의 모임\nSingular: [3]"
    assert single.render_body() == single.render_body() and "Singular" not in single.render_body()
    assert NounSpec("사용자들", NUMBER_PLURAL, "모임").singular_noun_no is None


@pytest.mark.parametrize("args, said", [
    (("", NUMBER_SINGULAR, "정의"), "term_text"),
    (("   ", NUMBER_SINGULAR, "정의"), "term_text"),
    (("말", NUMBER_SINGULAR, " "), "definition_text"),
    (("말", "dual", "정의"), "number_tag"),
    (("말", NUMBER_SINGULAR, "정의", 3), "singular_noun_no must be absent on a singular noun"),
    (("말", NUMBER_PLURAL, "정의", 0), "singular_noun_no"),
    (("말", NUMBER_PLURAL, "정의", True), "singular_noun_no"),
])
def test_a_noun_spec_that_cannot_stand_is_refused(args: tuple, said: str) -> None:
    with pytest.raises(StructuredSpecError, match=said):
        NounSpec(*args)


def test_a_concept_spec_round_trips_and_renders_with_its_noun_names() -> None:
    spec = _concept(subject_qualifier_texts=("로그인한",), verb_qualifier_texts=("결제 전에만",),
                    object_qualifier_texts=("배송 전인",), reason_node_nos=(21,), assumption_texts=("결제는 되돌릴 수 있다",),
                    assumption_node_nos=(22, 23), source_text="사용자 결정")
    assert ConceptSpec.from_json(spec.to_json()) == spec
    assert spec.to_json() == json.dumps(spec.to_dict(), sort_keys=True, ensure_ascii=False)
    assert spec.render_summary(NAMES) == "사용자 취소한다 주문, 결제 수단"
    body = spec.render_body(NAMES)
    assert body.splitlines()[0] == "Subject: 사용자 [3]"
    assert "Verb: 취소한다" in body and "Object: 주문 [4], 결제 수단 [9]" in body
    assert "Reason nodes: [21]" in body and "Assumption nodes: [22], [23]" in body and body.endswith("Source: 사용자 결정")
    assert spec.render_body(NAMES) == body
    # An intransitive verb names no object; a noun without a name renders as its number.
    alone = _concept(object_noun_nos=())
    assert alone.render_summary({}) == "[3] 취소한다" and "Object" not in alone.render_body({})


@pytest.mark.parametrize("overrides, said", [
    ({"subject_noun_nos": ()}, "subject_noun_nos needs at least 1"),
    ({"subject_noun_nos": (3, 3)}, "names a node twice"),
    ({"subject_noun_nos": (0,)}, "positive node number"),
    ({"object_noun_nos": (4, -1)}, "positive node number"),
    ({"object_noun_nos": "4"}, "list of node numbers"),
    ({"verb_text": " "}, "verb_text"),
    ({"reason_text": ""}, "reason_text"),
    ({"subject_qualifier_texts": ("",)}, "subject_qualifier_texts"),
    ({"assumption_texts": ("전제", " ")}, "assumption_texts"),
    ({"reason_node_nos": (5, 5)}, "names a node twice"),
    ({"assumption_node_nos": ("7",)}, "positive node number"),
    ({"source_text": "  "}, "source_text"),
])
def test_a_concept_spec_that_cannot_stand_is_refused(overrides: Dict[str, Any], said: str) -> None:
    with pytest.raises(StructuredSpecError, match=said):
        _concept(**overrides)


@pytest.mark.parametrize("kind, text, said", [
    (KIND_NOUN, "{not json", "no JSON text"),
    (KIND_NOUN, "[1]", "JSON object"),
    (KIND_NOUN, json.dumps({"term_text": "말", "number_tag": "singular", "definition_text": "뜻", "extra": 1}),
     "unknown fields"),
    (KIND_CONCEPT, json.dumps({"subject_noun_nos": [3], "verb_text": "본다"}), "reason_text"),
    ("verb", "{}", "kind_tag"),
])
def test_a_stored_spec_that_cannot_be_read_is_refused(kind: str, text: str, said: str) -> None:
    with pytest.raises(StructuredSpecError, match=said):
        spec_of(kind, text)


# ------------------------------------------------- what a new write may say


@pytest.mark.parametrize("verb", [
    "취소한다", "연결한다", "pre-sign", "re-exports", "stores", "가" * CONCEPT_VERB_MAX_CHARS,
    "하며", "그리고", "and",  # no language's endings or conjunctions are judged: any one word stands
    unicodedata.normalize("NFD", "취소한다"),
    unicodedata.normalize("NFD", "가" * CONCEPT_VERB_MAX_CHARS),  # the length is that of the composed text
])
@pytest.mark.parametrize("premises", [(), ("둘 다 연락된다", "The relay is reachable.")])
def test_a_single_word_verb_with_a_source_may_be_written_with_or_without_premise_sentences(
        verb: str, premises: Tuple[str, ...]) -> None:
    spec = _concept(verb_text=verb, source_text="시험 결정", assumption_texts=premises, assumption_node_nos=(22,))
    before = spec.to_json()
    spec.validate_for_write()
    assert spec.to_json() == before and spec.assumption_texts == premises


_NO_SPACES = "verb_text must be a single word with no spaces; put qualifiers in verb_qualifier_texts"
_NO_PUNCTUATION = "verb_text must be one plain verb without punctuation or clause separators"


@pytest.mark.parametrize("overrides, argument, said", [
    ({"source_text": None}, "source_text", "source_text is required on new concept writes"),
    ({"source_text": None, "assumption_texts": ("둘 다 연락된다",)}, "source_text", "source_text is required"),
    ({"verb_text": "가" * (CONCEPT_VERB_MAX_CHARS + 1)}, "verb_text", "at most 30 characters), not 31"),
    ({"verb_text": POLLUTED_VERB}, "verb_text", "at most 30 characters), not 63"),
    *(({"verb_text": f"읽고{space}쓴다"}, "verb_text", _NO_SPACES) for space in " \n\r\t\u00a0\u3000"),
    *(({"verb_text": verb}, "verb_text", _NO_SPACES) for verb in (
        "\n취소한다\n", "  연결한다  ", "취소한다 ", "\u3000취소한다", "다시 취소한다", "opens and wires", "제공하고 있다", unicodedata.normalize("NFD", "열어 둔다"))),
    *(({"verb_text": f"읽는다{mark}쓴다"}, "verb_text", _NO_PUNCTUATION)
      for mark in ".,·•;:/()[]{}?!&+—–，、；：（）【】「」『』！？"),
    # The marks a list of punctuation let through, the invisible ones among them, also at the word's end.
    *(({"verb_text": verb}, "verb_text", _NO_PUNCTUATION) for mark in "…ㆍ‧･|~_―／＋＆．。\"'《》\u200b\u2060"
      for verb in (f"읽고{mark}쓴다", f"쓴다{mark}")),
])
def test_a_new_write_is_refused_by_the_field_at_fault_and_the_spec_still_reads(
        overrides: Dict[str, Any], argument: str, said: str) -> None:
    spec = _concept(**{"source_text": "시험 결정", **overrides})
    before = spec.to_json()
    with pytest.raises(StructuredSpecError) as refused:
        spec.validate_for_write()
    assert refused.value.argument_name == argument
    assert str(refused.value).startswith(f"{argument} ") and said in str(refused.value)
    assert spec.to_json() == before and ConceptSpec.from_json(before) == spec


def test_the_length_of_the_verb_is_its_one_public_limit() -> None:
    assert CONCEPT_VERB_MAX_CHARS == 30
    assert [one for one in structured_specs.__all__ if one.startswith("CONCEPT_VERB")] == ["CONCEPT_VERB_MAX_CHARS"]


def test_a_row_stored_before_the_rule_reads_and_renders_as_it_did() -> None:
    """The old JSON is written by hand, with and without the fields an old row left out."""
    old = {"subject_noun_nos": [3], "object_noun_nos": [], "verb_text": POLLUTED_VERB, "reason_text": "옛 이유",
           "subject_qualifier_texts": [], "object_qualifier_texts": [], "verb_qualifier_texts": [], "reason_node_nos": [],
           "assumption_texts": ["옛 전제 하나", "옛 전제 둘"], "assumption_node_nos": [], "source_text": None}
    text = json.dumps(old, sort_keys=True, ensure_ascii=False)
    spec = spec_of(KIND_CONCEPT, text)
    assert isinstance(spec, ConceptSpec) and spec.to_json() == text
    assert spec.render_body(NAMES) == (f"Subject: 사용자 [3]\nVerb: {POLLUTED_VERB}\nReason: 옛 이유\n"
                                       "Assumption: 옛 전제 하나\nAssumption: 옛 전제 둘")
    short = spec_of(KIND_CONCEPT, json.dumps({"subject_noun_nos": [3], "verb_text": "본다", "reason_text": "이유"}))
    assert isinstance(short, ConceptSpec) and short.source_text is None and short.assumption_texts == ()
