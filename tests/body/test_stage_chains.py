"""chain 의 자리 규칙 — 순수 판정을 표로 민다."""

from __future__ import annotations

from typing import Dict, Tuple

import pytest

from lncontext.body import product_stage_ids as ids
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.product_stages import PRODUCT_DEFINITION, is_product, product_process_definition
from lncontext.body.stage_chains import (
    FAULT_BACKWARD,
    FAULT_CLOSING_RECURSES,
    FAULT_CLOSING_UNREACHED,
    FAULT_DECISION_NOT_RECURSIVE,
    FAULT_ENTRY_COUNT,
    FAULT_KIND_COUNT,
    FAULT_KIND_PLACE,
    FAULT_MANY_CLOSINGS,
    FAULT_NO_CLOSING,
    FAULT_RECURSION,
    chain_faults,
    chains_of,
)
from lncontext.body.stage_kinds import declared_kinds, kinds_by_position

ORDER: Tuple[str, ...] = ("root", "era", "plan", "check", "end", "note", "note end")
TABLE: Dict[str, Tuple[str, ...]] = {
    "root": ("era", "note"),
    "era": ("plan",),
    "plan": ("check", "plan"),
    "check": ("end",),
    "end": (),
    "note": ("note", "note end"),
    "note end": (),
}
KINDS = {"era": "division", "plan": "decision", "check": "proof"}
RECURSIVE = {"plan", "note"}


def _faults(order=ORDER, table=None, kinds=None, recursive=RECURSIVE):  # type: ignore[no-untyped-def]
    table = TABLE if table is None else table
    declared = declared_kinds(KINDS if kinds is None else kinds, order)
    return {(one.fault_tag, one.stage_tags) for one in chain_faults(order, table, declared, recursive)}


def test_the_chains_are_the_connected_stages_without_the_root() -> None:
    assert chains_of(ORDER, TABLE) == (("era", "plan", "check", "end"), ("note", "note end"))


def test_a_definition_in_place_has_no_fault() -> None:
    assert _faults() == set()


@pytest.mark.parametrize(
    "change, expected",
    [
        ({"note": ("note", "note end", "note second"), "note second": ()}, (FAULT_MANY_CLOSINGS, ("note end", "note second"))),
        ({"note": ("note", "note end"), "note end": ("note",)}, (FAULT_NO_CLOSING, ("note", "note end"))),
        ({"note end": ("note",)}, (FAULT_BACKWARD, ("note", "note end"))),
        ({"root": ("era", "note", "note end")}, (FAULT_ENTRY_COUNT, ("note", "note end"))),
        ({"root": ("era",)}, (FAULT_ENTRY_COUNT, ())),
        ({"plan": ("check",)}, (FAULT_RECURSION, ("plan",))),
        ({"check": ("end", "check")}, (FAULT_RECURSION, ("check",))),
        ({"note end": ("note end",)}, (FAULT_CLOSING_RECURSES, ("note end",))),
    ],
)
def test_a_table_out_of_place_is_named(change, expected) -> None:  # type: ignore[no-untyped-def]
    table = {**TABLE, **change}
    order = (*ORDER, "note second") if "note second" in table else ORDER
    assert expected in _faults(order, table)


def test_a_stage_that_never_reaches_the_closing_is_named() -> None:
    # A two stage loop has a way on, so it is no end, and it still never reaches the closing.
    order = (*ORDER, "loop a", "loop b")
    table = {**TABLE, "note": ("note", "note end", "loop a"), "loop a": ("loop b",), "loop b": ("loop a",)}
    assert (FAULT_CLOSING_UNREACHED, ("loop a", "loop b")) in _faults(order, table)


@pytest.mark.parametrize(
    "kinds, expected",
    [
        ({**KINDS, "note": "decision"}, (FAULT_KIND_PLACE, ("note",))),  # no division above it
        ({"plan": "division", "check": "proof"}, (FAULT_KIND_PLACE, ("plan",))),  # not right under the root
        ({**KINDS, "end": "division"}, (FAULT_KIND_COUNT, ("era", "end"))),
        ({"era": "division", "plan": "proof"}, (FAULT_KIND_PLACE, ("plan",))),  # not the closing's parent
        ({"era": "division", "plan": "decision", "check": "decision"}, (FAULT_KIND_COUNT, ("plan", "check"))),
        ({**KINDS, "note end": "proof"}, (FAULT_KIND_PLACE, ("note end",))),
    ],
)
def test_a_kind_out_of_place_is_named(kinds, expected) -> None:  # type: ignore[no-untyped-def]
    assert expected in _faults(kinds=kinds)


def test_a_decision_that_does_not_recurse_is_named() -> None:
    assert (FAULT_DECISION_NOT_RECURSIVE, ("plan",)) in _faults(recursive={"note"})


def test_the_kinds_by_position_of_an_old_work_chain_are_the_declared_ones() -> None:
    """이행이 옛 정의에 채우는 성격은 위치에서 얻은 것이다 — 작업 chain 만 있는 표면 선언과 같다."""
    work = [one for one in PRODUCT_DEFINITION.stages if one.stage_id in (
        ids.PROJECT_ID, ids.GENERATION_ID, ids.CONCEPT_ID, ids.STRUCTURE_ID, ids.BEHAVIOUR_ID, ids.IMPLEMENTATION_ID,
        ids.INTEGRATION_ID, ids.REFLECTION_ID,
    )]
    order = [one.stage_id for one in work]
    table = {one: [child for child in PRODUCT_DEFINITION.transitions[one] if child in order] for one in order}
    kinds = kinds_by_position(order, table, frozenset({ids.REFLECTION_ID}))
    assert kinds == {one.stage_id: frozenset({one.kind}) for one in work if one.kind is not None}


def test_a_definition_of_other_kinds_is_another_definition() -> None:
    product = product_process_definition()
    table = {tag: product.allowed_from(tag) for tag in product.chain_order()}
    other = ProcessDefinition(
        product.chain_order(), table, disposition_tags=product.disposition_tags(),
        unconfirmed_tags=product.unconfirmed_tags(), observed_tags=product.observed_tags(),
        stage_kinds={ids.GENERATION_ID: "division", ids.CONCEPT_ID: "decision"},
    )
    assert is_product(product) and not is_product(other)


def test_an_unknown_kind_and_a_stranger_stage_are_loud() -> None:
    with pytest.raises(ValueError, match="unknown stage kind"):
        ProcessDefinition(ORDER, TABLE, stage_kinds={"era": "age"})
    with pytest.raises(ValueError, match="outside the vocabulary.*'nope'"):
        ProcessDefinition(ORDER, TABLE, stage_kinds={"nope": "division"})


def test_a_closing_that_recurses_is_loud_at_construction() -> None:
    with pytest.raises(ValueError, match="closing stage cannot stand under itself.*'note end'"):
        ProcessDefinition(
            ORDER, {**TABLE, "note end": ("note end",)},
            disposition_tags=("end", "note end"), stage_kinds=KINDS,
        )
