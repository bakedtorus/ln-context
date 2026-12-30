"""리뷰 증거(설계 아래 reflection) — 문턱을 지난 후보가 출력 수 이하일 때 retrieve가 리랭커를 쓰는가.

설계는 retrieve에 리랭커를 적용한다고 정했다. 요청한 두 수가 같으면 리랭크 없이 안내 고지를 싣는다.
요청한 후보 수가 출력 수보다 커도, 코사인 문턱을 지난 후보가 출력 수 이하로 남으면 retrieve는 리랭커를 부르지
않고 후보 차례로 내며, 안내도 경고도 싣지 않는다. 대조로, 후보가 출력보다 많으면 같은 무대에서 리랭커가 불린다.
"""

from __future__ import annotations

from typing import List, Sequence

from read_stage import ReadStage
from write_stage import CONCEPT

from lncontext.body.confrontation import RetrieveCounts
from lncontext.search.reranker_client import Reranker


class _Scripted:
    def __init__(self) -> None:
        self.calls: List[Sequence[str]] = []

    def __call__(self, query: str, documents: Sequence[str]) -> List[float]:
        self.calls.append(tuple(documents))
        return [float(len(one)) for one in documents]


def _stage(script: _Scripted) -> ReadStage:
    stage = ReadStage(floor=-1.0, reranker=Reranker(script, "scripted"))
    for index in range(6):
        stage.plant(f"검색 컨셉 {index}", CONCEPT, body="검색 본문" + " 길이" * index)
    return stage


def test_control_more_candidates_than_output_call_the_reranker() -> None:
    script = _Scripted()
    stage = _stage(script)
    try:
        report = stage.recall.build("검색 본문", stage.budget(), card_total=0,
                                    counts=RetrieveCounts(output=3, candidates=20, cosine_floor=-1.0))
        assert report.boundary()["candidate_count"] > 3
        assert len(script.calls) == 1 and report.boundary()["reranked_flag"] is True
    finally:
        stage.close()


def test_candidates_at_or_below_the_output_count_are_still_reranked() -> None:
    script = _Scripted()
    stage = _stage(script)
    try:
        report = stage.recall.build("검색 본문", stage.budget(), card_total=0,
                                    counts=RetrieveCounts(output=10, candidates=20, cosine_floor=-1.0))
        assert 1 < report.boundary()["candidate_count"] <= 10
        assert len(script.calls) == 1 and report.boundary()["reranked_flag"] is True
    finally:
        stage.close()
