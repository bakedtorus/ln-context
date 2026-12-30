"""기점 없는 TODO 지도 — 최근 쓰기의 경로.

기점 인자가 없으면 지도는 재료를 최근순으로 훑어 파생 상태 표가 열림이라 말하는
현행 node 를 :data:`MAP_RECENT_WRITE_COUNT` 개까지 고르고, 고른 node 마다 세대까지의
경로를 싣는다. 재료는 세션의 ``written_nos`` 가 비어 있지 않으면 그것(``session_writes``),
비었으면 판 기록(``store_writes``)이다. 열린 세대 가운데 가장 나중 것을 기본 기점으로
삼던 설계의 규칙은 이 판이 대체했다.

과녁: 세션 쓰기 ⊥ 저장소 쓰기의 갈림 · 닫힌·물러난 node 의 제외 · 조상 제거 · 공유
조상의 한 번 싣기 · 경로 머리의 세대 번호 · 경로 통째 담기와 routes_not_shown ·
map_basis · 경로 밖 열린 잎의 계수 · 판 기록의 넓혀 읽기.
"""

from __future__ import annotations

import re
from typing import List, Sequence, Tuple

from write_stage import BEHAVIOUR, CONCEPT, GENERATION, STOREHOUSE, STRUCTURE, WriteStage

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
    PROBE_ID,
)
from lncontext.body.recent_routes import (
    MAP_RECENT_WRITE_COUNT,
    Route,
    chosen_from_store,
    forest_lines,
    packed_routes,
    route_of,
    without_ancestors,
)
from lncontext.body.todo_map import TodoMap
from lncontext.body.todo_report import TodoReport


WIDE = 10_000


def _rows(report: TodoReport) -> Tuple[int, ...]:
    return tuple(entry.item_no for entry in report.entries())


def _numbers_in(text: str) -> List[int]:
    return [int(one) for one in re.findall(r"\[(\d+)\]", text)]


def test_without_a_written_list_the_map_reads_the_store_writes() -> None:
    stage = WriteStage()
    first = stage.plant("컨셉 가", CONCEPT)
    second = stage.plant("컨셉 나", CONCEPT)

    for given in (None, ()):
        report = TodoMap(stage.ctx).build(max_chars=WIDE, recent_written_nos=given)
        assert report.boundary()["map_basis"] == "store_writes"
        # 가장 최근에 쓴 것이 먼저다.
        assert _rows(report) == (second, first)
        assert report.boundary()["routes_not_shown"] == 0
        assert "origin_no" not in report.boundary()
        assert "picked from the store's writes" in report.boundary_statement()


def test_a_session_written_list_is_the_material_and_its_last_is_most_recent() -> None:
    stage = WriteStage()
    mine_old = stage.plant("내 컨셉 가", CONCEPT)
    mine_new = stage.plant("내 컨셉 나", CONCEPT)
    other = stage.plant("남의 컨셉", CONCEPT)  # 저장소에서는 가장 최근이다

    report = TodoMap(stage.ctx).build(
        max_chars=WIDE, recent_written_nos=(mine_old, mine_new)
    )
    assert report.boundary()["map_basis"] == "session_writes"
    assert _rows(report) == (mine_new, mine_old)
    assert other not in _rows(report)
    assert "picked from this session's writes" in report.boundary_statement()
    # 세션이 쓰지 않은 열린 잎은 경로 밖 계수로 실린다.
    assert report.boundary()["extras"]["outside_origin"] == 1
    assert "open leaves outside the shown routes: 1" in report.boundary_statement()

    # 저장소 쓰기에서는 남의 것이 먼저 선다 — 두 재료가 갈린다.
    store = TodoMap(stage.ctx).build(max_chars=WIDE)
    assert _rows(store)[0] == other


def test_closed_and_superseded_nodes_are_not_picked() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    knot = stage.knot_under(design)
    successor = stage.plant("후계 설계", STRUCTURE, concept)
    stage.supersede(design, successor, knot)
    closed_concept = stage.plant("닫힌 컨셉", CONCEPT)
    closing = stage.knot_under(closed_concept)

    written = (closed_concept, closing, design, successor)
    report = TodoMap(stage.ctx).build(max_chars=WIDE, recent_written_nos=written)
    rows = _rows(report)
    assert successor in rows
    assert design not in rows  # 물러났다
    assert closed_concept not in rows and closing not in rows  # 닫혔다
    assert all(entry.state == "open" for entry in report.entries())


