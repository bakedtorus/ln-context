"""원본의 stage 를 대상의 정의에 맞추는 계산 — 값만 주고받는다."""

from __future__ import annotations

from dataclasses import replace
from typing import Any, Dict, Mapping, Optional

import pytest
from stage_definition_stage import definition_of, stage_id

from lncontext.body import product_stage_ids as ids
from lncontext.body.definition_templates import template_of
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.stage_definition import CustomText, StageDefinition
from lncontext.body.stage_definition_change import FormerNames
from lncontext.recovery.stage_matching import (
    QUESTION_FAULT,
    QUESTION_NAME_TAKEN,
    QUESTION_WORD,
    ROOT_WORD,
    AnswerRefused,
    StageAnswer,
    StageMatch,
    match_stages,
    read_answers,
)


def _former(definition: StageDefinition, **earlier: str) -> FormerNames:
    return FormerNames({**earlier, **{name: one for one, name in definition.names_by_stage_id().items()}}, {})


def _match(
    used: Any, source: Optional[StageDefinition], target: StageDefinition = PRODUCT_DEFINITION,
    answers: Optional[Mapping[str, StageAnswer]] = None, nestings: Any = (), former: Optional[FormerNames] = None,
) -> StageMatch:
    return match_stages(
        used=used, nestings=nestings, source=source, target=target, former=former or _former(target),
        base_revision_no=3, answers=answers or {},
    )


def korean() -> StageDefinition:
    """같은 chain 을 한국어로 부르는 정의 — 식별자는 제품의 것이다."""
    return replace(PRODUCT_DEFINITION, stages=tuple(
        one if one.stage_id == PRODUCT_DEFINITION.root_id() else replace(one, name=f"한글 {one.name}")
        for one in PRODUCT_DEFINITION.stages
    ))


def research() -> StageDefinition:
    return template_of("research").definition


def test_one_identity_with_another_name_is_the_same_stage() -> None:
    found = _match([ids.CONCEPT_ID, ids.STRUCTURE_ID, ids.IDEA_ID], korean())
    assert found.differing == {} and found.questions == () and not found.adds()
    assert found.definition is PRODUCT_DEFINITION


@pytest.mark.parametrize("change, field", [
    (lambda one: replace(one, kind=None), "kind"),
    (lambda one: replace(one, recursive=False), "recursion"),
])
def test_one_identity_with_another_meaning_differs_by_that_field(change: Any, field: str) -> None:
    source = replace(PRODUCT_DEFINITION, stages=tuple(
        change(one) if one.stage_id == ids.CONCEPT_ID else one for one in PRODUCT_DEFINITION.stages
    ))
    found = _match([ids.CONCEPT_ID, ids.STRUCTURE_ID], source)
    assert list(found.differing) == [ids.CONCEPT_ID]
    row = found.differing[ids.CONCEPT_ID].as_dict()
    assert [one["field_name"] for one in row["fields"]] == [field]
    assert row["stage_name"] == "concept" and row["source_name_text"] == "concept"


def test_another_transition_and_another_chain_differ_in_names_of_each_side() -> None:
    transitions: Dict[str, Any] = dict(PRODUCT_DEFINITION.transitions)
    transitions[ids.STRUCTURE_ID] = (ids.IMPLEMENTATION_ID,)
    source = replace(PRODUCT_DEFINITION, transitions=transitions)
    row = _match([ids.STRUCTURE_ID], source).differing[ids.STRUCTURE_ID].as_dict()
    assert row["fields"] == [{"field_name": "transitions", "source": ["implementation"], "target": ["behaviour"]}]

    apart = replace(PRODUCT_DEFINITION, transitions={**PRODUCT_DEFINITION.transitions, ids.BEHAVIOUR_ID: ()})
    chain = _match([ids.CONCEPT_ID], apart).differing[ids.CONCEPT_ID].as_dict()["fields"]
    assert [one["field_name"] for one in chain] == ["chain"]
    assert "integration" in chain[0]["target"] and "integration" not in chain[0]["source"]


def test_a_chain_partly_here_differs_and_is_not_added() -> None:
    source = research()
    first, second = source.stages[-2], source.stages[-1]
    target = replace(
        PRODUCT_DEFINITION, stages=(*PRODUCT_DEFINITION.stages, replace(second, name="끝")),
        transitions={
            **PRODUCT_DEFINITION.transitions, second.stage_id: (),
            PRODUCT_DEFINITION.root_id(): (*PRODUCT_DEFINITION.transitions[PRODUCT_DEFINITION.root_id()], second.stage_id),
        },
    )
    absent = next(one.stage_id for one in source.stages[1:]
                  if target.stage(one.stage_id) is None and _same_chain(source, one.stage_id, second.stage_id))
    found = _match([absent], source, target)
    assert found.differing[absent].fields[0]["field_name"] == "chain_partly_in_this_store"
    assert not found.adds() and first is not None


def _same_chain(definition: StageDefinition, one: str, other: str) -> bool:
    from lncontext.body.stage_chains import chains_of

    return any(one in chain and other in chain for chain in chains_of(definition.stage_ids(), definition.transitions))


def test_a_whole_chain_this_store_lacks_enters_and_the_rest_stands() -> None:
    source = research()
    question = next(one for one in source.stages if one.name == "question")
    found = _match([question.stage_id], source)
    assert found.questions == () and found.adds()
    assert set(found.change["added_stages"]) >= {"question", "method", "observation", "conclusion"}
    assert "idea" not in found.change["added_stages"]
    assert found.definition.roles == PRODUCT_DEFINITION.roles
    assert found.definition.chain_faults() == ()
    assert found.definition.transitions[question.stage_id] == source.transitions[question.stage_id]
    assert found.base_revision_no == 3


