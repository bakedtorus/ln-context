"""컨셉 이동 문의 표면 — 부르는 쪽이 실제로 만나는 꼴 (그 보완).

문 ``move_concept_subtree`` 의 성공 응답·형식층 거절(빈 사유)·검증 거절의 값,
그리고 이동 뒤 읽기(``get_subtree``)가 새 자리와 닫힘을 그대로 말하는가. 도구
설명의 전이 표가 컨셉의 다층을 싣는지도 여기서 본다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator

import pytest
from surface_stage import (
    CONCEPT,
    STRUCTURE,
    SurfaceStage,
)

from lncontext.interface_text import EXPECTED_NON_BLANK, REFUSAL_FIX_ARGUMENT
from lncontextservice.surface.tool_catalog import build_catalog


@pytest.fixture
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / ".ln_context" / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _move(
    stage: SurfaceStage, concept: int, new_parent: int, reason: str = "방향의 일부다"
) -> Dict[str, Any]:
    return stage.write.move_concept_subtree(
        {
            "concept_no": concept,
            "new_parent_no": new_parent,
            "expected_body_text": stage.body_of(concept),
            "reason_text": reason,
            "author_text": "시험",
        }
    )


def _rows(stage: SurfaceStage) -> Dict[int, Dict[str, Any]]:
    answer = stage.read.get_subtree({"subtree_root_no": stage.generation()})
    assert answer["ok"], answer
    return {row["node_no"]: row for row in answer["result"]["rows"]}


def test_a_verdict_bearing_concept_moves_and_the_answer_says_where(
    stage: SurfaceStage,
) -> None:
    upper = stage.number_of("상위 컨셉", CONCEPT)
    concept = stage.number_of("옮길 컨셉", CONCEPT)
    design = stage.number_of("설계", STRUCTURE, concept)
    stage.verdict_under(design, verdict="done")

    answered = _move(stage, concept, upper)

    assert answered["ok"], answered
    result = answered["result"]
    assert result["concept_no"] == concept
    assert result["old_parent_no"] == stage.generation()
    assert result["new_parent_no"] == upper
    assert result["moved_subtree"] == 5  # 설계 · 동작 · 구현 · 통합 · 매듭
    rows = _rows(stage)
    assert rows[concept]["state_tag"] == "resolved"
    # 상위 컨셉은 옮겨 온 닫힘보다 먼저 섰으므로 접기 규칙대로 함께 닫힌다.
    assert rows[upper]["state_tag"] == "resolved"


def test_a_blank_reason_is_refused_at_the_door(stage: SurfaceStage) -> None:
    upper = stage.number_of("상위 컨셉", CONCEPT)
    concept = stage.number_of("옮길 컨셉", CONCEPT)

    answered = _move(stage, concept, upper, reason="   ")

    assert not answered["ok"]
    (fault,) = answered["rejection"]["faults"]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "reason_text"
    assert fault["expected"] == EXPECTED_NON_BLANK
    looked = stage.read.get_nodes({"node_nos": [concept]})
    assert looked["ok"], looked
    (entry,) = looked["result"]["entries"]
    assert entry["item"]["current_parent_no"] == stage.generation()


def test_a_non_concept_is_refused_with_the_concept_tags(
    stage: SurfaceStage,
) -> None:
    upper = stage.number_of("상위 컨셉", CONCEPT)
    design = stage.number_of(
        "설계", STRUCTURE, stage.number_of("다른 컨셉", CONCEPT)
    )

    answered = _move(stage, design, upper)

    assert not answered["ok"]
    (fault,) = answered["rejection"]["faults"]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "concept_no"
    assert fault["expected"] == [CONCEPT]
    assert fault["actual"] == STRUCTURE


def test_the_description_tells_the_multi_level_concept_rule(
    stage: SurfaceStage,
) -> None:
    catalog = {tool.name: tool for tool in build_catalog(stage.assembly)}
    reserve = catalog["create_draft"].description
    assert "concept → {structure, concept}" in reserve
    assert "It also stands under itself" in reserve
    move = catalog["move_concept_subtree"].description
    assert "verdicts inside the subtree come along" in move
    assert "a concept or a generation" in move
    assert "move_concept_subtree" in (
        catalog["move_subtree_if_none_resolved"].description
    )
