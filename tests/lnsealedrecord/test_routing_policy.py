"""라우팅 정책 값 객체 — 일곱 수가 함께 색인의 모양을 정한다.

과녁 넷:

- **기본값이 없다** — 값의 SSOT는 표면 설정이고, 여기 기본을 두면 그 기본이 근거
  없이 정본의 자리를 차지한다(잔여 자리표 규율과 같은 결).
- **중심 수는 두 규칙 중 큰 쪽이다** — 문턱 근처에서는 제곱근이 이겨 잘게 나누고,
  아주 큰 저장소에서는 버킷 목표가 이긴다.
- **후보 예산은 상한이 아니라 목표다** — 비율에 하한·상한을 씌운 수이고, 여는
  버킷은 그 수가 찰 때까지다(고정된 P가 없다).
- **학습·재구축 조건**은 그대로다 — 판이 없는데 문턱을 넘었거나 늘어난 행이
  비율을 넘었거나, 죽은 행과 고아의 합이 저울을 넘었거나.
"""

from __future__ import annotations

import math

import pytest

from lnsealedrecord.routing_policy import RoutingPolicy


def _policy(**changed: float) -> RoutingPolicy:
    values = dict(
        bucket_target=720,
        routing_threshold=20_000,
        retrain_ratio=0.3,
        rebuild_ratio=0.3,
        budget_share=0.2,
        budget_floor=4_000,
        budget_ceiling=20_000,
    )
    values.update(changed)
    return RoutingPolicy(**values)  # type: ignore[arg-type]


def test_every_number_is_required() -> None:
    """안 주면 **생성이 실패**한다 — 조용한 기본값이 없다."""
    with pytest.raises(TypeError):
        RoutingPolicy(bucket_target=720)  # type: ignore[call-arg]


def test_a_non_positive_number_is_refused() -> None:
    for name in (
        "bucket_target",
        "routing_threshold",
        "budget_floor",
        "budget_ceiling",
    ):
        with pytest.raises(ValueError) as raised:
            _policy(**{name: 0})
        assert name in str(raised.value)


def test_a_ratio_outside_the_unit_interval_is_refused() -> None:
    for name in ("retrain_ratio", "rebuild_ratio", "budget_share"):
        for value in (0.0, -0.1, 1.5):
            with pytest.raises(ValueError):
                _policy(**{name: value})


def test_a_floor_above_the_ceiling_is_refused() -> None:
    """하한이 상한을 넘으면 «예산이 얼마인가»에 답이 둘이다 — 거절한다."""
    with pytest.raises(ValueError) as raised:
        _policy(budget_floor=20_001, budget_ceiling=20_000)

    assert "budget floor" in str(raised.value)


def test_the_centroid_count_takes_the_larger_of_the_two_rules() -> None:
    """중심 수 = max(행 수 ÷ 버킷 목표, √행 수) — 올림·최소 1."""
    policy = _policy(bucket_target=720)

    assert policy.centroid_count(0) == 1
    # 문턱 근처: 제곱근이 이겨 **잘게** 나눈다(버킷 목표만 쓰면 스물여덟이다).
    assert policy.centroid_count(20_000) == math.ceil(math.sqrt(20_000))
    assert policy.centroid_count(20_000) > math.ceil(20_000 / 720)
    # 아주 큰 저장소: 버킷 목표가 이긴다(갈림은 버킷 목표의 제곱 근처).
    assert policy.centroid_count(1_000_000) == 1_389
    assert policy.centroid_count(720 * 720) == 720


def test_the_candidate_budget_is_the_share_between_the_floor_and_the_ceiling(
) -> None:
    """예산 = 비율 × 살아 있는 행 수, 하한과 상한 사이로 접힌다."""
    policy = _policy(
        budget_share=0.2, budget_floor=4_000, budget_ceiling=20_000
    )

    assert policy.candidate_budget(0) == 4_000          # 하한이 이긴다
    assert policy.candidate_budget(20_000) == 4_000     # 딱 하한
    assert policy.candidate_budget(50_000) == 10_000    # 비율이 이긴다
    assert policy.candidate_budget(500_000) == 20_000   # 상한이 이긴다


def test_the_budget_covers_a_small_store_whole() -> None:
    """작은 저장소에서는 예산이 살아 있는 행을 덮는다 — 라우팅 = 전수.

    하한이 그 자리를 만든다: 그만한 저장소는 전수로 재도 값싸고, 후보가 top-k에
    견줘 얇아지면 회수율이 먼저 무너진다.
    """
    policy = _policy(budget_floor=4_000)

    assert policy.candidate_budget(3_000) > 3_000


def test_no_plate_stands_below_the_threshold() -> None:
    """문턱 아래에서는 전수가 정확하고 빠르다 — 라우팅은 규모가 부를 때만."""
    policy = _policy(routing_threshold=20_000)

    assert policy.wants_training(0, 0, 19_999) is False
    assert policy.wants_training(0, 0, 20_000) is True


def test_a_standing_plate_is_rebuilt_only_past_the_growth_ratio() -> None:
    policy = _policy(routing_threshold=1_000, retrain_ratio=0.3)

    assert policy.wants_training(1, 1_000, 1_300) is False   # 딱 30%
    assert policy.wants_training(1, 1_000, 1_301) is True
    # 판 행 수를 모르는 상태(옛 파일)는 다시 세우는 쪽으로 답한다 — 경계는
    # 넘치는 쪽에서만 신뢰된다.
    assert policy.wants_training(1, 0, 1_000) is True


def test_the_rebuild_scale_weighs_the_dead_and_the_orphans_together() -> None:
    policy = _policy(rebuild_ratio=0.3)

    assert policy.wants_rebuild(0, 0, 0) is False        # 아무것도 없다
    assert policy.wants_rebuild(30, 0, 100) is False     # 딱 30%
    assert policy.wants_rebuild(31, 0, 100) is True
    assert policy.wants_rebuild(20, 11, 100) is True     # 둘이 한 저울에
