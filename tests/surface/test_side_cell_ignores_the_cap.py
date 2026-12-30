"""리뷰 증거(설계 아래 reflection) — 대면 정책의 상한이 옆 칸의 수를 바꾸지 않는가.

설계는 대면의 유사도 상한을 주변 node 밖의 몫에만 건다고 정했고, 설계는 «비슷한 node 스물을 심은
저장소에서 위·옆 칸의 수가 그대로다»를 끝나는 조건에 두었다. 같은 부모 아래 같은 낱말의 concept 다섯을 심고, 상한 1과
상한 10의 정책 아래에서 같은 부모의 concept 초안을 열어 옆 칸(sibling_nos)이 다섯 모두를 싣는지 본다.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import List

import pytest
from surface_stage import CONCEPT, SurfaceStage, index_nos

from lncontextservice.confrontation_policy import POLICY_FILE_NAME

WORDS = "등대지기 조수 기록 장부 밀물 썰물"


@pytest.mark.parametrize("cap", [1, 10])
def test_the_side_cell_carries_every_sibling_whatever_the_cap(tmp_path: Path, cap: int) -> None:
    database = tmp_path / "vault.sqlite3"
    (database.parent / POLICY_FILE_NAME).write_text(
        json.dumps({"similarity_floor": -1, "similarity_cap": cap}), encoding="utf-8")
    stage = SurfaceStage(str(database), confrontation_floor=None)
    try:
        siblings: List[int] = [stage.number_of(f"{WORDS} {index}", CONCEPT) for index in range(5)]
        answer = stage.draft(f"{WORDS} 새", CONCEPT, body=WORDS)
        assert answer["ok"], answer
        report = answer["result"]["similarity_report"]
        assert set(siblings) <= set(index_nos(report.get("sibling_nos", [])))
        assert len(index_nos(report.get("similar_nos", []))) <= cap
    finally:
        stage.close()
