"""번호로 전문을 읽은 축도 이 문맥에 나간 것이다 — 그 기억은 축의 판정에만 쓴다."""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Iterator, List

import pytest
from surface_stage import BEHAVIOUR, CONCEPT, REFLECTION, STRUCTURE, SurfaceStage, before_the_body_cap
from test_reflection_axis import BODIES, _axis, _chain, _read
from test_upstream_report import add_revision, report

from lncontextservice.surface.call_attribution import CallerResolution, attributed_as
from lncontextservice.surface.caller_ledgers import CallerEpochs, CallerScopedBodies
from lncontextservice.surface.compaction_mark import CompactionMark
from lncontextservice.surface.delivered_bodies import DeliveredBodies, SuspendedEpochs


@pytest.fixture
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _sent(stage: SurfaceStage, chain: Dict[str, int]) -> List[int]:
    """반성을 읽었을 때 본문째 온 축."""
    result, _ = _read(stage, chain[REFLECTION])
    return [row["node_no"] for row in result.get("axis_nodes", ())]


def test_an_axis_read_revision_by_revision_stands_by_number(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    stage.new_reading_context()
    for node in _axis(chain):
        assert stage.read.get_node_revision({"node_no": node, "revision_ordinal": 1})["ok"]
    assert _sent(stage, chain) == []


def test_only_what_was_read_stands_by_number(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    stage.new_reading_context()
    _read(stage, chain[CONCEPT], chain[BEHAVIOUR])
    assert _sent(stage, chain) == [chain[STRUCTURE]]


def test_an_older_revision_read_is_not_the_one_that_stands(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    add_revision(stage, chain[STRUCTURE], "modify", "고쳐 쓴 구조")
    stage.new_reading_context()
    _read(stage, chain[CONCEPT], chain[BEHAVIOUR])
    stage.read.get_node_revision({"node_no": chain[STRUCTURE], "revision_ordinal": 1})
    assert _sent(stage, chain) == [chain[STRUCTURE]]


def test_reading_an_older_revision_after_the_one_that_stands_forgets_nothing(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    add_revision(stage, chain[STRUCTURE], "modify", "고쳐 쓴 구조")
    stage.new_reading_context()
    _read(stage, *_axis(chain))
    stage.read.get_node_revision({"node_no": chain[STRUCTURE], "revision_ordinal": 1})
    assert _sent(stage, chain) == []


def test_a_body_cut_by_the_quote_budget_was_not_read_whole(stage: SurfaceStage) -> None:
    with before_the_body_cap():
        chain = _chain(stage, "", 4500)
    stage.new_reading_context()
    result, _ = _read(stage, chain[CONCEPT])
    assert result["entries"][0]["item"]["body_state"] == "prefix"
    assert chain[CONCEPT] in _sent(stage, chain)


def test_a_body_that_runs_over_pieces_counts_when_every_piece_went_out(stage: SurfaceStage) -> None:
    with before_the_body_cap():
        chain = _chain(stage, "", 2600)
    stage.new_reading_context()
    piece = report(stage, node_no=chain[BEHAVIOUR], char_max=1000)
    while "next_cursor_text" in piece:
        piece = report(stage, cursor_text=piece["next_cursor_text"])
    assert _sent(stage, chain) == []


def test_a_body_whose_last_piece_was_not_read_comes_again(stage: SurfaceStage) -> None:
    with before_the_body_cap():
        chain = _chain(stage, "", 2600)
    stage.new_reading_context()
    pieces = [report(stage, node_no=chain[BEHAVIOUR], char_max=1000)]
    while "next_cursor_text" in pieces[-1]:
        pieces.append(report(stage, cursor_text=pieces[-1]["next_cursor_text"]))
    stage.new_reading_context()
    piece = report(stage, node_no=chain[BEHAVIOUR], char_max=1000)
    for _ in pieces[2:]:  # 마지막 조각 하나를 남긴다.
        piece = report(stage, cursor_text=piece["next_cursor_text"])
    assert _sent(stage, chain) == [chain[CONCEPT]]


def test_a_context_that_opened_between_the_pieces_holds_no_whole_body(stage: SurfaceStage) -> None:
    with before_the_body_cap():
        chain = _chain(stage, "", 2600)
    stage.new_reading_context()
    piece = report(stage, node_no=chain[BEHAVIOUR], char_max=1000)
    assert piece["items"][-1]["continued_flag"] is True
    CompactionMark.beside(str(stage.assembly.database_path())).stamp(9_999_999_999.0)
    while "next_cursor_text" in piece:
        piece = report(stage, cursor_text=piece["next_cursor_text"])
    assert _sent(stage, chain) == [chain[BEHAVIOUR]]


@pytest.mark.parametrize("door", ["get_nodes", "get_node_revision", "get_upstream_report"])
def test_a_new_context_sends_the_axis_again(stage: SurfaceStage, door: str) -> None:
    chain = _chain(stage)
    stage.new_reading_context()
    if door == "get_nodes":
        _read(stage, *_axis(chain))
    elif door == "get_node_revision":
        for node in _axis(chain):
            stage.read.get_node_revision({"node_no": node, "revision_ordinal": 1})
    else:
        report(stage, node_no=chain[BEHAVIOUR])
    CompactionMark.beside(str(stage.assembly.database_path())).stamp(9_999_999_999.0)
    assert _sent(stage, chain) == _axis(chain)


def test_opening_the_report_sees_that_a_new_context_began(stage: SurfaceStage) -> None:
    """새 문맥이 열린 뒤 처음 부른 문이 보고서여도 앞 문맥의 기억을 지운 뒤에 적는다."""
    chain = _chain(stage)
    stage.new_reading_context()
    _read(stage, chain[STRUCTURE])
    CompactionMark.beside(str(stage.assembly.database_path())).stamp(9_999_999_999.0)
    report(stage, node_no=chain[CONCEPT])
    assert _sent(stage, chain) == [chain[STRUCTURE], chain[BEHAVIOUR]]


def test_what_was_read_by_number_is_not_folded_in_a_search(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    stage.new_reading_context()
    _read(stage, *_axis(chain))
    found = stage.read.retrieve_nodes({"query_text": BODIES[STRUCTURE], "stage_names": [STRUCTURE]})["result"]
    [hit] = [one for one in found["similar_nodes"] if one["node_no"] == chain[STRUCTURE]]
    assert hit["body_state"] == "whole"


def test_what_was_read_by_number_is_not_folded_in_a_draft(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    stage.new_reading_context()
    _read(stage, *_axis(chain))
    drafted = stage.draft("다른 동작", BEHAVIOUR, chain[STRUCTURE], body=BODIES[BEHAVIOUR])["result"]["similarity_report"]
    states = {one["node_no"]: one["body_state"] for one in drafted["listed_nodes"]}
    assert states[chain[STRUCTURE]] == states[chain[CONCEPT]] == "whole"


def test_a_citation_quoted_whole_counts_too(stage: SurfaceStage) -> None:
    """번호로 읽은 node 가 그 글을 인용해 전문이 나갔으면 그 글도 이 문맥에 나간 것이다."""
    chain = _chain(stage)
    citing = stage.number_of("인용하는 구조", STRUCTURE, chain[CONCEPT], cited=[chain[STRUCTURE]])
    stage.new_reading_context()
    result, _ = _read(stage, citing)
    [citation] = result["entries"][0]["item"]["citations"]
    assert citation["cited_no"] == chain[STRUCTURE] and citation["text"] == BODIES[STRUCTURE] + " "
    assert chain[STRUCTURE] not in _sent(stage, chain)


# ------------------------------------------------------------------ 장부


def test_the_ledger_remembers_a_read_body_only_as_whole() -> None:
    ledger = DeliveredBodies()
    ledger.record_read(7, 2)
    assert ledger.remembers_whole(7, 2) and not ledger.remembers_whole(7, 1)
    assert not ledger.remembers(7, 2)
    # 번호로 연 글도 이 문맥이 잃는 글이라 센다.
    assert ledger.forget_all("a new context") == 1
    assert not ledger.remembers_whole(7, 2)


def test_pieces_count_only_in_a_row_from_the_first() -> None:
    ledger = DeliveredBodies()
    ledger.record_read_part(7, 1, 0, 10, last=False)
    ledger.record_read_part(7, 1, 20, 30, last=True)
    assert not ledger.remembers_whole(7, 1)
    ledger.record_read_part(7, 1, 0, 10, last=False)
    ledger.record_read_part(7, 1, 10, 30, last=True)
    assert ledger.remembers_whole(7, 1)


def test_pieces_of_two_readings_count_together() -> None:
    """작게 읽던 보고서와 크게 다시 읽은 보고서의 조각이 섞여도 나간 글의 합이다."""
    ledger = DeliveredBodies()
    ledger.record_read_part(7, 1, 0, 10, last=False)
    ledger.record_read_part(7, 1, 0, 25, last=False)
    ledger.record_read_part(7, 1, 10, 20, last=False)
    ledger.record_read_part(7, 1, 20, 30, last=True)
    assert ledger.remembers_whole(7, 1)


def test_a_gap_is_not_filled_by_the_piece_after_it_and_forgets_nothing() -> None:
    ledger = DeliveredBodies()
    ledger.record_read_part(7, 1, 0, 10, last=False)
    ledger.record_read_part(7, 1, 20, 30, last=True)
    assert not ledger.remembers_whole(7, 1)
    ledger.record_read_part(7, 1, 10, 30, last=True)
    assert ledger.remembers_whole(7, 1)


def test_one_piece_of_the_whole_counts_after_a_reading_given_up() -> None:
    ledger = DeliveredBodies()
    ledger.record_read_part(7, 1, 0, 10, last=False)
    ledger.record_read_part(7, 1, 0, 30, last=True)
    assert ledger.remembers_whole(7, 1)


def test_a_new_context_forgets_how_far_a_body_went() -> None:
    ledger = DeliveredBodies()
    ledger.record_read_part(7, 1, 0, 10, last=False)
    ledger.forget_all("a new context")
    ledger.record_read_part(7, 1, 10, 30, last=True)
    assert not ledger.remembers_whole(7, 1)


def test_a_suspended_ledger_records_and_remembers_nothing() -> None:
    ledger = DeliveredBodies(SuspendedEpochs())
    ledger.refreshed()
    ledger.record_read(7, 1)
    ledger.record_read_part(8, 1, 0, 10, last=True)
    assert not ledger.remembers_whole(7, 1) and not ledger.remembers_whole(8, 1)


def test_each_caller_has_its_own() -> None:
    ledger = CallerScopedBodies(None, lambda caller: CallerEpochs(lambda: None, caller))
    with attributed_as(CallerResolution(caller_key="claude:S#agent-1")):
        ledger.record_read(7, 1)
        ledger.record_read_part(8, 1, 0, 10, last=True)
        assert ledger.remembers_whole(7, 1) and ledger.remembers_whole(8, 1)
    assert not ledger.remembers_whole(7, 1) and not ledger.remembers_whole(8, 1)
