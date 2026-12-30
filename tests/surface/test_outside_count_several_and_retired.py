"""Review evidence for the design: the outside count over several open outside
reflections, and a retired one leaving the count.

The count's cases are none, several, taken over and retired; the other tests assert one reflection
and the taken-over case. Here two integrations under one concept each carry an open outside reflection: the concept
counts 2 and each integration 1. Then one of them is superseded by a newer reflection under the same integration
answered within_decision (on a reason reflection written before it), and the count falls to 1 on the concept and goes from that integration.
"""

from __future__ import annotations

from typing import Any, Iterator

import pytest
from surface_stage import BEHAVIOUR, CONCEPT, IMPLEMENTATION, INTEGRATION, STRUCTURE, SurfaceStage
from test_items_and_closing import _node, _review


@pytest.fixture()
def stage(tmp_path: Any) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _integration(stage: SurfaceStage, concept: int, name: str) -> int:
    structure = stage.number_of(f"{name}의 구조", STRUCTURE, concept)
    behaviour = stage.number_of(f"{name}의 동작", BEHAVIOUR, structure)
    implementation = stage.number_of(f"{name}의 구현", IMPLEMENTATION, behaviour)
    return stage.number_of(f"{name}의 시험", INTEGRATION, implementation)


def _count(stage: SurfaceStage, node_no: int) -> int:
    return int(_node(stage, node_no)["node_state"].get("outside_open_count", 0))


def test_several_open_outside_reflections_are_counted_and_a_retired_one_leaves_the_count(stage: SurfaceStage) -> None:
    concept = stage.number_of("결정", CONCEPT)
    first = _integration(stage, concept, "갑")
    second = _integration(stage, concept, "을")
    one = _review(stage, first, "+α 문제 하나", tag="outside_decision")["result"]["node_no"]
    _review(stage, second, "+α 문제 둘", tag="outside_decision")
    assert (_count(stage, concept), _count(stage, first), _count(stage, second)) == (2, 1, 1)

    reason = _review(stage, first, "+α 문제 하나는 결정 안이다", tag="within_decision", decision_no=concept)
    newer = _review(stage, first, "+α 문제 하나를 범위 안으로", tag="within_decision", decision_no=concept)
    assert reason["ok"] and newer["ok"], (reason, newer)
    newer_no = newer["result"]["node_no"]
    stage._bodies[one] = _node(stage, one)["body_text"]  # noqa: SLF001 — the expected bodies the supersede checks
    stage._bodies[newer_no] = _node(stage, newer_no)["body_text"]  # noqa: SLF001
    replaced = stage.supersede(one, newer_no, reason["result"]["node_no"])
    assert replaced["ok"], replaced
    assert _node(stage, one) is not None
    assert (_count(stage, concept), _count(stage, first), _count(stage, second)) == (1, 0, 1)
