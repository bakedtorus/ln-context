"""상류 보고서의 조각은 축의 글이 그 조각이나 이 문맥에 다 나간 때에만 닫음 node 의 글을 낸다."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional

import pytest
from surface_stage import BEHAVIOUR, CONCEPT, IMPLEMENTATION, INTEGRATION, REFLECTION, STRUCTURE, SurfaceStage, before_the_body_cap
from test_reflection_axis import BODIES, _axis, _chain, _read
from test_upstream_report import add_revision, all_pieces, entries, parts, report, texts

from lncontext.body.reflection_axis import ReflectionAxis
from lncontext.body.response_bodies import LifetimeLedger
from lncontext.body.upstream_reading import UpstreamReading
from lncontextservice.surface.call_attribution import CallerResolution, attributed_as
from lncontextservice.surface.caller_ledgers import CallerEpochs, CallerScopedBodies
from lncontextservice.surface.compaction_mark import CompactionMark
from lncontextservice.surface.delivered_bodies import DeliveredBodies, SuspendedEpochs
from lncontextservice.surface.upstream_report import UpstreamReports

AXIS = tuple(BODIES[one] for one in (CONCEPT, STRUCTURE, BEHAVIOUR))


@pytest.fixture
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _compact(stage: SurfaceStage, at: float = 9_999_999_999.0) -> None:
    CompactionMark.beside(str(stage.assembly.database_path())).stamp(at)


def _to_the_last_cursor(stage: SurfaceStage, node_no: int, char_max: int = 1500) -> str:
    """마지막 조각을 여는 cursor — 그 앞의 조각은 다 읽었다."""
    pieces = [report(stage, node_no=node_no, char_max=char_max)]
    while "next_cursor_text" in pieces[-1]:
        pieces.append(report(stage, cursor_text=pieces[-1]["next_cursor_text"]))
    assert len(pieces) >= 2
    return str(pieces[-2]["next_cursor_text"])


def _text_of(piece: Dict[str, Any], node_no: int) -> Dict[str, Any]:
    [item] = [one for one in piece["items"] if one["item_tag"] == "text" and one["node_no"] == node_no]
    return item


def test_in_one_context_every_piece_is_given(stage: SurfaceStage) -> None:
    chain = _chain(stage, "", 600)
    stage.new_reading_context()
    pieces = all_pieces(stage, chain[REFLECTION], char_max=1500)
    assert len(pieces) >= 2 and pieces[-1]["complete_flag"] is True
    assert texts(pieces)[(chain[REFLECTION], 1)] == BODIES[REFLECTION]


def test_a_new_context_gets_the_place_of_the_text_and_the_door_to_both(stage: SurfaceStage) -> None:
    chain = _chain(stage, "", 600)
    stage.new_reading_context()
    cursor = _to_the_last_cursor(stage, chain[REFLECTION])
    _compact(stage)
    answer = stage.read.get_upstream_report({"cursor_text": cursor})
    assert answer["ok"] and BODIES[REFLECTION] not in str(answer)
    held = _text_of(answer["result"], chain[REFLECTION])
    assert (held["body_state"], held["body_text"], held["continued_flag"]) == ("axis_first", "", False)
    assert answer["result"]["complete_flag"] is False and "next_cursor_text" not in answer["result"]
    [notice] = [one for one in answer["notices"] if one["kind_tag"] == "reflection_axis_first"]
    assert notice["node_nos"] == [chain[REFLECTION]] and notice["next_tool"] == "get_nodes"
    # 이 조각에 통째로 선 축은 이 문맥에 나간 것이라 번호만 서고, 나머지는 get_nodes 가 반성과 함께 낸다.
    said = str(stage.read.get_nodes({"node_nos": notice["node_nos"]}))
    assert BODIES[REFLECTION] in said and all(one in said + str(answer) for one in AXIS)
    assert BODIES[STRUCTURE] in said and BODIES[STRUCTURE] not in str(answer)


def test_the_same_piece_is_given_once_the_new_context_has_read_the_axis(stage: SurfaceStage) -> None:
    chain = _chain(stage, "", 600)
    stage.new_reading_context()
    cursor = _to_the_last_cursor(stage, chain[REFLECTION])
    _compact(stage)
    _read(stage, *_axis(chain))
    piece = report(stage, cursor_text=cursor)
    assert _text_of(piece, chain[REFLECTION])["body_text"] == BODIES[REFLECTION] and piece["complete_flag"] is True


def test_a_text_that_runs_over_pieces_is_asked_about_at_each(stage: SurfaceStage) -> None:
    with before_the_body_cap():
        chain = _chain(stage)
        long = stage.number_of("긴 반성", REFLECTION, chain[INTEGRATION], body="처음 " + "나" * 2500 + " 끝")
    stage.new_reading_context()
    piece = report(stage, node_no=long, char_max=1500)
    while not any(item["node_no"] == long and item["item_tag"] == "text" for item in piece["items"]):
        piece = report(stage, cursor_text=piece["next_cursor_text"])
    assert _text_of(piece, long)["continued_flag"] is True
    _compact(stage)
    held = _text_of(report(stage, cursor_text=piece["next_cursor_text"]), long)
    assert held["body_state"] == "axis_first" and held["body_text"] == "" and held["body_offset"] > 0


def test_an_axis_node_whose_text_cannot_be_read_holds_the_reflection(
    stage: SurfaceStage, monkeypatch: pytest.MonkeyPatch,
) -> None:
    chain = _chain(stage)
    stage.new_reading_context()
    real = UpstreamReading._standing_revision

    def failing(self: UpstreamReading, number: int, deleted: bool) -> Any:
        if number == chain[STRUCTURE]:
            raise sqlite3.OperationalError("disk I/O error")
        return real(self, number, deleted)

    monkeypatch.setattr(UpstreamReading, "_standing_revision", failing)
    answer = stage.read.get_upstream_report({"node_no": chain[REFLECTION]})
    assert BODIES[REFLECTION] not in str(answer)
    assert answer["result"]["unread_nos"] == [chain[STRUCTURE]] and answer["result"]["complete_flag"] is False
    assert _text_of(answer["result"], chain[REFLECTION])["body_state"] == "axis_first"


@pytest.mark.parametrize("tag", [BEHAVIOUR, IMPLEMENTATION, INTEGRATION])
def test_a_report_of_a_node_that_closes_nothing_asks_nothing(stage: SurfaceStage, tag: str) -> None:
    chain = _chain(stage, "", 600)
    stage.new_reading_context()
    piece = report(stage, node_no=chain[tag], char_max=1500)
    pieces = [piece]
    while "next_cursor_text" in piece:
        _compact(stage, 9_000_000_000.0 + len(pieces))
        piece = report(stage, cursor_text=piece["next_cursor_text"])
        pieces.append(piece)
    assert pieces[-1]["complete_flag"] is True and "axis_first" not in str(pieces)


def test_an_older_revision_of_the_axis_read_before_is_not_the_boundary_s(stage: SurfaceStage) -> None:
    chain = _chain(stage, "", 600)
    add_revision(stage, chain[STRUCTURE], "modify", "고쳐 쓴 구조")
    stage.new_reading_context()
    cursor = _to_the_last_cursor(stage, chain[REFLECTION])
    _compact(stage)
    _read(stage, chain[CONCEPT], chain[BEHAVIOUR])
    stage.read.get_node_revision({"node_no": chain[STRUCTURE], "revision_ordinal": 1})
    assert _text_of(report(stage, cursor_text=cursor), chain[REFLECTION])["body_state"] == "axis_first"


def test_the_report_gives_the_concept_above_a_superseded_design_the_chain_cites(stage: SurfaceStage) -> None:
    """물러난 설계의 근거 가지는 그 아래에 남는다 — 인용으로 먼저 닿아도 그 위의 컨셉까지 보고서에 있다."""
    concept = stage.number_of("컨셉", CONCEPT, body=BODIES[CONCEPT])
    old = stage.number_of("옛 구조", STRUCTURE, concept, body=BODIES[STRUCTURE])
    behaviour = stage.number_of("동작", BEHAVIOUR, old, body=BODIES[BEHAVIOUR])
    tested = stage.number_of("시험", INTEGRATION, stage.number_of("구현", IMPLEMENTATION, behaviour))
    reflection = stage.number_of("근거", REFLECTION, tested, verdict="done", body=BODIES[REFLECTION], cited=[old])
    newer = stage.number_of("새 구조", STRUCTURE, concept)
    answer = stage.supersede(old, newer, reflection)
    assert answer["ok"], answer
    axis = ReflectionAxis(stage.assembly._read_ctx).of(reflection)
    assert axis is not None and old in axis and axis[0] == concept
    stage.new_reading_context()
    pieces = all_pieces(stage, reflection)
    ways = [path["via_tag"] for path in entries(pieces)[old]["selection_paths"]]
    assert ways[0] == "citation" and "parent_axis" in ways and entries(pieces)[old]["superseded_by_no"] == newer
    given = [item["node_no"] for piece in pieces for item in piece["items"] if item["item_tag"] == "text"]
    assert set(axis) <= set(given[: given.index(reflection)])
    assert all(one in str(pieces) for one in (*AXIS, BODIES[REFLECTION])) and pieces[-1]["complete_flag"] is True


# ------------------------------------------------------------------ 장부의 갈래


def _reports(stage: SurfaceStage, ledger: Optional[LifetimeLedger]) -> UpstreamReports:
    return UpstreamReports(UpstreamReading(parts(stage).read_ctx), b"one key of this test" * 2, stage.tick, 3600.0, "here", ledger)


def _all(reports: UpstreamReports, node_no: int, char_max: int) -> List[Dict[str, Any]]:
    pieces = [reports.first(node_no, char_max)]
    while "next_cursor_text" in pieces[-1]:
        pieces.append(reports.next(pieces[-1]["next_cursor_text"], None, None))
    return pieces


def _suspended() -> DeliveredBodies:
    ledger = DeliveredBodies(SuspendedEpochs())
    ledger.refreshed()
    return ledger


NO_CONTEXT: Dict[str, Callable[[], Optional[LifetimeLedger]]] = {"suspended": _suspended, "no ledger": lambda: None}


@pytest.mark.parametrize("kind", sorted(NO_CONTEXT))
def test_where_the_context_is_not_known_only_the_piece_counts(stage: SurfaceStage, kind: str) -> None:
    chain = _chain(stage, "", 600)
    cut = _all(_reports(stage, NO_CONTEXT[kind]()), chain[REFLECTION], 1500)
    assert len(cut) >= 2 and BODIES[REFLECTION] not in str(cut)
    assert _text_of(cut[-1], chain[REFLECTION])["body_state"] == "axis_first" and cut[-1]["complete_flag"] is False
    [whole] = _all(_reports(stage, NO_CONTEXT[kind]()), chain[REFLECTION], 60_000)
    assert _text_of(whole, chain[REFLECTION])["body_text"] == BODIES[REFLECTION] and whole["complete_flag"] is True


def test_another_caller_s_reading_is_not_this_one_s(stage: SurfaceStage) -> None:
    chain = _chain(stage, "", 600)
    ledger = CallerScopedBodies(None, lambda caller: CallerEpochs(lambda: None, caller))
    reports = _reports(stage, ledger)
    with attributed_as(CallerResolution(caller_key="claude:S")):
        piece = reports.first(chain[REFLECTION], 1500)
        while "next_cursor_text" in reports.next(piece["next_cursor_text"], None, None):
            piece = reports.next(piece["next_cursor_text"], None, None)
        mine = reports.next(piece["next_cursor_text"], None, None)
    with attributed_as(CallerResolution(caller_key="claude:S#agent-1")):
        theirs = reports.next(piece["next_cursor_text"], None, None)
    assert _text_of(mine, chain[REFLECTION])["body_text"] == BODIES[REFLECTION]
    assert _text_of(theirs, chain[REFLECTION])["body_state"] == "axis_first" and BODIES[REFLECTION] not in str(theirs)
