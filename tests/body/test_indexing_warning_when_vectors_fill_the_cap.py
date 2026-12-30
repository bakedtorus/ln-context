"""리뷰 증거(설계 아래 reflection) — 색인이 차는 동안의 초안 대면이 언제나 경고를 다는가.

설계는 임베더가 죽었거나 색인이 아직 차지 않은 동안 두 응답(retrieve와 초안 대면)이 저하 라벨과 경고를 단다고
정했고, 설계는 그 경고를 notices 맨 앞의 lexical_fallback(indexing)으로 정했다. 대면 confront는 벡터 히트가 이미
상한을 채워 BM25 몫의 자리가 없으면 그 경고를 싣지 않는다. 대조로, 자리가 남는 같은 무대에서는 경고가 선다.
"""

from __future__ import annotations

from read_stage import ReadStage
from write_stage import CONCEPT

from lncontext.body.corpus_reading import INDEXING
from lncontext.interface_text import NOTICE_LEXICAL_FALLBACK


def _half_indexed(cap: int) -> ReadStage:
    stage = ReadStage(floor=-1.0, cap=cap)
    for index in range(6):
        stage.plant(f"검색 컨셉 {index}", CONCEPT, body="검색 본문" + " 길이" * index)
    planted = sorted(stage.corpus.rows(None))
    stage.strip_index(keep=planted[:4])
    return stage


def test_control_the_indexing_warning_leads_when_the_cap_leaves_room() -> None:
    stage = _half_indexed(cap=10)
    try:
        reading = stage.confrontation.confront("검색 컨셉\n검색 본문")
        assert reading.degradation == INDEXING
        assert reading.notices and reading.notices[0].kind == NOTICE_LEXICAL_FALLBACK
    finally:
        stage.close()


def test_the_indexing_warning_leads_even_when_vector_hits_fill_the_cap() -> None:
    stage = _half_indexed(cap=2)
    try:
        reading = stage.confrontation.confront("검색 컨셉\n검색 본문")
        assert reading.degradation == INDEXING
        assert len(reading.hits) == 2
        assert reading.notices and reading.notices[0].kind == NOTICE_LEXICAL_FALLBACK
    finally:
        stage.close()
