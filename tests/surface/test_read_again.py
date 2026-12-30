"""A body read from its first piece to its last counts, also after a reading that was given up.

The design counts a body that went out whole in the context: whole by number, or in pieces that follow one another
from the first. A report begun with a small ``char_max`` and asked for again is read from its first character again.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, List, Mapping

import pytest
from surface_stage import BEHAVIOUR, CONCEPT, REFLECTION, STRUCTURE, SurfaceStage
from test_reflection_axis import BODIES, _axis, _chain, _read
from test_upstream_report import report

from lncontextservice.surface.compaction_mark import CompactionMark
from lncontextservice.surface.delivered_bodies import DeliveredBodies


@pytest.fixture
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _sent(stage: SurfaceStage, chain: Mapping[str, int]) -> List[int]:
    result, _ = _read(stage, chain["reflection"])
    return [row["node_no"] for row in result.get("axis_nodes", ())]


def test_a_report_read_whole_at_once_counts(stage: SurfaceStage) -> None:
    chain = _chain(stage, "", 850)
    stage.new_reading_context()
    assert report(stage, node_no=chain[BEHAVIOUR])["complete_flag"] is True
    assert _sent(stage, dict(chain)) == []


def test_a_report_read_whole_after_one_given_up_counts(stage: SurfaceStage) -> None:
    chain = _chain(stage, "", 850)
    stage.new_reading_context()
    first = report(stage, node_no=chain[BEHAVIOUR], char_max=1000)
    assert first["items"][-1]["continued_flag"] is True
    again = report(stage, node_no=chain[BEHAVIOUR])
    assert again["complete_flag"] is True
    assert {item["node_no"] for item in again["items"] if item["item_tag"] == "text"} == set(_axis(chain))
    assert _sent(stage, dict(chain)) == []


def test_the_ledger_counts_pieces_from_the_first_again() -> None:
    ledger = DeliveredBodies()
    ledger.record_read_part(7, 1, 0, 10, last=False)
    ledger.record_read_part(7, 1, 0, 10, last=False)
    ledger.record_read_part(7, 1, 10, 30, last=True)
    assert ledger.remembers_whole(7, 1)


def test_a_piece_of_the_same_context_gives_the_reflection_after_its_axis(stage: SurfaceStage) -> None:
    chain = _chain(stage, "", 600)
    stage.new_reading_context()
    said = str(_to_the_end(stage, chain))
    assert all(BODIES[one] in said for one in (CONCEPT, STRUCTURE, BEHAVIOUR, REFLECTION))


def test_a_piece_of_a_new_context_gives_no_reflection_alone(stage: SurfaceStage) -> None:
    """The door knows that a new context began; the design lets the body out only with the axis of this context."""
    chain = _chain(stage, "", 600)
    stage.new_reading_context()
    last = _to_the_end(stage, chain, compacted=True)[-1]
    said = str(last)
    assert BODIES[REFLECTION] not in said or all(BODIES[one] in said for one in (CONCEPT, STRUCTURE, BEHAVIOUR))


def _to_the_end(stage: SurfaceStage, chain: Mapping[str, int], compacted: bool = False) -> List[Dict[str, Any]]:
    """The pieces of the reflection's report, read from the first; a new context may open after the first."""
    pieces = [report(stage, node_no=chain[REFLECTION], char_max=1500)]
    while "next_cursor_text" in pieces[-1]:
        if compacted and len(pieces) == 1:
            CompactionMark.beside(str(stage.assembly.database_path())).stamp(9_999_999_999.0)
        pieces.append(report(stage, cursor_text=pieces[-1]["next_cursor_text"]))
    return pieces
