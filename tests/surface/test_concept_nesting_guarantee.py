"""세대 바로 아래 층의 자기 전이 보증을 실 조립에서 잰다.

«컨셉 → 구조설계»만 적은 도메인(사용자 정의 사슬의 흔한 꼴)에서 세대 아래 컨셉이
상한에 닿으면, 상한 거절이 가리키는 기존 컨셉 아래로 새 컨셉을 쓰고
옮길 수 있어야 한다. 보증이 없으면 이 길이 전이 검사에서 막혀 한 세대가 컨셉 여덟로
끝난다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
from stage_definition_stage import definition_of
from surface_stage import SurfaceStage

from lncontext.body.child_cap import SAME_STAGE_CHILDREN_MAX
from lncontext.body.stage_definition import StageDefinition
from lncontext.interface_text import (
    REASON_CHILDREN_AT_CAP,
    REFUSAL_FIX_ARGUMENT,
    ROOT_NODE_NO,
)

ROOT = "프로젝트"
GENERATION = "세대"
CONCEPT = "컨셉"
STRUCTURE = "구조설계"


def _narrow_domain() -> StageDefinition:
    """컨셉의 자기 전이를 적지 않은 사용자 정의 사슬."""
    return definition_of(
        (
            ROOT, GENERATION, CONCEPT, STRUCTURE, "동작설계",
            "구현", "통합", "반성", "창고",
        ),
        {
            ROOT: (GENERATION, "창고"),
            GENERATION: (CONCEPT,),
            CONCEPT: (STRUCTURE,),
            STRUCTURE: ("동작설계",),
            "동작설계": ("구현",),
            "구현": ("통합",),
            "통합": ("반성",),
            "반성": (),
            "창고": ("창고",),
        },
    )


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(
        str(tmp_path / "vault.sqlite3"), initial_definition=_narrow_domain()
    )
    try:
        yield built
    finally:
        built.close()


def _full_generation(stage: SurfaceStage) -> Dict[str, Any]:
    generation = stage.number_of("세대 1", GENERATION, ROOT_NODE_NO)
    concepts: List[int] = [
        stage.number_of(f"컨셉 {i}", CONCEPT, generation)
        for i in range(SAME_STAGE_CHILDREN_MAX)
    ]
    return {"generation": generation, "concepts": concepts}


def test_a_ninth_concept_goes_under_the_concept_the_refusal_names(
    stage: SurfaceStage,
) -> None:
    tree = _full_generation(stage)

    refused = stage.draft("아홉째 컨셉", CONCEPT, tree["generation"])
    assert not refused["ok"], refused
    faults = [
        fault
        for fault in refused["rejection"]["faults"]
        if fault.get("reason_tag") == REASON_CHILDREN_AT_CAP
    ]
    assert len(faults) == 1, refused
    assert faults[0]["code"] == REFUSAL_FIX_ARGUMENT
    assert faults[0]["expected"]["parent_nos"] == tree["concepts"]

    nested = stage.plant("아홉째 컨셉", CONCEPT, tree["concepts"][0])
    assert nested["ok"], nested


def test_an_existing_concept_moves_under_another_concept(
    stage: SurfaceStage,
) -> None:
    tree = _full_generation(stage)
    moving, upper = tree["concepts"][1], tree["concepts"][0]

    moved = stage.write.move_concept_subtree(
        {
            "concept_no": moving,
            "new_parent_no": upper,
            "expected_body_text": stage.body_of(moving),
            "reason_text": "상위 컨셉의 일부다",
            "author_text": "시험",
        }
    )

    assert moved["ok"], moved
    assert moved["result"]["new_parent_no"] == upper
    # 자리가 하나 비었으므로 세대 아래에 새 컨셉이 다시 선다.
    assert stage.draft("새 컨셉", CONCEPT, tree["generation"])["ok"]
