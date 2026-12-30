"""물러난 stage — 새 쓰기의 거절, 닫는 예외, 남은 열린 일, 설명과 선언에서 빠짐, 되돌림."""

from __future__ import annotations

import re
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, Iterator

import pytest
from stage_definition_stage import lay
from surface_stage import CONCEPT, STRUCTURE, SurfaceStage

from lncontext.body import product_stage_ids as ids
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.retirement import Retirement
from lncontext.body.stage_definition import StageDefinition
from lncontext.interface_text import ROOT_NODE_NO
from lncontextservice.surface.refusal_manual import case_paragraph
from lncontextservice.surface.tool_catalog import build_catalog, default_catalog

GONE, CLOSING = "potential_problem", "potential_problem_reflection"


def _in_use(definition: StageDefinition) -> StageDefinition:
    """물러나기 전의 정의 — 그 stage 를 설계자가 쓴다."""
    return replace(
        definition,
        stages=tuple(replace(one, retirement=None) for one in definition.stages),
        roles=tuple(
            replace(one, writes=(*one.writes, ids.POTENTIAL_PROBLEM_ID)) if one.role_id == ids.DESIGNER_ID else one
            for one in definition.roles
        ),
    )


DECISION = 11


def _retired(definition: StageDefinition, goes_to: Any = ids.REFLECTION_ID) -> StageDefinition:
    """제품의 정의처럼 — 물러난 stage 를 쓰는 역할이 없다. 근거 번호만 이 시험의 것이다."""
    return replace(
        definition, roles=PRODUCT_DEFINITION.roles, stages=tuple(
            replace(one, retirement=Retirement(DECISION, goes_to)) if one.stage_id == ids.POTENTIAL_PROBLEM_ID else one
            for one in definition.stages
        ),
    )


@pytest.fixture
def path(tmp_path: Path) -> str:
    return str(tmp_path / "store.sqlite3")


@pytest.fixture
def stage(path: str) -> Iterator[SurfaceStage]:
    built = SurfaceStage(path, initial_definition=_in_use(PRODUCT_DEFINITION))
    try:
        yield built
    finally:
        built.close()


def _refusal(answer: Dict[str, Any], argument: str) -> Dict[str, Any]:
    assert answer["ok"] is False, answer
    [fault] = answer["rejection"]["faults"]
    assert fault["manual_text"] == case_paragraph("stage_retired")
    assert (fault["argument_name"], fault["actual"], fault["decision_no"]) == (argument, GONE, DECISION)
    return dict(fault)


def _declare(stage: SurfaceStage, *names: str) -> Dict[str, Any]:
    answer = stage.write.declare_roles({"role_names": list(names)})
    assert answer["ok"], answer
    return dict(answer["result"])


@pytest.mark.parametrize("role", ["designer", "implementer", "reviewer", None])
def test_a_draft_on_it_is_refused_whatever_the_role_is(stage: SurfaceStage, path: str, role: Any) -> None:
    open_one = stage.number_of("남은 문제", GONE, ROOT_NODE_NO)
    lay(path, _retired)
    if role is not None:
        _declare(stage, role)
    for parent in (ROOT_NODE_NO, open_one):
        assert _refusal(stage.draft("새 문제", GONE, parent), "stage_name")["expected"] == ["reflection"]


def test_a_draft_opened_before_it_retired_cannot_be_committed_on_it(stage: SurfaceStage, path: str) -> None:
    opened = stage.draft("문제", GONE, ROOT_NODE_NO)["result"]["draft_no"]
    before = stage.read.get_subtree({"subtree_root_no": 0})["result"]["rows"]
    lay(path, _retired)
    _refusal(stage.write.commit_draft({"draft_no": opened, "parent_no": 0}), "stage_name")
    _refusal(stage.write.modify_and_commit_draft({
        "draft_no": opened, "parent_no": 0, "summary_text": "문제", "body_text": "문제의 본문", "stage_name": GONE,
    }), "stage_name")
    assert stage.read.get_subtree({"subtree_root_no": 0})["result"]["rows"] == before


def test_a_leaf_does_not_move_onto_it_and_one_on_it_is_closed_not_moved(stage: SurfaceStage, path: str) -> None:
    idea = stage.number_of("구상", "idea", ROOT_NODE_NO, body="구상의 본문")
    left = stage.number_of("남은 문제", GONE, ROOT_NODE_NO, body="남은 문제의 본문")
    lay(path, _retired)

    def move(node_no: int, stage_tag: str) -> Dict[str, Any]:
        return dict(stage.write.move_leaf_to_other_stage({
            "node_no": node_no, "new_parent_no": 0, "expected_body_text": stage.body_of(node_no),
            "reason_text": "자리를 바꾼다", "new_stage_name": stage_tag,
        }))

    _refusal(move(idea, GONE), "new_stage_name")
    [fault] = move(left, "idea")["rejection"]["faults"]
    assert fault["arguments"] == {"stage_name": CLOSING, "parent_no": left}


