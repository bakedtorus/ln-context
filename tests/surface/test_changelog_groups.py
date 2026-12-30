"""시간순 목록은 움직인 node 를 선 사슬로 묶어서 낸다."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
from surface_stage import BEHAVIOUR, CONCEPT, GENERATION, IMPLEMENTATION, STOREHOUSE, STRUCTURE, SurfaceStage, changelog_rows

from lncontext.body.changelog_groups import ChangelogGroup, HeadNode, Place, PlaceReading, grouped_rows
from lncontext.body.history_event import REVISION, HistoryEvent
from lncontext.body.recency_row import RecencyRow
from lncontext.body.recency_view import RecencyView
from lncontext.interface_text import ROOT_NODE_NO
from lncontextservice.surface.tool_catalog import default_catalog


@pytest.fixture
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _answer(stage: SurfaceStage, **arguments: Any) -> Dict[str, Any]:
    answer = stage.read.get_changelog_during_period({"row_max": 100, **arguments})
    assert answer["ok"], answer
    return dict(answer["result"])


def _heads(group: Dict[str, Any]) -> List[int]:
    return [head["node_no"] for head in group.get("head_nodes", [])]


def _group_of(result: Dict[str, Any], node_no: int) -> Dict[str, Any]:
    [found] = [group for group in result["groups"] if node_no in [row["node_no"] for row in group["rows"]]]
    return dict(found)


def test_two_chains_moving_in_turn_stand_as_two_groups(stage: SurfaceStage) -> None:
    one, other = stage.number_of("결정 하나", CONCEPT), stage.number_of("결정 둘", CONCEPT)
    first = stage.number_of("구조 하나", STRUCTURE, one)
    stage.number_of("구조 둘", STRUCTURE, other)
    behaviour = stage.number_of("동작 하나", BEHAVIOUR, first)
    built = stage.number_of("구현 하나", IMPLEMENTATION, behaviour)
    second = stage.number_of("동작 또 하나", BEHAVIOUR, first)
    result = _answer(stage)
    assert "rows" not in result and "node_nos" not in result
    group = _group_of(result, built)
    assert _heads(group) == [one, behaviour]
    assert [head["summary_text"] for head in group["head_nodes"]] == ["결정 하나", "동작 하나"]
    assert [head["stage_tag"] for head in group["head_nodes"]] == [CONCEPT, BEHAVIOUR]
    assert [row["node_no"] for row in group["rows"]] == [built, behaviour]
    assert (group["next_tool"], group["arguments"]) == ("get_upstream_report", {"node_no": built})
    assert _heads(_group_of(result, second)) == [one, second]
    # 묶음의 차례는 그 안의 가장 새 행의 차례다.
    newest = [group["rows"][0]["at_time"] for group in result["groups"]]
    assert newest == sorted(newest, reverse=True) and second == result["groups"][0]["rows"][0]["node_no"]


def test_a_decision_heads_its_own_row_and_a_structure_stands_under_it(stage: SurfaceStage) -> None:
    concept = stage.number_of("결정", CONCEPT)
    structure = stage.number_of("구조", STRUCTURE, concept)
    result = _answer(stage)
    assert _heads(_group_of(result, concept)) == [concept]
    assert _heads(_group_of(result, structure)) == [concept, structure]


def test_the_rows_and_the_times_are_the_same_before_and_after_grouping(stage: SurfaceStage) -> None:
    for word in ("가", "나", "다"):
        stage.number_of(f"구조 {word}", STRUCTURE, stage.number_of(f"결정 {word}", CONCEPT))
    result = _answer(stage)
    rows = changelog_rows(result)
    report = RecencyView(stage.assembly._read_ctx).build(limit=100)
    flat = [(row.item_no, row.kind(), row.event.ordinal) for row in report.rows()]
    assert sorted(flat) == sorted((row.item_no, row.kind(), row.event.ordinal) for group in report.groups() for row in group.rows)
    assert [row["node_no"] for row in rows] == [item_no for item_no, _, _ in flat]
    assert len(rows) == result["row_count"] == result["revision_count"] + result["migration_count"]
    assert rows[0]["at_time"] == result["newest_time_shown"] and rows[-1]["at_time"] == result["oldest_time_shown"]


def test_an_idea_and_a_generation_are_headed_by_their_topmost_node(stage: SurfaceStage) -> None:
    generation = stage.number_of("세대", GENERATION, ROOT_NODE_NO)
    idea = stage.number_of("생각", STOREHOUSE, ROOT_NODE_NO)
    below = stage.number_of("생각 아래의 생각", STOREHOUSE, idea)
    result = _answer(stage)
    assert _heads(_group_of(result, generation)) == [generation]
    group = _group_of(result, below)
    assert _heads(group) == [idea] and [row["node_no"] for row in group["rows"]] == [below, idea]
    assert "next_tool" not in group and "arguments" not in group


def test_a_moved_node_stands_where_it_is_now(stage: SurfaceStage) -> None:
    here, there = stage.number_of("처음 결정", CONCEPT), stage.number_of("옮긴 결정", CONCEPT)
    structure = stage.number_of("구조", STRUCTURE, here)
    moved = stage.write.move_subtree_if_none_resolved({
        "node_no": structure, "new_parent_no": there, "expected_body_text": stage.body_of(structure), "reason_text": "자리를 고친다",
    })
    assert moved["ok"], moved
    result = _answer(stage)
    [group] = [one for one in result["groups"] if structure in [row["node_no"] for row in one["rows"]]]
    assert _heads(group) == [there, structure]
    assert [row["kind_tag"] for row in group["rows"]] == ["migration", "revision"]


def test_row_max_cuts_the_rows_and_says_so(stage: SurfaceStage) -> None:
    concept = stage.number_of("결정", CONCEPT)
    stage.number_of("구조", STRUCTURE, concept)
    result = _answer(stage, row_max=1)
    assert len(changelog_rows(result)) == 1 and result["is_everything_flag"] is False
    assert result["next_tool"] == "get_changelog_of_node"
    empty = _answer(stage, after_time="2099-01-01T00:00:00+00:00")
    assert empty["empty_flag"] is True and empty["groups"] == []


def test_a_row_without_a_place_stands_without_a_head_and_is_logged(
    stage: SurfaceStage, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch,
) -> None:
    concept = stage.number_of("결정", CONCEPT)
    reading = PlaceReading(stage.assembly._read_ctx)
    monkeypatch.setattr(type(reading._projection), "current_parent_of", lambda self, item_no: None)
    monkeypatch.setattr(type(reading._projection), "stage_tag_of", lambda self, item_no: STRUCTURE)
    with caplog.at_level("ERROR"):
        assert reading.of(concept) == Place((), False)
    assert "changelog_place_unread" in caplog.text


def test_the_grouping_is_a_function_of_the_rows_and_their_places() -> None:
    def row(item_no: int, at: float) -> RecencyRow:
        return RecencyRow(item_no=item_no, gist=str(item_no), event=HistoryEvent(kind=REVISION, at=at, ordinal=1, verb="add"))

    head = {1: HeadNode(1, "하나", "x"), 2: HeadNode(2, "둘", "x")}
    place = {3: Place((head[1],), True), 4: Place((head[2],), False), 5: Place((head[1],), True)}
    rows = [row(5, 9.0), row(4, 8.0), row(3, 7.0)]
    assert grouped_rows(rows, place.__getitem__) == (
        ChangelogGroup((head[1],), (rows[0], rows[2]), 5), ChangelogGroup((head[2],), (rows[1],), None),
    )


def test_the_description_says_where_to_read_from() -> None:
    [spec] = [one for one in default_catalog() if one.name == "get_changelog_during_period"]
    said = " ".join(spec.description.split())
    assert "by the chain it moved" in said and "Read that chain from the decision in head_nodes down" in said
    assert "node_nos" not in said and "head_nodes" in said
