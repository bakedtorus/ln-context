"""정의 값객체의 형태와 정규 JSON."""

from __future__ import annotations

import copy
import json

import pytest

from lncontext.body import product_stage_ids as ids
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.stage_chains import FAULT_ENTRY_COUNT
from lncontext.body.stage_definition import (
    StageDefinitionError,
    definition_from_document,
    definition_from_text,
    is_role_id,
    is_stage_id,
    new_role_id,
    new_stage_id,
)
from lncontext.body.stage_work import StageWork


def _document():  # type: ignore[no-untyped-def]
    return copy.deepcopy(PRODUCT_DEFINITION.document())


def test_the_product_ids_are_ids_and_unique() -> None:
    assert all(is_stage_id(one) for one in ids.PRODUCT_STAGE_IDS)
    assert all(is_role_id(one) for one in ids.PRODUCT_ROLE_IDS)
    assert len(set(ids.PRODUCT_STAGE_IDS)) == len(ids.PRODUCT_STAGE_IDS)
    assert PRODUCT_DEFINITION.stage_ids() == ids.PRODUCT_STAGE_IDS
    assert tuple(one.role_id for one in PRODUCT_DEFINITION.roles) == ids.PRODUCT_ROLE_IDS


def test_a_new_id_has_the_form_of_one() -> None:
    assert is_stage_id(new_stage_id()) and is_role_id(new_role_id())
    assert new_stage_id() != new_stage_id()


def test_the_product_definition_has_no_chain_fault() -> None:
    assert PRODUCT_DEFINITION.chain_faults() == ()
    assert PRODUCT_DEFINITION.closing_ids() == (
        ids.IDEA_REFLECTION_ID, ids.PROBE_REFLECTION_ID, ids.POTENTIAL_PROBLEM_REFLECTION_ID, ids.REFLECTION_ID,
        ids.NOUN_REFLECTION_ID,
    )


def test_the_product_table_judges_the_work_chain_as_before() -> None:
    work = StageWork(PRODUCT_DEFINITION.process_definition())
    assert work.work_stages() == (
        ids.CONCEPT_ID, ids.STRUCTURE_ID, ids.BEHAVIOUR_ID, ids.IMPLEMENTATION_ID, ids.INTEGRATION_ID, ids.REFLECTION_ID,
    )
    assert work.first_work_stage() == ids.CONCEPT_ID
    assert work.before_terminal_stages() == (ids.INTEGRATION_ID,)
    assert work.terminal_stages() == (ids.REFLECTION_ID,)
    assert work.design_stages() == (ids.CONCEPT_ID, ids.STRUCTURE_ID, ids.BEHAVIOUR_ID)


def test_the_canonical_text_round_trips_byte_for_byte() -> None:
    text = PRODUCT_DEFINITION.canonical_text()
    again = definition_from_text(text)
    assert again == PRODUCT_DEFINITION
    assert again.canonical_text() == text


def test_the_key_order_of_a_file_does_not_change_the_canonical_text() -> None:
    shuffled = json.dumps(_document(), sort_keys=True)
    assert definition_from_text(shuffled).canonical_text() == PRODUCT_DEFINITION.canonical_text()


def test_an_ending_out_of_place_is_a_fault_not_a_shape_error() -> None:
    document = _document()
    document["transitions"][ids.CONCEPT_ID] = [ids.CONCEPT_ID]
    definition = definition_from_document(document)
    assert FAULT_ENTRY_COUNT in {one.fault_tag for one in definition.chain_faults()}


def _broken(path, value):  # type: ignore[no-untyped-def]
    document = _document()
    target = document
    for step in path[:-1]:
        target = target[step]
    target[path[-1]] = value
    return document


@pytest.mark.parametrize(
    "document, saying",
    [
        (_broken(("format",), 2), "format 2"),
        (_broken(("extra",), 1), "unknown keys .'extra'."),
        (_broken(("stages",), []), "no stage"),
        (_broken(("stages", 5, "id"), "concept"), "is not a stage id"),
        (_broken(("stages", 5, "name"), "stg_probe"), "has the form of an id"),
        (_broken(("stages", 5, "name"), "idea"), "stage names repeat"),
        (_broken(("stages", 5, "name"), " idea2"), "no outer spaces"),
        (_broken(("stages", 5, "name"), "a\nb"), "unprintable"),
        (_broken(("stages", 5, "kind"), "era"), "unknown kind"),
        (_broken(("stages", 5, "reliability"), "sure"), "unknown reliability"),
        (_broken(("stages", 5, "recursive"), "yes"), "true or false"),
        (_broken(("stages", 0, "retired"), {"decision_no": 1, "goes_to": None}), "root stage cannot be retired"),
        (_broken(("stages", 5, "retired"), {"decision_no": 1, "goes_to": ids.POTENTIAL_PROBLEM_ID}), "not another stage in use"),
        (_broken(("stages", 5, "retired"), {"decision_no": True, "goes_to": None}), "has to be an integer"),
        (_broken(("transitions", ids.CONCEPT_ID), ["stg_0000000000"]), "no stage has the id"),
        (_broken(("transitions", "stg_0000000000"), []), "transition table and the stages differ"),
        (_broken(("transitions", ids.CONCEPT_ID), [ids.CONCEPT_ID, ids.CONCEPT_ID]), "repeat"),
        (_broken(("roles", 0, "writes"), [ids.PROJECT_ID]), "names the root stage"),
        (_broken(("roles", 0, "todo"), ["stg_0000000000"]), "no stage has the id"),
        (_broken(("roles", 0, "name"), "reviewer"), "role names repeat"),
        (_broken(("roles", 0, "id"), "designer"), "is not a role id"),
        (_broken(("consultation",), "soon"), "unknown consultation"),
        (_broken(("custom_texts", "stg_0000000000"), {"text": "x", "base_digest": "y"}), "custom_texts"),
    ],
)
def test_a_wrong_shape_is_refused_by_its_place(document, saying) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(StageDefinitionError, match=saying):
        definition_from_document(document)


def test_broken_json_is_refused() -> None:
    with pytest.raises(StageDefinitionError, match="not JSON"):
        definition_from_text("{")
