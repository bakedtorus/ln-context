"""retrieve_nodes의 고정된 수와 문턱 인자, 응답 칸, 리랭커 배선의 환경."""

from __future__ import annotations

from typing import Any, Dict

import pytest
from surface_stage import SurfaceStage

from lncontext.interface_text import STAGE_CONCEPT as CONCEPT_NAME
from lncontextservice.surface.mcp_server import build_server
from lncontextservice.surface.surface_settings import RETRIEVE_CANDIDATE_COUNT, RETRIEVE_OUTPUT_COUNT


def _refusal(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert answer["ok"] is False, answer
    (fault,) = answer["rejection"]["faults"]
    return fault


@pytest.mark.parametrize("value", [-1.5, 1.01])
def test_a_floor_outside_the_range_is_refused_by_the_shape(stage: SurfaceStage, value: float) -> None:
    fault = _refusal(stage.read.retrieve_nodes({"query_text": "무엇", "candidate_cosine_floor": value}))
    assert fault["code"] == "FIX_ARGUMENT" and fault["argument_name"] == "candidate_cosine_floor"


@pytest.mark.parametrize("name", ["output_node_count", "rerank_candidate_count"])
def test_the_counts_are_not_arguments(stage: SurfaceStage, name: str) -> None:
    # 출력 15·후보 50은 고정이다 — 그 이름을 보내면 모르는 인자로 거절되고 검색은 돌지 않는다.
    calls = stage.embedder.calls
    fault = _refusal(stage.read.retrieve_nodes({"query_text": "무엇", name: 10}))
    assert fault["code"] == "FIX_ARGUMENT" and name in str(fault)
    assert stage.embedder.calls == calls


def test_a_floor_that_is_not_a_number_is_refused(stage: SurfaceStage) -> None:
    fault = _refusal(stage.read.retrieve_nodes({"query_text": "무엇", "candidate_cosine_floor": "0.5"}))
    assert fault["argument_name"] == "candidate_cosine_floor" and fault["expected"] == "number"


def test_the_fixed_counts_stand_and_the_three_fields_are_always_there(stage: SurfaceStage) -> None:
    # 한 부모 아래 같은 stage 자식은 여덟까지라 여덟씩 앞 컨셉 아래로 단다.
    planted = []
    for index in range(RETRIEVE_OUTPUT_COUNT + 2):
        parent = None if index < 8 else planted[index // 8 - 1]
        planted.append(stage.number_of(f"검색 컨셉 {index}", CONCEPT_NAME, parent))
    result = stage.read.retrieve_nodes({"query_text": "검색 컨셉", "candidate_cosine_floor": -1})["result"]
    assert len(result["node_nos"]) == RETRIEVE_OUTPUT_COUNT == 15
    assert RETRIEVE_OUTPUT_COUNT < result["candidate_count"] <= RETRIEVE_CANDIDATE_COUNT == 50
    assert result["lexical_fused_flag"] is True and result["reranked_flag"] is False
    # 시험 조립에는 리랭커가 없다 — 경고가 맨 앞에 선다.
    first = result["notices"][0]
    assert first["kind_tag"] == "reranker_unavailable" and first["reason_tag"] == "reranker_not_configured"


def test_the_description_names_the_floor_argument_and_the_fixed_counts(stage: SurfaceStage) -> None:
    server = build_server(stage.assembly)
    listed = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert listed is not None
    described = next(tool["description"] for tool in listed["result"]["tools"] if tool["name"] == "retrieve_nodes")
    for line in ("candidate_cosine_floor (number, optional)",
                 f"at most {RETRIEVE_OUTPUT_COUNT} nodes, reranked from at most {RETRIEVE_CANDIDATE_COUNT} candidates",
                 "candidate_count", "lexical_fused_flag", "reranked_flag", "reranker_unavailable", "lexical_fallback"):
        assert line in described, line
    for gone in ("verbatim_count", "verbatim pass", "output_node_count", "rerank_candidate_count", "rerank_not_applied"):
        assert gone not in described, gone


def test_the_product_floor_default_is_the_measured_value(tmp_path) -> None:  # noqa: ANN001
    from lncontextservice.surface.surface_settings import RETRIEVE_CANDIDATE_FLOOR_DEFAULT, SurfaceSettings
    from surface_stage import stage_settings
    assert SurfaceSettings().retrieve_candidate_floor() == RETRIEVE_CANDIDATE_FLOOR_DEFAULT == 0.7
    stage = SurfaceStage(str(tmp_path / "floor.sqlite3"), settings=stage_settings(retrieve_candidate_floor=0.999))
    try:
        stage.number_of("검색 컨셉", CONCEPT_NAME)
        result = stage.read.retrieve_nodes({"query_text": "전혀 다른 물음"})["result"]
        assert result["candidate_count"] == 0  # 설정의 문턱이 기본으로 걸렸다.
        opened = stage.read.retrieve_nodes({"query_text": "전혀 다른 물음", "candidate_cosine_floor": -1})["result"]
        assert opened["candidate_count"] >= 1  # 호출의 값이 기본을 이긴다.
    finally:
        stage.close()
