"""디스크 색인의 공개 계약 — 등가·고아·철거·재구축.

동작설계가 든 검증 여섯 중 넷이 여기 산다(나머지 둘 — 회수율과 프로세스 사이
가시·경합 — 은 제 파일에 있다):

- **판이 없는 경로가 메모리 전수 기준과 순위·점수까지 같다.** 이 경로가 정확
  계산의 기준이므로, 여기가 어긋나면 라우팅의 회수율은 아무것도 뜻하지 않는다.
- **고아는 답에 안 나타나고 재구축이 거둔다.** 행렬에 덧붙였으나 장부 커밋 전에
  죽은 자리다 — 읽기가 장부를 통해서만 행에 닿으므로 답에는 없고, 자리는 먹는다.
- **철거된 항목이 답에 없고 재구축 뒤 답이 같다.**
- **덧붙임은 항목 단위 원자 교체다** — 옛 조각이 남으면 «옛 본문이 정본으로
  검색되는 창»이 영구히 열린다.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from index_stage import (
    ClusteredVectors,
    exhaustive,
    numbers_of,
    open_index,
    pieces,
    plant,
    stage_policy,
)

from lnsealedrecord.index_layout import IndexLayout
from lnsealedrecord.result_breadth import ResultBreadth
from lnsealedrecord.vector_matrix import VectorMatrix

BREADTH = ResultBreadth(cap=10)


# ── 등가: 판이 없는 경로 = 메모리 전수 ────────────────────────────────────


def test_the_unrouted_path_matches_the_in_memory_exhaustive_baseline(
    tmp_path: Path,
) -> None:
    """순위도 점수도 같다 — 이 경로가 «정확»의 정의다."""
    material = ClusteredVectors()
    index = open_index(tmp_path)
    planted = plant(index, material, items=60)

    for _ in range(10):
        query = material.query()
        answer = index.search(query, BREADTH)
        expected = exhaustive(planted, query, BREADTH)

        assert numbers_of(answer) == [item_no for item_no, _ in expected]
        for match, (_, score) in zip(answer, expected):
            assert match.score() == pytest.approx(score, rel=1e-5)


def test_the_answer_carries_the_winning_piece_not_just_the_item(
    tmp_path: Path,
) -> None:
    """접힌 줄의 내용 = **이긴 조각**이다(구간 표식과 지문이 그 조각의 것)."""
    material = ClusteredVectors()
    index = open_index(tmp_path)
    plant(index, material, items=8, chunks_each=4)

    hit = index.search(material.query(), ResultBreadth(cap=1))[0]

    expected = pieces(int(hit.path()), 4)
    labels = {chunk.region(): chunk.content_hash() for chunk in expected}
    assert hit.region() in labels
    assert hit.content_hash() == labels[hit.region()]


def test_an_allowed_set_filters_before_the_cosine(tmp_path: Path) -> None:
    """스코프는 코사인 **전에** 진다 — 밖의 히트가 자리를 먹지 않는다."""
    material = ClusteredVectors()
    index = open_index(tmp_path)
    plant(index, material, items=30)

    allowed = {3, 7, 11}
    answer = index.search(material.query(), BREADTH, allowed)

    assert set(numbers_of(answer)) <= allowed
    assert len(answer) == len(allowed)


def test_an_empty_index_answers_empty(tmp_path: Path) -> None:
    """한 행도 없으면 빈손이다 — 열 행렬이 아직 없다."""
    index = open_index(tmp_path)
    assert index.search([1.0, 0.0], BREADTH) == []
    assert index.covered() == 0
    assert index.max_covered_item() == 0


# ── 편입은 항목 단위 원자 교체 ────────────────────────────────────────────


def test_re_admitting_replaces_the_old_pieces_instead_of_piling_them_up(
    tmp_path: Path,
) -> None:
    """옛 조각이 남으면 «옛 본문이 정본으로 검색되는 창»이 영구히 열린다."""
    material = ClusteredVectors()
    index = open_index(tmp_path)
    plant(index, material, items=5)
    before = index.row_totals()

    fresh = material.rows(2)
    assert index.admit(3, pieces(3, 2), fresh.tolist()) == 2

    total, live = index.row_totals()
    assert total == before[0] + 2          # 행렬은 덧붙이기만 한다
    assert live == before[1] - 3 + 2       # 옛 조각 셋이 꺼지고 둘이 앉는다
    assert index.covers(3) is True
    answer = index.search(fresh[0].tolist(), ResultBreadth(cap=1))
    assert numbers_of(answer) == [3]


def test_an_empty_piece_bundle_only_turns_the_rows_off(tmp_path: Path) -> None:
    """빈 조각 묶음 = 그 항목의 행을 끄는 것으로 끝난다."""
    material = ClusteredVectors()
    index = open_index(tmp_path)
    plant(index, material, items=4)

    assert index.admit(2, [], []) == 0

    assert index.covers(2) is False
    assert 2 not in index.live_items()


def test_a_mismatched_piece_and_vector_count_is_refused_loudly(
    tmp_path: Path,
) -> None:
    """조각과 벡터는 자리로 맞물린다 — 어긋나면 조용히 자르지 않는다."""
    index = open_index(tmp_path)
    with pytest.raises(ValueError):
        index.admit(1, pieces(1, 3), ClusteredVectors().rows(2).tolist())


# ── 철거 ──────────────────────────────────────────────────────────────────


def test_a_retracted_item_leaves_the_answer_and_stays_gone_after_a_rebuild(
    tmp_path: Path,
) -> None:
    """철거된 항목은 답에 없고, 재구축이 그 자리를 실제로 걷어낸다."""
    material = ClusteredVectors()
    index = open_index(tmp_path)
    plant(index, material, items=20)
    query = material.query()
    doomed = numbers_of(index.search(query, ResultBreadth(cap=1)))[0]

    index.retract(doomed)
    after = index.search(query, BREADTH)
    assert doomed not in numbers_of(after)

    assert index.rebuild() is True
    rebuilt = index.search(query, BREADTH)
    assert numbers_of(rebuilt) == numbers_of(after)
    total, live = index.row_totals()
    assert total == live  # 죽은 행이 실제로 사라졌다


def test_retracting_an_unknown_number_is_a_quiet_no_op(
    tmp_path: Path,
) -> None:
    """색인은 파생 상태라 «없던 것을 지웠다»가 오류가 아니다."""
    index = open_index(tmp_path)
    plant(index, ClusteredVectors(), items=3)
    index.retract(9_999)
    assert index.covered() == 3


# ── 고아: 행렬에 붙었으나 장부가 모르는 행 ────────────────────────────────


def test_an_orphan_row_never_shows_up_and_the_rebuild_reaps_it(
    tmp_path: Path,
) -> None:
    """장부 커밋 전에 죽은 자리 — 답에는 없고, 자리는 먹고, 재구축이 거둔다.

    읽기가 **장부를 통해서만** 행에 닿으므로 고아는 구조적으로 답에 못 나온다.
    그러나 행렬의 길이는 늘어나므로 재구축의 저울에는 오른다.
    """
    material = ClusteredVectors()
    index = open_index(tmp_path, policy=stage_policy(rebuild_ratio=0.1))
    planted = plant(index, material, items=20)
    seen = index.row_totals()

    # 행렬에만 덧붙인다 = 편입이 장부 커밋 직전에 죽은 그림.
    layout = IndexLayout.beside(
        str(tmp_path / "one" / "embed_cache.sqlite3"), "test-embedder|index"
    )
    matrix = VectorMatrix(layout.matrix_path(0), material.dimension())
    orphans = material.rows(30)
    matrix.append_units(orphans)

    query = [float(one) for one in orphans[0]]
    answer = index.search(query, BREADTH)
    assert set(numbers_of(answer)) <= set(planted)   # 고아는 못 나온다
    assert index.row_totals() == seen                # 장부는 그대로다

    assert index.wants_rebuild() is True
    assert index.rebuild() is True
    rebuilt = VectorMatrix(
        layout.matrix_path(layout.current_pair()), material.dimension()
    )
    assert rebuilt.row_count() == index.row_totals()[1]
    assert numbers_of(index.search(query, BREADTH)) == numbers_of(answer)


def test_a_ledger_row_beyond_the_matrix_is_dropped_loudly(
    tmp_path: Path,
) -> None:
    """장부가 가리키는데 행렬에 없다 — 그 행을 버리고 재구축을 예약한다.

    조용히 0점으로 두면 «왜 이 항목만 안 나오나»가 어디에서도 안 나온다.
   무대는 행렬 파일을 잘라 그 어긋남을 만든다.
    """
    material = ClusteredVectors()
    index = open_index(tmp_path)
    plant(index, material, items=10)
    query = material.query()
    layout = IndexLayout.beside(
        str(tmp_path / "one" / "embed_cache.sqlite3"), "test-embedder|index"
    )
    kept = 5 * material.dimension() * np.dtype(np.float16).itemsize
    with open(layout.matrix_path(0), "rb+") as handle:
        handle.truncate(kept)

    answer = index.search(query, BREADTH)

    assert len(answer) <= 2          # 다섯 행 = 항목 두 개 남짓
    assert index.wants_rebuild() is True


# ── 이름 변경 유실 뒤의 상태 — 포인터는 옛 쌍, 새 쌍 파일은 남음 ──────────────


def test_a_pointer_left_at_the_previous_pair_opens_that_pair_and_allocates_past_both(
    tmp_path: Path,
) -> None:
    """디렉터리 fsync 없는 플랫폼에서 rename 이 유실된 한 상태.

    증명하는 것은 그 상태 하나다 — 옛 쌍이 보존되어 있으므로 색인은 옛 쌍으로
    열리고 답하며, 다음 번호는 남아 있는 새 쌍 파일을 건너뛰어 발급된다. 전원
    장애가 남길 수 있는 다른 상태는 이 시험의 대상이 아니다.
    """
    material = ClusteredVectors()
    index = open_index(tmp_path)
    planted = plant(index, material, items=20)
    query = material.query()
    before = numbers_of(index.search(query, BREADTH))
    assert index.rebuild() is True
    layout = IndexLayout.beside(
        str(tmp_path / "one" / "embed_cache.sqlite3"), "test-embedder|index"
    )
    rebuilt_pair = layout.current_pair()
    assert rebuilt_pair == 1
    assert layout.matrix_path(1).exists() and layout.ledger_path(1).exists()
    index.close()

    # 이름 변경 유실의 관측 상태: 포인터 파일만 옛 쌍으로 되돌아가 있다.
    (layout.matrix_path(0).parent / "current").write_text("0\n", encoding="utf-8")

    reopened = open_index(tmp_path)
    assert layout.current_pair() == 0
    assert set(numbers_of(reopened.search(query, BREADTH))) == set(before)
    assert set(numbers_of(reopened.search(query, BREADTH))) <= set(planted)
    assert layout.unused_pair() == 2                     # 남은 새 쌍 1 을 건너뛴다
    assert layout.matrix_path(1).exists()                # 새 쌍 파일은 손대지 않았다
    assert reopened.rebuild() is True
    assert layout.current_pair() == 2
    reopened.close()