def test_a_name_another_stage_has_or_had_waits_for_another_name() -> None:
    source = research()
    question = next(one for one in source.stages if one.name == "question")
    renamed = replace(source, stages=tuple(
        replace(one, name="concept") if one.stage_id == question.stage_id else one for one in source.stages
    ))
    found = _match([question.stage_id], renamed)
    (asked,) = found.questions
    assert asked.kind == QUESTION_NAME_TAKEN and asked.source_names == ("concept",)
    assert not found.adds() and found.definition is PRODUCT_DEFINITION

    had = _match([question.stage_id], source, former=_former(PRODUCT_DEFINITION, question=ids.IDEA_ID))
    assert [one.kind for one in had.questions] == [QUESTION_NAME_TAKEN]

    answers = read_answers(
        {"concept": "new:물음"}, words=[question.stage_id], source=renamed, target=PRODUCT_DEFINITION, standing={},
    )
    settled = _match([question.stage_id], renamed, answers={one.source_word: one for one in answers})
    assert settled.questions == () and "물음" in settled.change["added_stages"]
    assert settled.definition.stage(question.stage_id).name == "물음"  # type: ignore[union-attr]


def test_words_without_identity_wait_and_an_answer_joins_them() -> None:
    found = _match(["concept", "structure"], None)
    (asked,) = found.questions
    assert asked.kind == QUESTION_WORD and asked.source_names == ("concept", "structure")
    answers = {
        "concept": StageAnswer("concept", ids.CONCEPT_ID), "structure": StageAnswer("structure", ids.STRUCTURE_ID),
    }
    joined = _match(["concept", "structure"], None, answers=answers)
    assert joined.questions == () and not joined.adds()
    assert joined.ids_by_word == {"concept": ids.CONCEPT_ID, "structure": ids.STRUCTURE_ID}


def test_new_words_enter_as_the_chain_the_source_shows() -> None:
    answers = {
        word: StageAnswer(word, stage_id(word), word) for word in ("기획", "집필", "퇴고")
    }
    shown = [(ROOT_WORD, "기획"), ("기획", "기획"), ("기획", "집필"), ("집필", "퇴고")]
    found = _match(["기획", "집필", "퇴고"], None, answers=answers, nestings=shown)
    assert found.questions == (), found.questions
    assert found.change["added_stages"] == ["기획", "집필", "퇴고"]
    assert found.definition.stage(stage_id("기획")).recursive is True  # type: ignore[union-attr]
    assert found.definition.transitions[stage_id("집필")] == (stage_id("퇴고"),)


def test_new_words_that_make_no_chain_are_a_question_not_a_definition() -> None:
    answers = {word: StageAnswer(word, stage_id(word), word) for word in ("기획", "집필", "그림")}
    shown = [(ROOT_WORD, "기획"), ("기획", "집필"), ("기획", "그림")]
    found = _match(["기획", "집필", "그림"], None, answers=answers, nestings=shown)
    assert {one.kind for one in found.questions} == {QUESTION_FAULT}
    assert any("chain_has_many_closings" in one.detail for one in found.questions)


def test_a_fault_that_stood_before_is_not_held_against_the_entering_chain() -> None:
    old = definition_of(("root", "division", "note"), {"root": ["division", "note"], "division": [], "note": ["note"]})
    assert old.chain_faults()
    question = next(one for one in research().stages if one.name == "question")
    found = _match([question.stage_id], research(), old)
    assert found.adds() and found.questions == ()


def test_a_custom_text_that_names_a_stage_this_store_lacks_does_not_enter() -> None:
    source = research()
    question = next(one for one in source.stages if one.name == "question")
    with_texts = replace(source, custom_texts={question.stage_id: CustomText(f"앞은 {{{ids.CONCEPT_ID}}} 이다", "0" * 16)})
    assert _match([question.stage_id], with_texts).definition.custom_texts[question.stage_id].text.startswith("앞은")
    stranger = replace(source, custom_texts={question.stage_id: CustomText(f"앞은 {{{stage_id('없음')}}} 이다", "0" * 16)})
    assert question.stage_id not in _match([question.stage_id], stranger).definition.custom_texts


def test_an_identity_its_source_does_not_define_differs() -> None:
    found = _match([ids.CONCEPT_ID], None)
    assert found.differing[ids.CONCEPT_ID].fields == ({"field_name": "not_defined_in_the_source"},)


@pytest.mark.parametrize("given, words, source, expected, actual", [
    ({"nothing": "concept"}, ["concept"], None, "concept", "nothing"),
    ({"concept": "nowhere"}, ["concept"], None, "structure", "nowhere"),
    ({"concept": "new:"}, ["concept"], None, "new:<name>", "new:"),
    ({"concept": "new:stg_0000000000"}, ["concept"], None, "new:<name>", "new:stg_0000000000"),
    ({"question": "concept"}, [], research(), "new:<name>", "concept"),
])
def test_a_wrong_answer_is_refused_with_what_it_may_be(
    given: Dict[str, str], words: Any, source: Optional[StageDefinition], expected: str, actual: str,
) -> None:
    with pytest.raises(AnswerRefused) as refused:
        read_answers(given, words=words, source=source, target=PRODUCT_DEFINITION, standing={})
    assert expected in refused.value.expected and refused.value.actual == actual


def test_a_new_answer_keeps_the_identity_its_word_had() -> None:
    standing = {"기획": StageAnswer("기획", stage_id("기획"), "기획")}
    (again,) = read_answers({"기획": "new:기획안"}, words=["기획"], source=None, target=PRODUCT_DEFINITION, standing=standing)
    assert again == StageAnswer("기획", stage_id("기획"), "기획안")
