"""축 없이 닫음 node 의 본문만 나가는 응답이 없다 — 본문 대조의 거절과 상류 보고서의 조각."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Mapping, Tuple

import pytest
from surface_stage import BEHAVIOUR, CONCEPT, IMPLEMENTATION, INTEGRATION, REFLECTION, STRUCTURE, SurfaceStage
from test_reflection_axis import BODIES, _chain
from test_upstream_report import add_revision, all_pieces, entries, report, texts

from lncontextservice.surface.tool_catalog import build_catalog

INVENTED = "읽지 않고 지어낸 본문"
AXIS = tuple(BODIES[one] for one in (CONCEPT, STRUCTURE, BEHAVIOUR))


@pytest.fixture
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _rows(stage: SurfaceStage) -> Dict[str, List[Any]]:
    """저장소의 모든 표의 모든 행 — 거절 앞뒤를 견준다."""
    with closing(sqlite3.connect(str(stage.assembly.database_path()))) as db:
        tables = [row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        assert {"item_revision", "derivation", "citation"} <= set(tables)
        return {one: sorted(map(repr, db.execute(f"SELECT * FROM {one}"))) for one in tables}


Case = Callable[[SurfaceStage, Mapping[str, int], str], Dict[str, Any]]


def _move_subtree(stage: SurfaceStage, chain: Mapping[str, int], body: str) -> Dict[str, Any]:
    return {"node_no": chain[REFLECTION], "new_parent_no": chain[INTEGRATION], "expected_body_text": body, "reason_text": "옮긴다"}


def _move_leaf(stage: SurfaceStage, chain: Mapping[str, int], body: str) -> Dict[str, Any]:
    return {**_move_subtree(stage, chain, body), "new_stage_name": REFLECTION}


def _split(stage: SurfaceStage, chain: Mapping[str, int], body: str) -> Dict[str, Any]:
    return {
        "node_no": chain[REFLECTION], "expected_body_text": body,
        **{f"{part}_{name}": value for part in ("successor", "sibling") for name, value in (
            ("summary_text", f"{part} 요지"), ("addition_text", "더한 글"), ("chunk_texts", [body]))},
    }


def _supersede_target(stage: SurfaceStage, chain: Mapping[str, int], body: str) -> Dict[str, Any]:
    newer = stage.number_of("새 반성", REFLECTION, chain[INTEGRATION], body="새 반성의 글")
    return {
        "node_no": chain[REFLECTION], "leaf_no": newer, "target_expected_body_text": body,
        "successor_expected_body_text": "새 반성의 글", "reason_no": newer,
    }


def _supersede_successor(stage: SurfaceStage, chain: Mapping[str, int], body: str) -> Dict[str, Any]:
    older = stage.number_of("옛 반성", REFLECTION, chain[INTEGRATION], body="옛 반성의 글")
    return {
        "node_no": older, "leaf_no": chain[REFLECTION], "target_expected_body_text": "옛 반성의 글",
        "successor_expected_body_text": body, "reason_no": chain[REFLECTION],
    }


def _followup(stage: SurfaceStage, chain: Mapping[str, int], body: str) -> Dict[str, Any]:
    follow = stage.number_of("이어받은 동작", BEHAVIOUR, chain[STRUCTURE], cited=[chain[REFLECTION]])
    return {
        "reflection_no": chain[REFLECTION], "followup_no": follow, "reflection_expected_body_text": body,
        "followup_expected_body_text": stage.body_of(follow),
    }


# 문과 그 문의 본문 인자 — 닫음 node 가 설 수 있는 것 전부다.
CASES: Dict[Tuple[str, str], Tuple[Case, str]] = {
    ("move_subtree_if_none_resolved", "expected_body_text"): (_move_subtree, "reviewer"),
    ("move_leaf_to_other_stage", "expected_body_text"): (_move_leaf, "reviewer"),
    ("split_node_by_chunks", "expected_body_text"): (_split, "reviewer"),
    ("supersede_node_by_newer_leaf", "target_expected_body_text"): (_supersede_target, "reviewer"),
    ("supersede_node_by_newer_leaf", "successor_expected_body_text"): (_supersede_successor, "reviewer"),
    ("mark_citation_as_reflection_followup", "reflection_expected_body_text"): (_followup, "designer"),
}
# 닫음 node 가 설 수 없는 본문 인자 — 컨셉을 옮기는 문의 컨셉과, 결론을 이어받는 뒤의 node.
NEVER_A_CLOSING = {
    ("move_concept_subtree", "expected_body_text"), ("mark_citation_as_reflection_followup", "followup_expected_body_text"),
}


def test_every_argument_that_takes_a_current_body_is_in_this_table(stage: SurfaceStage) -> None:
    found = {
        (spec.name, name) for spec in build_catalog(stage.assembly)
        for name in (one.name for one in spec.shape.fields()) if name.endswith("expected_body_text")
    }
    assert found == set(CASES) | NEVER_A_CLOSING


@pytest.mark.parametrize("door", sorted(CASES), ids="-".join)
def test_a_wrong_body_of_a_reflection_is_sent_to_the_door_that_gives_its_axis(
    stage: SurfaceStage, door: Tuple[str, str],
) -> None:
    tool, argument = door
    build, role = CASES[door]
    chain = _chain(stage)
    arguments = build(stage, chain, INVENTED)
    stage.new_reading_context()
    stage.write.declare_roles({"role_names": [role]})
    before = _rows(stage)
    answer = getattr(stage.write, tool)(arguments)
    assert not answer["ok"]
    [fault] = [one for one in answer["rejection"]["faults"] if one["code"] == "USE_OTHER_TOOL"]
    assert fault["tool"] == "get_nodes" and fault["arguments"] == {"node_nos": [chain[REFLECTION]]}
    assert argument in fault["detail"] and "no revision of it" in fault["detail"]
    assert BODIES[REFLECTION] not in str(answer)
    assert _rows(stage) == before
    given = getattr(stage.read, fault["tool"])(fault["arguments"])
    said = str(given)
    assert BODIES[REFLECTION] in said and all(one in said for one in AXIS)


def test_the_call_goes_through_with_the_body_read_there(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    arguments = _followup(stage, chain, INVENTED)
    stage.write.declare_roles({"role_names": ["designer"]})
    fault = stage.write.mark_citation_as_reflection_followup(arguments)["rejection"]["faults"][0]
    read = stage.read.get_nodes(fault["arguments"])["result"]["entries"][0]["item"]["body_text"]
    answer = stage.write.mark_citation_as_reflection_followup({**arguments, "reflection_expected_body_text": read})
    assert answer["ok"], answer


def test_an_older_revision_is_told_apart_from_an_invented_text(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    stage.write.declare_roles({"role_names": ["reviewer"]})
    add_revision(stage, chain[REFLECTION], "modify", "고쳐 쓴 반성의 글")
    answer = stage.write.move_subtree_if_none_resolved(_move_subtree(stage, chain, stage_body := BODIES[REFLECTION]))
    [fault] = [one for one in answer["rejection"]["faults"] if one["code"] == "USE_OTHER_TOOL"]
    assert "its revision 1" in fault["detail"] and "now at revision 2" in fault["detail"]
    assert "고쳐 쓴 반성의 글" not in str(answer) and stage_body not in str(answer)


@pytest.mark.parametrize("tag", [CONCEPT, STRUCTURE, BEHAVIOUR, IMPLEMENTATION, INTEGRATION])
def test_a_node_that_closes_nothing_still_gives_its_current_body(stage: SurfaceStage, tag: str) -> None:
    chain = _chain(stage)
    stage.write.declare_roles({"role_names": ["designer", "implementer", "reviewer"]})
    answer = stage.write.move_subtree_if_none_resolved({
        "node_no": chain[tag], "new_parent_no": chain[CONCEPT], "expected_body_text": INVENTED, "reason_text": "옮긴다",
    })
    [fault] = [one for one in answer["rejection"]["faults"] if one.get("argument_name") == "expected_body_text"]
    assert fault["code"] == "FIX_ARGUMENT" and fault["expected"] == stage.body_of(chain[tag])
    assert fault["matched_revision_ordinal"] is None


def test_a_closing_of_a_chain_without_decisions_still_gives_its_current_body(stage: SurfaceStage) -> None:
    idea = stage.number_of("구상", "idea", 0)
    closing_no = stage.number_of("구상의 닫음", "idea_reflection", idea, body="구상을 닫는 글")
    stage.write.declare_roles({"role_names": ["reviewer"]})
    answer = stage.write.move_subtree_if_none_resolved({
        "node_no": closing_no, "new_parent_no": idea, "expected_body_text": INVENTED, "reason_text": "옮긴다",
    })
    [fault] = [one for one in answer["rejection"]["faults"] if one.get("argument_name") == "expected_body_text"]
    assert fault["expected"] == "구상을 닫는 글"


# ------------------------------------------------------------------ 상류 보고서


@pytest.mark.parametrize("char_max", [1000, 1500, 2000, 3000, 6000])
def test_no_piece_gives_the_reflection_before_its_axis(stage: SurfaceStage, char_max: int) -> None:
    chain = _chain(stage, "", 600)
    pieces = all_pieces(stage, chain[REFLECTION], char_max=char_max)
    order = [item["node_no"] for piece in pieces for item in piece["items"] if item["item_tag"] == "text"]
    first = {node: order.index(node) for node in order}
    assert all(first[chain[one]] < first[chain[REFLECTION]] for one in (CONCEPT, STRUCTURE, BEHAVIOUR))
    last = {node: len(order) - 1 - order[::-1].index(node) for node in order}
    assert all(last[chain[one]] < first[chain[REFLECTION]] for one in (CONCEPT, STRUCTURE, BEHAVIOUR))
    assert texts(pieces) == {(chain[one], 1): stage.body_of(chain[one]) for one in (REFLECTION, BEHAVIOUR, STRUCTURE, CONCEPT)}
    assert pieces[-1]["complete_flag"] is True


def test_its_entry_still_stands_first_and_what_it_cites_stands_after_the_axis(stage: SurfaceStage) -> None:
    other = _chain(stage, " 다른")
    chain = _chain(stage)
    reflection = stage.number_of("인용한 반성", REFLECTION, chain[INTEGRATION], body="인용한 반성의 글", cited=[other[STRUCTURE]])
    pieces = all_pieces(stage, reflection)
    assert next(iter(entries(pieces))) == reflection
    order = [node for node, _ in texts(pieces)]
    assert order.index(reflection) > max(order.index(chain[one]) for one in (CONCEPT, STRUCTURE, BEHAVIOUR))
    assert set(order) == {reflection, other[STRUCTURE], *(chain[one] for one in (CONCEPT, STRUCTURE, BEHAVIOUR))}


def test_a_node_that_closes_nothing_keeps_its_text_first(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    items = report(stage, node_no=chain[INTEGRATION])["items"]
    assert [item["node_no"] for item in items[:2]] == [chain[INTEGRATION]] * 2
    assert [item["item_tag"] for item in items[:2]] == ["entry", "text"]


def test_a_reflection_whose_older_texts_stand_comes_once(stage: SurfaceStage) -> None:
    """축 node 가 여러 판의 글을 가져도 닫음 node 의 글은 그 글이 다 나간 다음 한 번이다."""
    chain = _chain(stage)
    add_revision(stage, chain[STRUCTURE], "modify", "고쳐 쓴 구조")
    order = [key for key in texts(all_pieces(stage, chain[REFLECTION]))]
    assert order.count((chain[REFLECTION], 1)) == 1 and order.index((chain[REFLECTION], 1)) > order.index((chain[STRUCTURE], 2))
