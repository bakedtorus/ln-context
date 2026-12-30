"""ResultBreadth 공개 계약 — 문턱 ∧ 최소 ∧ 상한.

공개 행동은 :meth:`selected` 하나다(한 연산 = 한 경로). 내부 필드는 안
찌른다(단위시험 규약).

줄은 **점수 내림차순으로 이미 정렬돼** 온다는 것이 계약이므로, 시험도 그
모양으로 준다.
"""

from typing import List, Tuple

from lnsealedrecord.result_breadth import ResultBreadth


def _rows(*scores: float) -> List[Tuple[str, float]]:
    """내림차순 (이름, 점수) 줄 — 이름은 자리를 알아보게 붙인다."""
    return [(f"r{n}", score) for n, score in enumerate(scores, start=1)]


_THREE = _rows(0.9, 0.8, 0.7)


# ── 문턱 ───────────────────────────────────────────────────────────────────
def test_default_takes_everything() -> None:
    assert ResultBreadth().selected(_THREE) == ["r1", "r2", "r3"]


def test_default_keeps_negative_scores() -> None:
    """★문턱 없음 = −∞ — 0으로 두면 옛 top-*k*가 조용히 좁아진다."""
    assert ResultBreadth().selected(_rows(-0.4)) == ["r1"]


def test_floor_drops_rows_below_it() -> None:
    assert ResultBreadth.above(0.75).selected(_THREE) == ["r1", "r2"]


def test_floor_at_the_score_keeps_it() -> None:
    assert ResultBreadth.above(0.8).selected(_THREE) == ["r1", "r2"]


def test_floor_can_take_nothing() -> None:
    assert ResultBreadth.above(1.5).selected(_THREE) == []


# ── ★최소 보장 ───────────────────────────────────────────────
def test_least_fills_in_when_the_floor_admits_none() -> None:
    """문턱이 비어도 상위 N은 준다 — 도달이 죽지 않게."""
    breadth = ResultBreadth(floor=1.5, least=2)
    assert breadth.selected(_THREE) == ["r1", "r2"]


def test_least_does_not_shrink_a_wider_floor_result() -> None:
    """최소는 **하한**이지 개수가 아니다 — 문턱이 더 주면 그대로 준다."""
    breadth = ResultBreadth(floor=0.5, least=2)
    assert breadth.selected(_THREE) == ["r1", "r2", "r3"]


def test_least_larger_than_rows_returns_all() -> None:
    assert ResultBreadth(floor=1.5, least=9).selected(_THREE) == [
        "r1", "r2", "r3"
    ]


def test_least_zero_is_the_floor_alone() -> None:
    assert ResultBreadth(floor=1.5, least=0).selected(_THREE) == []


# ── 상한 ───────────────────────────────────────────────────────────────────
def test_no_cap_returns_every_row() -> None:
    assert ResultBreadth.above(0.5).selected(_THREE) == ["r1", "r2", "r3"]


def test_cap_truncates_to_its_size() -> None:
    assert ResultBreadth.top(2).selected(_THREE) == ["r1", "r2"]


def test_cap_larger_than_rows_returns_all() -> None:
    assert ResultBreadth.top(9).selected(_THREE) == ["r1", "r2", "r3"]


def test_zero_cap_gives_nothing() -> None:
    assert ResultBreadth.top(0).selected(_THREE) == []


def test_negative_cap_gives_nothing_not_a_tail_cut() -> None:
    """음수는 ``[:-1]``이 되면 안 된다 — 0과 같이 *주지 않는다*."""
    assert ResultBreadth.top(-1).selected(_THREE) == []


def test_cap_beats_the_least() -> None:
    """상한은 **안전망**이라 최소보다 세다(넘칠 수 없다)."""
    breadth = ResultBreadth(floor=1.5, least=3, cap=1)
    assert breadth.selected(_THREE) == ["r1"]


# ── 셋이 함께 ──────────────────────────────────────────────────────────────
def test_floor_then_least_then_cap() -> None:
    rows = _rows(0.9, 0.85, 0.4, 0.3, 0.2)
    assert ResultBreadth(floor=0.8, least=4, cap=3).selected(rows) == [
        "r1", "r2", "r3"
    ]


def test_empty_rows_stay_empty_even_with_a_least() -> None:
    """줄이 없으면 최소도 지어내지 않는다(날조 금지)."""
    assert ResultBreadth(floor=0.5, least=5).selected([]) == []
