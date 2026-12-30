"""TimeRange 공개 계약 — contains(포착시점 창 판정).

값객체의 유일 공개 행동 contains만으로 시험(내부 경계 필드 미접촉).
"""

from lncontext.search.time_range import TimeRange


def test_unbounded_contains_everything() -> None:
    # 무한 창(기본) = 필터 없음(기존 소환 동작 불변).
    rng = TimeRange()
    assert rng.contains(0.0) is True
    assert rng.contains(1e12) is True


def test_lower_bound_only() -> None:
    # start만 = 그 이후 전부.
    rng = TimeRange(start=100.0)
    assert rng.contains(50.0) is False
    assert rng.contains(150.0) is True


def test_upper_bound_only() -> None:
    # end만 = 그 이전 전부.
    rng = TimeRange(end=100.0)
    assert rng.contains(50.0) is True
    assert rng.contains(150.0) is False


def test_both_bounds() -> None:
    rng = TimeRange(start=100.0, end=200.0)
    assert rng.contains(50.0) is False
    assert rng.contains(150.0) is True
    assert rng.contains(250.0) is False


def test_boundaries_are_inclusive() -> None:
    # 양끝 포함(닫힌 구간) — 경계 op을 자르지 않는다.
    rng = TimeRange(start=100.0, end=200.0)
    assert rng.contains(100.0) is True
    assert rng.contains(200.0) is True