def test_an_open_node_on_it_is_closed_by_its_own_closing_stage(stage: SurfaceStage, path: str) -> None:
    left = stage.number_of("남은 문제", GONE, ROOT_NODE_NO)
    lay(path, _retired)
    closed = stage.plant("살펴본 결과", CLOSING, left, verdict="done")
    assert closed["ok"], closed
    assert stage.read.get_nodes({"node_nos": [left]})["result"]["entries"][0]["item"]["node_state"].get("state_tag") != "open"


def test_a_closing_stage_retired_with_it_still_closes_what_is_left(stage: SurfaceStage, path: str) -> None:
    left = stage.number_of("남은 문제", GONE, ROOT_NODE_NO)
    both = {ids.POTENTIAL_PROBLEM_ID, ids.POTENTIAL_PROBLEM_REFLECTION_ID}
    lay(path, lambda definition: replace(definition, stages=tuple(
        replace(one, retirement=Retirement(11272, ids.REFLECTION_ID)) if one.stage_id in both else one
        for one in definition.stages
    )))
    assert stage.plant("살펴본 결과", CLOSING, left, verdict="done")["ok"]


def test_with_no_stage_to_go_to_the_refusal_names_none(stage: SurfaceStage, path: str) -> None:
    lay(path, lambda definition: _retired(definition, None))
    assert _refusal(stage.draft("새 문제", GONE, ROOT_NODE_NO), "stage_name")["expected"] == []


def test_the_open_nodes_left_are_work_of_the_role_that_writes_where_it_goes(stage: SurfaceStage, path: str) -> None:
    left = [stage.number_of(f"남은 문제 {one}", GONE, ROOT_NODE_NO) for one in range(3)]
    stage.plant("닫은 결과", CLOSING, left[2], verdict="done")
    lay(path, _retired)
    expected = {
        "stage_tag": GONE, "goes_to_stage_tag": "reflection", "closing_stage_tag": CLOSING, "decision_no": DECISION,
        "open_count": 2,
        "open_nos": f"{left[0]}-{left[1]}",
    }
    assert stage.read.get_waiting_work({})["result"]["retired_work"] == [expected]
    _declare(stage, "reviewer")
    assert stage.read.get_waiting_work({})["result"]["retired_work"] == [expected]
    _declare(stage, "implementer")
    assert "retired_work" not in stage.read.get_waiting_work({})["result"]


def _described(stage: SurfaceStage) -> Dict[str, str]:
    return {one.name: one.description for one in build_catalog(stage.assembly)}


def test_it_is_spoken_of_until_nothing_on_it_is_open(stage: SurfaceStage, path: str) -> None:
    left = stage.number_of("남은 문제", GONE, ROOT_NODE_NO)
    lay(path, _retired)
    spoken = _described(stage)
    assert f"{GONE} → {{{GONE}, {CLOSING}}}" in spoken["create_draft"]
    assert CLOSING in _declare(stage, "reviewer")["writing_stage_names"]

    assert stage.plant("살펴본 결과", CLOSING, left, verdict="done")["ok"]
    for name, description in _described(stage).items():
        assert GONE not in description, name
    declared = _declare(stage, "reviewer")
    assert not any(GONE in one for key in declared if key.endswith("_stage_names") for one in declared[key])
    unknown = stage.draft("모르는", "no_such_stage", ROOT_NODE_NO)["rejection"]["faults"][0]
    assert not any(GONE in one for one in unknown["expected"])


def test_the_closed_record_is_still_read_and_searched_by_its_name(stage: SurfaceStage, path: str) -> None:
    left = stage.number_of("나비가 꽃을 옮긴다", GONE, ROOT_NODE_NO, body="나비가 꽃을 옮긴다는 기록")
    stage.plant("살펴본 결과", CLOSING, left, verdict="done")
    lay(path, _retired)
    found = stage.read.retrieve_nodes({"query_text": "나비가 꽃을 옮긴다", "stage_names": [GONE]})["result"]
    assert found["node_nos"] == [left]
    item = stage.read.get_nodes({"node_nos": [left]})["result"]["entries"][0]["item"]
    assert item["stage_tag"] == GONE and item["reliability_level_tag"] == "unconfirmed"


def test_taking_the_retirement_back_opens_it_again(stage: SurfaceStage, path: str) -> None:
    lay(path, _retired)
    assert stage.draft("새 문제", GONE, ROOT_NODE_NO)["ok"] is False
    lay(path, _in_use)
    _declare(stage, "designer")
    assert stage.draft("새 문제", GONE, ROOT_NODE_NO)["ok"]


def test_a_stage_refusal_never_offers_the_retired_stage(stage: SurfaceStage, path: str) -> None:
    lay(path, _retired)
    fault = stage.draft("구조", STRUCTURE, ROOT_NODE_NO)["rejection"]["faults"][0]
    assert GONE not in fault["expected"] and CONCEPT not in fault["expected"]


def test_the_product_s_descriptions_and_its_code_do_not_name_it() -> None:
    for spec in default_catalog():
        assert GONE not in spec.description, spec.name
    source = Path(__file__).resolve().parents[2] / "src"
    named = [
        path.relative_to(source).as_posix() for path in sorted(source.rglob("*.py"))
        if re.search(r"[\"'`]potential_problem[\"'`]", path.read_text(encoding="utf-8"))
    ]
    # 이름은 제품의 정의 하나에만 있다.
    assert named == ["lncontext/body/product_stages.py"]
