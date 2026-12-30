"""retrieve_ranking — retrieve 후보의 차례를 정하는 순수 규칙.

:func:`rrf_fuse` 는 설계의 합치기다: 목록마다 순위 r(1부터)에 1/(60+r)를 더하고, 같으면 임베더 순위, 다음 번호
순이다. :func:`floor_passing` 은 코사인이 문턱 아래인 번호를 빼고 앞에서 N개를 둔다 — 코사인을 모르는 번호(색인이
아직 덮지 못한 것)는 문턱으로 잴 수 없으므로 남긴다. :func:`rerank_order` 는 리랭커 점수 내림차순(같으면 후보 차례)이다.
"""

from __future__ import annotations

import math
from typing import Dict, List, Mapping, Sequence

RRF_K = 60


def rrf_fuse(embedder_top: Sequence[int], *others: Sequence[int]) -> List[int]:
    """임베더 목록과 다른 목록들의 RRF 차례 — 모든 번호를 담는다."""
    score: Dict[int, float] = {}
    embedder_rank = {no: rank for rank, no in enumerate(embedder_top, start=1)}
    for listing in (embedder_top, *others):
        for rank, no in enumerate(listing, start=1):
            score[no] = score.get(no, 0.0) + 1.0 / (RRF_K + rank)
    return sorted(score, key=lambda no: (-score[no], embedder_rank.get(no, math.inf), no))


def floor_passing(ordered: Sequence[int], cosine: Mapping[int, float], floor: float, limit: int) -> List[int]:
    """차례에서 코사인이 *floor* 보다 작은 번호를 빼고 앞에서 *limit* 개 — 코사인을 모르는 번호는 남긴다."""
    kept = [no for no in ordered if no not in cosine or cosine[no] >= floor]
    return kept[:limit]


def rerank_order(candidates: Sequence[int], scores: Sequence[float]) -> List[int]:
    """리랭커 점수 내림차순, 같으면 후보 차례."""
    position = {no: index for index, no in enumerate(candidates)}
    score = dict(zip(candidates, scores))
    return sorted(candidates, key=lambda no: (-score[no], position[no]))


__all__ = ["RRF_K", "floor_passing", "rerank_order", "rrf_fuse"]