def test_an_open_node_with_children_is_not_a_row_but_its_open_leaf_is() -> None:
    """행은 열린 잎이다 — 자식을 가진 열린 node 는 써도 고르지 않는다."""
    stage = WriteStage()
    concept = stage.plant("컨셉", CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    stage.knot_under(design)
    # 열린 자식이 하나 서면 concept 은 열림이지만 잎이 아니다.
    open_design = stage.plant("다른 설계", STRUCTURE, concept)

    only_parent = TodoMap(stage.ctx).build(max_chars=WIDE, recent_written_nos=(concept,))
    assert _rows(only_parent) == ()
    assert only_parent.boundary()["extras"]["outside_origin"] == 1

    report = TodoMap(stage.ctx).build(
        max_chars=WIDE, recent_written_nos=(concept, open_design)
    )
    assert _rows(report) == (open_design,)


def test_storehouse_leaves_are_neither_rows_nor_outside_routes() -> None:
    """반성에 닿지 못하는 idea·probe 의 잎은 행이 아니고 경로 밖 계수에도 안 든다."""
    stage = WriteStage()
    concept = stage.plant("컨셉", CONCEPT)
    idea = stage.plant("구상", STOREHOUSE)
    probe = stage.plant("측정", PROBE_ID)

    for given in ((idea, probe, concept), None):
        report = TodoMap(stage.ctx).build(max_chars=WIDE, recent_written_nos=given)
        assert _rows(report) == (concept,)
        extras = report.boundary()["extras"]
        assert extras["on_other_chains"] == 2
        assert "outside_origin" not in extras
        assert "chains that are not work" in report.boundary_statement()


def test_a_chosen_ancestor_of_another_chosen_node_is_dropped() -> None:
    stage = WriteStage()
    concept = stage.plant("컨셉", CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    behaviour = stage.plant("동작", BEHAVIOUR, design)

    report = TodoMap(stage.ctx).build(
        max_chars=WIDE, recent_written_nos=(behaviour, concept, design)
    )
    assert _rows(report) == (behaviour,)
    entry = report.entries()[0]
    # 문맥은 세대부터 부모까지 — 조상은 경로로 실린다.
    assert entry.ancestor_gists == ("기본 세대", "컨셉", "설계")


def test_a_route_starts_at_its_generation_number_and_shares_ancestors_once() -> None:
    stage = WriteStage()
    generation = stage.generation()
    concept = stage.plant("공유 컨셉", CONCEPT)
    left = stage.plant("왼쪽 설계", STRUCTURE, concept)
    right = stage.plant("오른쪽 설계", STRUCTURE, concept)

    report = TodoMap(stage.ctx).build(
        max_chars=WIDE, recent_written_nos=(left, right)
    )
    lines = report.text().splitlines()
    # 경로의 머리에 세대 번호가 붙고, 공유 조상은 한 번만 실린다.
    assert lines[0] == f"[{generation}] 기본 세대"
    assert _numbers_in(report.text()) == [generation, concept, right, left]
    assert report.text().count("공유 컨셉") == 1
    # 들여쓰기가 깊이를 나른다.
    assert lines[1].startswith("  [") and lines[2].startswith("    [")
    assert report.boundary()["routes_not_shown"] == 0


def test_routes_of_different_generations_head_with_their_own_numbers() -> None:
    stage = WriteStage()
    old = stage.plant("세대 0.2", GENERATION)
    stale = stage.plant("옛 컨셉", CONCEPT, old)
    new = stage.plant("세대 0.3", GENERATION)
    live = stage.plant("새 컨셉", CONCEPT, new)

    report = TodoMap(stage.ctx).build(max_chars=WIDE, recent_written_nos=(stale, live))
    assert _numbers_in(report.text()) == [new, live, old, stale]
    # 열린 세대 가운데 가장 나중 것을 기점으로 삼던 규칙은 대체됐다 — 옛 세대의
    # 최근 쓰기도 경로로 실린다.
    assert set(_rows(report)) == {stale, live}


def test_routes_are_carried_whole_and_the_rest_is_counted() -> None:
    stage = WriteStage()
    numbers = [stage.plant(f"컨셉 {index} " + "긴 요지 " * 4, CONCEPT) for index in range(4)]
    full = TodoMap(stage.ctx).build(max_chars=WIDE)
    first_route = "\n".join(full.text().splitlines()[:2])  # 세대 줄 + 가장 최근 경로

    report = TodoMap(stage.ctx).build(max_chars=len(first_route))
    assert report.text() == first_route
    assert _numbers_in(report.text())[1] == numbers[-1]
    assert report.boundary()["routes_not_shown"] == 3
    assert report.was_truncated() is True
    assert "routes that did not fit the budget: 3" in report.boundary_statement()
    # 행 전량은 예산 이전이다.
    assert len(report.entries()) == 4

    nothing = TodoMap(stage.ctx).build(max_chars=5)
    assert nothing.text() == ""
    assert nothing.boundary()["routes_not_shown"] == 4
    # 담지 못한 경로 위의 열린 잎은 경로 밖으로 센다.
    assert nothing.boundary()["extras"]["outside_origin"] == 4


def test_at_most_the_recent_write_count_is_picked() -> None:
    stage = WriteStage()
    # 같은 stage 자식은 여덟까지라 넘치는 컨셉은 둘째 세대 아래로 단다.
    second = stage.plant("둘째 세대", GENERATION)
    numbers = [
        stage.plant(f"컨셉 {index}", CONCEPT, None if index < 8 else second)
        for index in range(MAP_RECENT_WRITE_COUNT + 3)
    ]
    report = TodoMap(stage.ctx).build(max_chars=WIDE)
    assert _rows(report) == tuple(reversed(numbers))[:MAP_RECENT_WRITE_COUNT]
    assert report.boundary()["extras"]["outside_origin"] == 3

    session = TodoMap(stage.ctx).build(max_chars=WIDE, recent_written_nos=tuple(numbers))
    assert len(_rows(session)) == MAP_RECENT_WRITE_COUNT


def test_an_empty_store_is_a_boundary_statement_not_silence() -> None:
    stage = WriteStage()
    report = TodoMap(stage.ctx).build(max_chars=WIDE)
    assert report.is_empty()
    assert report.text() == ""
    assert "routes shown: 0 of 0" in report.boundary_statement()
    assert report.boundary()["map_basis"] == "store_writes"


# ------------------------------------------------- 판 기록 · 순수 계산


def test_recent_birth_nos_are_distinct_and_most_recent_first() -> None:
    stage = WriteStage()
    first = stage.plant("가", CONCEPT)
    second = stage.plant("나", CONCEPT)
    generation = stage.generation()
    items = stage.ctx.items()
    assert items.recent_birth_nos(10) == (second, first, generation)
    assert items.recent_birth_nos(1) == (second,)


def test_the_store_read_widens_until_enough_or_the_record_ends() -> None:
    record = list(range(100, 0, -1))  # 가장 최근이 앞
    asked: List[int] = []

    def read(limit: int) -> Sequence[int]:
        asked.append(limit)
        return record[:limit]

    picked, _ = chosen_from_store(read, lambda no: no % 10 == 0, 3, first_limit=4)
    assert picked == (100, 90, 80)
    assert asked == [4, 8, 16, 32]

    asked.clear()
    picked, _ = chosen_from_store(read, lambda no: no == 1, 3, first_limit=4)
    assert picked == (1,)
    assert asked[-1] >= 100  # 기록이 끝날 때까지 넓혔다


def test_route_and_forest_are_pure_functions_of_their_inputs() -> None:
    parents = {5: 3, 3: 2, 2: 0, 6: 3, 9: 0}
    generations = {2}

    def ancestors(no: int) -> Tuple[int, ...]:
        chain: List[int] = []
        while no in parents:
            no = parents[no]
            chain.append(no)
        return tuple(chain)

    five = route_of(5, ancestors, lambda no: no in generations, 0)
    assert five == Route(2, (3, 5))
    nine = route_of(9, ancestors, lambda no: no in generations, 0)
    assert nine == Route(None, (9,))
    assert without_ancestors((3, 5, 9), ancestors) == (5, 9)

    six = route_of(6, ancestors, lambda no: no in generations, 0)
    lines = forest_lines((five, six, nine), lambda no: f"[{no}]")
    assert lines == ["[2]", "  [3]", "    [5]", "    [6]", "[9]"]

    shown, text = packed_routes((five, six, nine), lambda no: f"[{no}]", len("[2]\n  [3]\n    [5]"))
    assert shown == (five,)
    assert text == "[2]\n  [3]\n    [5]"
