"""표면에서 본 supersede의 integration 근거와 근거 가지 — 설계.

- 응답은 남긴 가지를 kept_child_no로 말하고, 없으면 칸이 없다.
- get_nodes의 node_state.grounds_of는 그 node를 근거로 선 대체를 (target_no, successor_no)로
  보여, 리뷰어가 어느 이행을 리뷰하는지 읽는다.
- 리뷰어 쓰기 집합의 get_waiting_work에 X 아래 남은 integration이 선다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    IMPLEMENTATION,
    INTEGRATION,
    STRUCTURE,
    SurfaceStage,
    nos,
)


def _state(stage: SurfaceStage, node_no: int) -> Dict[str, Any]:
    answer = stage.read.get_nodes({"node_nos": [node_no]})
    assert answer["ok"], answer
    return answer["result"]["entries"][0]["item"]["node_state"]


def _scene(stage: SurfaceStage) -> Dict[str, int]:
    concept = stage.number_of("컨셉", CONCEPT)
    target = stage.number_of("설계 X", STRUCTURE, concept, body="X의 본문")
    cause = stage.number_of("원인 동작", BEHAVIOUR, target)
    other = stage.number_of("다른 동작", BEHAVIOUR, target)
    implementation, integration = stage.ladder(
        cause, (IMPLEMENTATION, INTEGRATION), prefix="재검토"
    )
    successor = stage.number_of("설계 N", STRUCTURE, concept, body="N의 본문")
    return {
        "concept": concept,
        "target": target,
        "cause": cause,
        "other": other,
        "implementation": implementation,
        "integration": integration,
        "successor": successor,
    }


def test_the_answer_names_the_kept_branch_and_the_reason_knows_what_it_grounded(
    tmp_path: Path,
) -> None:
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        scene = _scene(stage)

        retired = stage.supersede(scene["target"], scene["successor"], scene["integration"])

        assert retired["ok"], retired
        assert retired["result"]["migrated_children"] == 1
        assert retired["result"]["kept_child_no"] == scene["cause"]
        # 근거 node는 자기가 물린 이행을 안다 — 리뷰어가 읽는 칸이다.
        assert _state(stage, scene["integration"])["grounds_of"] == [
            {"target_no": scene["target"], "successor_no": scene["successor"]}
        ]
        assert "grounds_of" not in _state(stage, scene["implementation"])
        # 남은 가지는 X 아래, 다른 자식은 N 아래.
        assert nos(_state(stage, scene["target"])["child_nos"]) == [scene["cause"]]
        assert nos(_state(stage, scene["successor"])["child_nos"]) == [scene["other"]]
    finally:
        stage.close()


def test_a_reflection_outside_the_target_leaves_no_kept_branch(tmp_path: Path) -> None:
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        # X 밖의 reflection을 후계보다 먼저 세운다(후계는 근거 뒤에 쓰인다).
        elsewhere = stage.number_of(
            "근거 설계", STRUCTURE, stage.number_of("근거 컨셉", CONCEPT)
        )
        knot = stage.verdict_under(elsewhere)
        scene = _scene(stage)

        retired = stage.supersede(scene["target"], scene["successor"], knot)

        assert retired["ok"], retired
        assert retired["result"]["migrated_children"] == 2
        assert "kept_child_no" not in retired["result"]
    finally:
        stage.close()


def test_the_kept_integration_waits_for_the_reviewer(tmp_path: Path) -> None:
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        scene = _scene(stage)
        retired = stage.supersede(scene["target"], scene["successor"], scene["integration"])
        assert retired["ok"], retired

        declared = stage.write.declare_roles({"role_names": ["reviewer"]})
        assert declared["ok"], declared
        waiting = stage.read.get_waiting_work({"origin_no": stage.generation()})
        assert waiting["ok"], waiting
        ready = [row["node_no"] for row in waiting["result"]["ready_rows"]]
        assert scene["integration"] in ready
    finally:
        stage.close()
