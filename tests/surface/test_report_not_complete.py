"""A report that held the reflection back is not complete.

The design says that a report whose closing node's text was held is not complete, and the tool's description says
``complete_flag`` is true only when every text was read and given. A node the axis cites stands after the reflection's place.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
from surface_stage import BEHAVIOUR, CONCEPT, IMPLEMENTATION, INTEGRATION, REFLECTION, STRUCTURE, SurfaceStage
from test_reflection_axis import BODIES
from test_upstream_report import report

from lncontextservice.surface.compaction_mark import CompactionMark


@pytest.fixture
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _reflection(stage: SurfaceStage) -> int:
    """A reflection whose concept cites two others: their texts stand after the reflection's."""
    cited = [stage.number_of(f"먼 컨셉 {one}", CONCEPT, body=f"먼 컨셉 {one}의 글 " + "다" * 800) for one in ("하나", "둘")]
    concept = stage.number_of("컨셉", CONCEPT, body=BODIES[CONCEPT] + "가" * 700, cited=cited)
    structure = stage.number_of("구조", STRUCTURE, concept, body=BODIES[STRUCTURE] + "가" * 700)
    behaviour = stage.number_of("동작", BEHAVIOUR, structure, body=BODIES[BEHAVIOUR] + "가" * 700)
    tested = stage.number_of("시험", INTEGRATION, stage.number_of("구현", IMPLEMENTATION, behaviour))
    return stage.number_of("반성", REFLECTION, tested, body=BODIES[REFLECTION])


def _pieces(stage: SurfaceStage, node_no: int, a_context_each: bool) -> List[Dict[str, Any]]:
    pieces = [report(stage, node_no=node_no, char_max=1500)]
    while "next_cursor_text" in pieces[-1]:
        if a_context_each:
            CompactionMark.beside(str(stage.assembly.database_path())).stamp(9_000_000_000.0 + len(pieces))
        pieces.append(report(stage, cursor_text=pieces[-1]["next_cursor_text"]))
    return pieces


def _held(piece: Dict[str, Any], node_no: int) -> bool:
    return any(one["node_no"] == node_no and one.get("body_state") == "axis_first" for one in piece["items"])


def test_in_one_context_the_report_is_complete(stage: SurfaceStage) -> None:
    reflection = _reflection(stage)
    stage.new_reading_context()
    pieces = _pieces(stage, reflection, a_context_each=False)
    assert BODIES[REFLECTION] in str(pieces) and not any(_held(one, reflection) for one in pieces)
    assert pieces[-1]["complete_flag"] is True


@pytest.mark.xfail(strict=True, reason="what an earlier piece held is forgotten, and the last piece says the report is complete")
def test_a_report_that_held_the_reflection_is_not_complete(stage: SurfaceStage) -> None:
    reflection = _reflection(stage)
    stage.new_reading_context()
    pieces = _pieces(stage, reflection, a_context_each=True)
    assert any(_held(one, reflection) for one in pieces[:-1]) and not _held(pieces[-1], reflection)
    assert BODIES[REFLECTION] not in str(pieces)
    assert pieces[-1]["complete_flag"] is False
