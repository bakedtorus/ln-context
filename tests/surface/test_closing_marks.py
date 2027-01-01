"""초안 대면이 싣는 node마다 닫힘 근거를 싣는다.

실 조립으로 잰다. 심은 무대를 닫고 같은 저장소를 새로 열어 대면한다 — 같은 수명에서는 앞서
본문을 건넨 node가 번호로만 접혀 줄이 서지 않기 때문이다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    GENERATION,
    IMPLEMENTATION,
    INTEGRATION,
    REFLECTION,
    STRUCTURE,
    SurfaceStage,
    stage_settings,
)

TOPIC = "닫힘 표시 가나다 결정"


def _rows(report: Dict[str, Any]) -> Dict[int, Dict[str, Any]]:
    """보고의 모든 내용 줄 — 히트·미확인·tree 칸의 내용·카드 구성원을 번호로."""
    rows: List[Dict[str, Any]] = [
        *report.get("similar_nodes", []),
        *report.get("unconfirmed_nodes", []),
        *report.get("listed_nodes", []),
    ]
    for card in report.get("nodes_by_parent", []):
        rows.extend(card["members"])
    return {int(row["node_no"]): row for row in rows}


def _planted(path: str) -> Dict[str, int]:
    stage = SurfaceStage(path)
    try:
        generation = stage.generation()
        closed = stage.number_of(f"{TOPIC} 닫힌 것", CONCEPT, generation)
        stage.verdict_under(closed, tags=(STRUCTURE, BEHAVIOUR, IMPLEMENTATION, INTEGRATION))
        opened = stage.number_of(f"{TOPIC} 열린 것", CONCEPT, generation)
        old = stage.number_of("옛 세대", GENERATION, 0)
        legacy = stage.number_of(f"{TOPIC} 옛 세대의 것", CONCEPT, old)
        new = stage.number_of("새 세대", GENERATION, 0)
        doors = stage.write.work_ledger_doors()
        assert doors.mark_citation_as_takeover({"node_no": new, "cited_no": old})["ok"]
        assert doors.close_node_as_legacy({"node_no": legacy, "reason_text": "시험"})["ok"]
        return {"generation": generation, "closed": closed, "opened": opened, "legacy": legacy}
    finally:
        stage.close()


def test_closed_nodes_carry_their_basis_and_open_ones_carry_none(tmp_path: Path) -> None:
    """아래가 닫힌 concept은 c, 열린 concept은 o, legacy로 닫힌 concept은 legacy."""
    path = str(tmp_path / "marks.sqlite3")
    nos = _planted(path)
    stage = SurfaceStage(path)
    try:
        opened = stage.draft("정한다", CONCEPT, nos["generation"], body=f"{TOPIC} 새 초안의 본문")
        assert opened["ok"], opened
        rows = _rows(opened["result"]["similarity_report"])
    finally:
        stage.close()

    # 같은 세대의 두 concept은 옆 칸이다 — 카드 예산 0이라 내용 줄 없이 node 인덱스로 선다.
    report = opened["result"]["similarity_report"]
    assert f"{nos['closed']}c" in report["sibling_nos"]
    assert f"{nos['opened']}o" in report["sibling_nos"]
    assert rows[nos["legacy"]]["close_basis"] == "legacy"


def test_recall_rows_carry_no_mark(tmp_path: Path) -> None:
    """같은 저장소의 retrieve_nodes는 바뀌지 않는다."""
    path = str(tmp_path / "recall.sqlite3")
    nos = _planted(path)
    stage = SurfaceStage(path)
    try:
        found = stage.read.retrieve_nodes({"query_text": TOPIC})
    finally:
        stage.close()

    assert found["ok"], found
    rows = _rows(found["result"])
    assert nos["closed"] in rows
    assert all("close_basis" not in row for row in rows.values())


def test_sibling_cards_of_a_conclusion_draft_carry_the_mark(tmp_path: Path) -> None:
    """integration 초안의 형제 카드 구성원에서 닫힌 형제가 근거를 싣는다.

    카드 예산을 세운 무대다 — 기본 무대는 카드 층이 없어 형제가 본문 없는 줄로 실린다.
    """
    stage = SurfaceStage(str(tmp_path / "cards.sqlite3"), settings=stage_settings(card_total=4_000))
    try:
        concept = stage.number_of("결론 카드 컨셉", CONCEPT)
        implementation = stage.ladder(concept, (STRUCTURE, BEHAVIOUR, IMPLEMENTATION), prefix="카드")[-1]
        reviewed = stage.number_of("리뷰된 시험", INTEGRATION, implementation)
        stage.number_of("리뷰", REFLECTION, reviewed, verdict="done")
        waiting = stage.number_of("리뷰를 기다리는 시험", INTEGRATION, implementation)

        opened = stage.draft("새 시험", INTEGRATION, implementation)
    finally:
        stage.close()

    assert opened["ok"], opened
    report = opened["result"]["similarity_report"]
    members = {
        int(member["node_no"]): member
        for card in report["nodes_by_parent"]
        for member in card["members"]
    }
    assert members[reviewed]["close_basis"] == "children"
    assert "close_basis" not in members[waiting]
