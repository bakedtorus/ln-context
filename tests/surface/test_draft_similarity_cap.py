"""Similarity search holds at most 15 hits, in a draft confrontation and in retrieve_nodes.

The section once filled the whole search cap of 50 with unrelated nodes, and the commit had to answer every one of
them. One cap of 15 now holds for the draft's similarity section, the commit's drift confrontation and
retrieve_nodes; a caller wanting more searches again with other words.
"""

from __future__ import annotations

from pathlib import Path

from surface_stage import CONCEPT, STRUCTURE, SurfaceStage, index_nos, stage_settings

from lncontextservice.confrontation_policy import SIMILARITY_CAP_DEFAULT
from lncontextservice.surface.surface_settings import RETRIEVE_OUTPUT_COUNT

TOPIC = "초안 대면 상한 시험 가나다라 마바사"


def _planted(path: str) -> None:
    stage = SurfaceStage(path, settings=stage_settings())
    try:
        # Eight children at most per parent: five concepts with four structures each.
        for i in range(5):
            concept = stage.number_of(f"{TOPIC} 컨셉 {i}", CONCEPT)
            for j in range(4):
                stage.number_of(f"{TOPIC} 구조 {i} {j}", STRUCTURE, concept)
    finally:
        stage.close()


def test_the_draft_similarity_cap_is_ten() -> None:
    assert SIMILARITY_CAP_DEFAULT == 10  # 설계


def test_a_draft_shows_at_most_the_policy_cap_and_a_recall_its_output_count(tmp_path: Path) -> None:
    path = str(tmp_path / "cap.sqlite3")
    _planted(path)
    stage = SurfaceStage(path, settings=stage_settings())
    try:
        opened = stage.draft("정한다", CONCEPT, body=f"{TOPIC} 새 컨셉의 본문")
        assert opened["ok"], opened
        report = opened["result"]["similarity_report"]
        similar = index_nos(report["similar_nos"])
        # The similarity search is held to the policy cap; the stage's policy opens the floor. The draft's
        # same-parent concepts stand in the sibling cell, so the similarity cell can hold fewer than the search met.
        assert len(similar) <= SIMILARITY_CAP_DEFAULT
        assert report["above_threshold_count"] == SIMILARITY_CAP_DEFAULT
        assert "relation_answer_nos" not in opened["result"]  # 설계
        # retrieve answers its own output count, not the search cap.
        recalled = stage.read.retrieve_nodes({"query_text": f"{TOPIC} 새 컨셉", "candidate_cosine_floor": -1})
        assert recalled["ok"], recalled
        assert len(recalled["result"]["node_nos"]) == RETRIEVE_OUTPUT_COUNT
        assert recalled["result"]["candidate_count"] > RETRIEVE_OUTPUT_COUNT
    finally:
        stage.close()
