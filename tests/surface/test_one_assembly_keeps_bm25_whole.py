"""리뷰 증거 — 한 저장소에 조립은 하나라 BM25가 놓치는 쓰기가 없다.

예전에는 같은 프로세스의 둘째 조립이 쓴 노드가 첫 조립의 낱말 색인(BM25)에 들지 않아, 임베더가 죽은 retrieve가 그 노드를
찾지 못했다. 설계가 같은 저장소의 둘째 조립을 거절하므로 그 창은 서지 않는다. 남은 길은 조립 하나뿐이고,
그 조립이 낱말 색인을 세운 뒤에 쓴 노드는 그 조립의 쓰기 대면이 낱말 색인에 넣어, 임베더가 죽어도 BM25가 찾는다.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from surface_stage import CONCEPT, FakeEmbedder, SurfaceStage, stage_settings

from lncontext.store.store_ownership import StoreAlreadyOwnedError
from lncontextservice.surface.service_assembly import ServiceAssembly


def _numbers(answer: dict) -> set[int]:
    assert answer["ok"], answer
    return {int(str(one).rstrip("ovfclt")) for one in answer["result"]["node_nos"]}


def test_a_node_written_after_bm25_stood_is_found_with_the_embedder_down(tmp_path: Path) -> None:
    database = tmp_path / "project" / ".ln_context" / "store.sqlite3"
    stage = SurfaceStage(str(database))
    try:
        stage.number_of("검색 컨셉 하나", CONCEPT, body="이미 있던 본문")
        # The first retrieve builds this assembly's word index over the current nodes.
        assert _numbers(stage.read.retrieve_nodes({"query_text": "이미 있던 본문", "candidate_cosine_floor": -1}))
        with pytest.raises(StoreAlreadyOwnedError) as refused:
            ServiceAssembly.open(database_path=str(database), cache_path=str(tmp_path / "second-cache"),
                                 settings=stage_settings(), embedder=FakeEmbedder())
        assert refused.value.within_process is True, "no second assembly writes beside the word index"
        written = stage.number_of("나중 컨셉", CONCEPT, body="나중에 쓴 파랑새 이야기")
        stage.embedder.fails = True
        found = stage.read.retrieve_nodes({"query_text": "파랑새 이야기", "candidate_cosine_floor": -1})
        assert written in _numbers(found), found
    finally:
        stage.close()
