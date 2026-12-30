"""리뷰 증거(설계 아래 reflection) — 형제 프로세스가 쓴 node가 이 프로세스의 BM25 낱말 색인에 드는가.

낱말 색인은 처음 쓰일 때 검색 가능 현행 전량으로 서고, 그 뒤에는 이 프로세스의 admit·retract만 그것을
고친다. 벡터 색인은 저장소 옆의 디스크 파일 한 벌이라 형제 프로세스의 편입이 이 프로세스에도 보이고, 따라잡기
(IndexCatchup → ItemCorpusIndexer.absorb)는 장부 지문이 같으면 admit를 부르지 않는다. 그래서 낱말 색인이 선 뒤 형제가
쓴 node는 이 프로세스의 BM25에 들지 않는다. 임베더가 죽은 retrieve는 BM25만으로 답하므로 그
node를 찾지 못한다.

무대: 같은 색인 디렉터리 위에 색인기 둘(이 프로세스와 형제)을 세우고, 형제의 색인기로 node 하나를 심은 뒤, 이
프로세스의 따라잡기를 돌리고 임베더를 죽여 retrieve한다.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from read_stage import ReadStage, fake_indexer
from write_stage import CONCEPT

from lncontext.body.confrontation import RetrieveCounts
from lncontext.body.corpus_reading import EMBEDDER_DOWN
from lncontextservice.surface.index_catchup import IndexCatchup

_COUNTS = RetrieveCounts(output=5, candidates=10, cosine_floor=-1.0)


def test_control_a_node_this_process_wrote_is_found_by_bm25_when_the_embedder_is_down() -> None:
    # 대조: 같은 무대에서 이 프로세스가 쓴 node는 낱말 색인이 선 뒤에도 admit로 들어가 BM25가 찾는다.
    stage = ReadStage(floor=-1.0)
    try:
        stage.plant("검색 컨셉 하나", CONCEPT, body="이미 있던 본문")
        stage.recall.build("이미 있던 본문", stage.budget(), card_total=0, counts=_COUNTS)
        written = stage.plant("형제 컨셉", CONCEPT, body="형제가 쓴 파랑새 이야기")
        stage.embedder.fails = True
        report = stage.recall.build("파랑새 이야기", stage.budget(), card_total=0, counts=_COUNTS)
        assert report.degradation() == EMBEDDER_DOWN
        assert written in report.numbers()
    finally:
        stage.close()


def test_a_node_a_sibling_process_wrote_is_found_by_bm25_when_the_embedder_is_down() -> None:
    with tempfile.TemporaryDirectory() as workspace:
        root = Path(workspace)
        stage = ReadStage(floor=-1.0, index_root=root)
        try:
            stage.plant("검색 컨셉 하나", CONCEPT, body="이미 있던 본문")
            catchup = IndexCatchup(stage.write.ctx, stage.indexer)
            catchup.initialize()
            # 이 프로세스의 첫 retrieve가 낱말 색인을 세운다.
            stage.recall.build("이미 있던 본문", stage.budget(), card_total=0, counts=_COUNTS)

            # 형제 프로세스: 같은 색인 디렉터리 위의 제 색인기로 node 하나를 쓴다.
            own = stage.indexer
            sibling = fake_indexer(root, stage.embedder)
            stage.write.corpus = sibling  # type: ignore[assignment]
            written = stage.plant("형제 컨셉", CONCEPT, body="형제가 쓴 파랑새 이야기")
            stage.write.corpus = own  # type: ignore[assignment]

            # 표면 진입의 따라잡기는 이제 판을 폴링하지 않는다(저장소는 한 프로세스가 소유해 형제의 쓰기가
            # 없다) — 복구가 없으면 아무것도 읽지 않는다.
            assert catchup.catch_up() == ()
            # 벡터 색인은 디스크 한 벌이라 형제의 편입이 이 프로세스에도 보인다.
            assert stage.indexer.covers(written) is True
            # 지문이 같아 벡터를 건너뛰는 absorb도 낱말 색인에는 넣는다. 그 absorb를 지금 부르는
            # 자리는 색인 복구 뒤의 재생이고, 여기서는 그 재생이 하듯 현행을 넘긴다.
            head = stage.write.ctx.items().current(written)
            assert head is not None
            assert stage.indexer.absorb({written: (head.gist, head.body)}) == 0, "no vector was embedded again"

            stage.embedder.fails = True
            report = stage.recall.build("파랑새 이야기", stage.budget(), card_total=0, counts=_COUNTS)
            assert report.degradation() == EMBEDDER_DOWN
            assert written in report.numbers()
            sibling.close()
        finally:
            stage.close()
