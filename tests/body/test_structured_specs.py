"""the pure leaf ``structured_specs`` — NounSpec and ConceptSpec checks, canonical JSON, rendering.

Every refusal is built inside the test: blank texts, an unknown number tag, a singular naming a
singular, no subject, a blank reason, repeated or non-positive node numbers, unknown fields and broken JSON.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any, Dict

import pytest

from lncontext.body import structured_specs
from lncontext.body.structured_specs import (KIND_CONCEPT, KIND_NOUN, NUMBER_PLURAL, NUMBER_SINGULAR, NUMBER_TAGS,
                                              ConceptSpec, NounSpec, StructuredSpecError, spec_of)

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
    assert imported <= {"__future__", "json", "dataclasses", "typing"}, imported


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
