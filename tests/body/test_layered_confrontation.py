"""계층 대면의 조합 — 가짜 이웃·가짜 검색·가짜 표로 민다."""

from __future__ import annotations

import logging
from typing import Dict, List, Optional, Sequence, Tuple

import pytest

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
    INTEGRATION_ID,
    REFLECTION_ID,
    STRUCTURE_ID,
)
from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.confrontation_plan import (
    SECTION_ANCESTOR,
    SECTION_OPEN_REFLECTION,
    SECTION_SIBLING,
    SECTION_SIMILAR,
    ConfrontationPlan,
)
from lncontext.body.confrontation_result import ConfrontationResult
from lncontext.body.layered_confrontation import LayeredConfrontation
from lncontext.body.tree_neighbourhood import Neighbourhood
from lncontext.body.tree_state_row import TreeStateRow
from lncontext.body.tree_status import OPEN, RESOLVED

CONCEPT_PLAN = ConfrontationPlan(
    order=(SECTION_SIMILAR, SECTION_SIBLING, SECTION_ANCESTOR, SECTION_OPEN_REFLECTION),
    similar_stage_tags=(CONCEPT_ID, STRUCTURE_ID),
    open_reflection_stage_tags=(REFLECTION_ID,),
)
DESIGN_PLAN = ConfrontationPlan(
    order=(SECTION_ANCESTOR, SECTION_SIBLING, SECTION_SIMILAR),
    similar_stage_tags=(STRUCTURE_ID,),
)


def _hit(no: int, stage: str = CONCEPT_ID, ground: str = "vector") -> ConfrontationHit:
    return ConfrontationHit(
        item_no=no, gist=f"요지 {no}", excerpt="", stage_tag=stage, current_parent=1,
        similarity_ground=ground,
    )


class _Neighbourhood:
    def __init__(self, around: Neighbourhood) -> None:
        self._around = around

    def around(self, parent_no: Optional[int], stage_tag: str) -> Neighbourhood:
        return self._around


class _Search:
    """stage 집합마다 정해 둔 히트를 내고, 받은 stage 집합을 적는다."""

    def __init__(self, by_scope: Dict[Tuple[str, ...], Tuple[ConfrontationHit, ...]]) -> None:
        self._by_scope = by_scope
        self.scopes: List[Tuple[str, ...]] = []

    def search_in(
        self, gist: str, body: str, stage_tag: str, parent_ref: Optional[int],
        stage_tags: Sequence[str], role_ids: Sequence[str] = (),
    ) -> ConfrontationResult:
        scope = tuple(stage_tags)
        self.scopes.append(scope)
        hits = self._by_scope.get(scope, ())
        return ConfrontationResult(hits=hits, above_threshold=len(hits), boundary={"seen": 1})


def _rows(rows: Dict[int, TreeStateRow]):  # type: ignore[no-untyped-def]
    return rows.get


def _layered(plan: ConfrontationPlan, around: Neighbourhood, search: _Search,
             rows: Dict[int, TreeStateRow]) -> LayeredConfrontation:
    return LayeredConfrontation(
        lambda stage: plan if stage in (CONCEPT_ID, STRUCTURE_ID) else None,
        _Neighbourhood(around),  # type: ignore[arg-type]
        search,
        _rows(rows),
    )


def test_a_number_stands_in_one_section_and_numbers_are_the_union_in_plan_order() -> None:
    around = Neighbourhood(
        ancestors=(_hit(10, ground="ancestor"),),
        siblings=(_hit(11, STRUCTURE_ID, "sibling"),),
        bodied_nos=frozenset({10}),
    )
    search = _Search({(STRUCTURE_ID,): (_hit(11, STRUCTURE_ID), _hit(10), _hit(12, STRUCTURE_ID))})

    result = _layered(DESIGN_PLAN, around, search, {}).search("요지", "본문", STRUCTURE_ID, 10)

    assert [name for name, _ in result.sections] == list(DESIGN_PLAN.order)
    assert [hit.item_no for hit in result.hits] == [12]
    assert result.numbers() == (10, 11, 12)
    assert result.bodied_nos == frozenset({10})
    assert result.boundary == {"seen": 1}
    assert search.scopes == [(STRUCTURE_ID,)]


def test_open_reflections_keep_only_open_rows_after_every_other_section() -> None:
    around = Neighbourhood(ancestors=(), siblings=(), bodied_nos=frozenset())
    search = _Search({
        (CONCEPT_ID, STRUCTURE_ID): (_hit(20),),
        (REFLECTION_ID,): (_hit(30, REFLECTION_ID), _hit(31, REFLECTION_ID), _hit(20)),
    })
    rows = {
        30: TreeStateRow(item_no=30, state=OPEN, is_open_leaf=True),
        31: TreeStateRow(item_no=31, state=RESOLVED, close_no=31, close_basis="verdict"),
    }

    result = _layered(CONCEPT_PLAN, around, search, rows).search("요지", "본문", CONCEPT_ID, 1)

    sections = dict(result.sections)
    assert [hit.item_no for hit in sections[SECTION_OPEN_REFLECTION]] == [30]
    assert result.sections[-1][0] == SECTION_OPEN_REFLECTION
    assert result.numbers() == (20, 30)
    assert search.scopes == [(CONCEPT_ID, STRUCTURE_ID), (REFLECTION_ID,)]


def test_a_plan_without_the_open_reflection_section_makes_no_second_search() -> None:
    around = Neighbourhood(ancestors=(), siblings=(), bodied_nos=frozenset())
    search = _Search({})

    _layered(DESIGN_PLAN, around, search, {}).search("요지", "본문", STRUCTURE_ID, 1)

    assert search.scopes == [(STRUCTURE_ID,)]


def test_an_open_reflection_without_a_row_is_loud_and_left_out(caplog: pytest.LogCaptureFixture) -> None:
    around = Neighbourhood(ancestors=(), siblings=(), bodied_nos=frozenset())
    search = _Search({(REFLECTION_ID,): (_hit(40, REFLECTION_ID),)})

    with caplog.at_level(logging.ERROR):
        result = _layered(CONCEPT_PLAN, around, search, {}).search("요지", "본문", CONCEPT_ID, 1)

    assert dict(result.sections)[SECTION_OPEN_REFLECTION] == ()
    assert any("no row for node 40" in record.getMessage() for record in caplog.records)


def test_a_stage_without_a_plan_is_refused_loudly() -> None:
    around = Neighbourhood(ancestors=(), siblings=(), bodied_nos=frozenset())
    layered = _layered(DESIGN_PLAN, around, _Search({}), {})

    assert layered.covers(STRUCTURE_ID) and not layered.covers(INTEGRATION_ID)
    with pytest.raises(ValueError):
        layered.search("요지", "본문", INTEGRATION_ID, 1)
