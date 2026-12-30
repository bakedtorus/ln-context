"""retrieve 후보의 차례 규칙."""

from __future__ import annotations

from lncontext.search.retrieve_ranking import floor_passing, rerank_order, rrf_fuse


def test_rrf_sums_reciprocal_ranks_and_breaks_ties_by_embedder_rank_then_number() -> None:
    # 7은 두 목록의 1위라 맨 앞이다. 3과 9는 각 목록의 2위로 점수가 같아 임베더 순위(3)가 앞이다.
    assert rrf_fuse([7, 3], [7, 9]) == [7, 3, 9]
    # 낱말 목록에만 있는 두 번호는 점수가 같으면 번호 순이다.
    assert rrf_fuse([], [5, 4]) == [5, 4]
    assert rrf_fuse([1], [8], [6]) == [1, 6, 8]


def test_floor_drops_known_low_cosines_and_keeps_unknown_ones() -> None:
    ordered = [1, 2, 3, 4]
    cosine = {1: 0.9, 2: 0.5, 4: 0.71}
    assert floor_passing(ordered, cosine, 0.7, 10) == [1, 3, 4]
    assert floor_passing(ordered, cosine, 0.7, 2) == [1, 3]


def test_rerank_orders_by_score_then_candidate_order() -> None:
    assert rerank_order([4, 5, 6], [0.1, 0.9, 0.1]) == [5, 4, 6]
