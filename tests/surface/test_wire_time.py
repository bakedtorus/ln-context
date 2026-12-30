"""표면이 말하는 시각의 눈금 — 버림 인쇄와 정확한 반개구간.

과녁 다섯:

- **인쇄는 눈금 아래로 버린다** — 그것도 정수 산술로 정확히. 반올림하면 인쇄된
  시각이 원래 값보다 커질 수 있고, 그러면 그 문자열이 가리키는 칸에 원래 행이
  안 든다.
- **왕복** — 어떤 시각이든 그 인쇄가 여는 칸에 자기가 든다(누락 0).
- **바로 옆 칸은 안 들어온다** — 눈금 **하나** 떨어진 남의 순간이 그 칸에 서지
  않는다. 여유(ulp 한 칸)를 두던 앞의 꼴이 깨지던 자리가 여기다.
- **경계가 십진 눈금과 정확히 대응한다** — 아래 끝은 «그 십진 이상인 가장 작은
  저장값»이고, 그보다 한 칸 아래의 저장값은 밖이다. 위 끝도 같은 규칙의 다음
  눈금이고 **배타**다.
- **눈금 위에 정확히 선 시각**도 같은 답이다 — 다음 눈금의 값은 그 칸 밖이다.

★**표본을 쓴다**: 이 성질들은 «저장된 값이 눈금 사이에 선다»에서 오는 것이라
한두 값으로는 안 드러난다. 무작위이되 씨앗이 고정이라 실패는 재현된다.
"""

from __future__ import annotations

import math
import random
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from typing import List

from lncontextservice.surface.wire_time import (
    WIRE_RESOLUTION,
    exclusive_end_time,
    inclusive_start_time,
    parsed_time,
    time_text,
)

# 지금 언저리의 epoch에서 1년 창 — double 한 칸이 눈금의 약 1/4인 크기대다.
_BASE = 1_790_000_000.0
_WINDOW = 31_536_000.0
_SAMPLE = 20_000
_TICKS = 1_000_000
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _sampled_times(seed: int = 7, count: int = _SAMPLE) -> List[float]:
    rng = random.Random(seed)
    return [_BASE + rng.random() * _WINDOW for _ in range(count)]


def _inside(moment: str, at: float) -> bool:
    """그 문자열이 여는 칸에 *at* 이 서는가 — 반개구간 판정 그대로."""
    start = inclusive_start_time(moment)
    end = exclusive_end_time(moment)
    assert start is not None and end is not None
    return start <= at < end


def _cell_of(moment: str) -> int:
    """그 문자열이 가리키는 눈금 칸의 번호."""
    return (datetime.fromisoformat(moment) - _EPOCH) // timedelta(
        microseconds=1
    )


def _on_the_tick(ticks: int) -> float:
    """그 눈금의 십진 경계에 **가장 가까운** 저장값 — 눈금 위의 시각."""
    return float(Fraction(ticks, _TICKS))


def test_printing_drops_what_is_below_the_tick() -> None:
    """버림이다 — 인쇄된 칸이 그 값의 **정확한** 내림과 같다(반올림이 아니다)."""
    for at in _sampled_times(count=2_000):
        exact_floor = math.floor(Fraction(at) * _TICKS)

        assert _cell_of(time_text(at)) == exact_floor


def test_a_time_stands_in_the_interval_its_own_printing_opens() -> None:
    """왕복 — 눈금 사이에 선 값도 자기 인쇄가 여는 칸에 든다(누락 0)."""
    missed = [at for at in _sampled_times() if not _inside(time_text(at), at)]

    assert missed == []


def test_the_neighbouring_cells_do_not_come_in() -> None:
    """★**바로 옆 칸**(눈금 하나)의 순간이 그 칸에 안 선다.

    여유를 ulp 한 칸 두던 앞의 꼴은 그 여유가 눈금의 약 1/4이라 옆 칸의 앞머리를
    함께 들였다 — 정확한 경계는 그 자리를 남기지 않는다.
    """
    intruders = [
        (at, step)
        for at in _sampled_times()
        for step in (-2.0, -1.0, 1.0, 2.0)
        # 눈금 하나를 더해도 float 반올림 탓에 같은 칸에 머물 수 있다 — 실제로
        # 칸이 갈린 것만 «남의 행»이다.
        if _cell_of(time_text(at + step * WIRE_RESOLUTION))
        != _cell_of(time_text(at))
        if _inside(time_text(at), at + step * WIRE_RESOLUTION)
    ]

    assert intruders == []


def test_the_tightest_neighbours_do_not_come_in() -> None:
    """★옆 칸의 **가장 가까운** 저장값도 밖이다 — 경계에 여유가 없다.

    앞 칸의 마지막 값과 다음 칸의 첫 값은 이 칸의 경계에 double 한 칸 차이로
    붙어 있다. 여유를 두면 바로 이 둘이 들어온다.
    """
    for at in _sampled_times(count=2_000):
        moment = time_text(at)
        cell = _cell_of(moment)
        start = inclusive_start_time(moment)
        end = exclusive_end_time(moment)
        assert start is not None and end is not None

        last_of_previous = math.nextafter(start, -math.inf)
        first_of_next = end
        # 둘이 정말로 옆 칸의 값이다(정확한 내림으로 확인한다).
        assert math.floor(Fraction(last_of_previous) * _TICKS) == cell - 1
        assert math.floor(Fraction(first_of_next) * _TICKS) == cell + 1

        assert not _inside(moment, last_of_previous)
        assert not _inside(moment, first_of_next)
        # 그리고 그 둘은 **자기 칸**에는 든다(경계가 칸을 안 잃는다).
        assert _inside(time_text(last_of_previous), last_of_previous)
        assert _inside(time_text(first_of_next), first_of_next)


def test_the_ends_correspond_exactly_to_the_decimal_ticks() -> None:
    """경계는 «그 십진 눈금 이상인 **가장 작은** 저장값»이다.

    그 아래 한 칸(:func:`math.nextafter`)은 밖이고, 그 값 자체는 안이다 — 둘
    사이에 저장값이 없다는 것이 «정확한 경계»의 뜻이다.
    """
    for at in _sampled_times(count=2_000):
        moment = time_text(at)
        cell = _cell_of(moment)
        start = inclusive_start_time(moment)
        end = exclusive_end_time(moment)
        assert start is not None and end is not None

        assert Fraction(start) >= Fraction(cell, _TICKS)
        assert Fraction(math.nextafter(start, -math.inf)) < Fraction(
            cell, _TICKS
        )
        assert Fraction(end) >= Fraction(cell + 1, _TICKS)
        assert Fraction(math.nextafter(end, -math.inf)) < Fraction(
            cell + 1, _TICKS
        )
        # 칸의 시작은 안이고 다음 눈금은 밖이다(위 끝이 배타다).
        assert _inside(moment, start)
        assert not _inside(moment, end)


def test_the_cells_partition_the_values_around_a_tick() -> None:
    """★눈금 **언저리**의 값들이 정확히 한 칸씩에만 든다.

    십진 눈금에 가장 가까운 저장값과 그 앞뒤 한 칸씩 — 경계에 여유가 있으면 이
    값들이 두 칸에 겹쳐 든다. 여유를 두던 앞의 꼴이 «다음 칸의 첫 행»을 함께
    들이던 자리가 여기다(그때는 ``4 not in [4, 3]`` 으로 깨졌다).
    """
    for at in _sampled_times(count=1_000):
        ticks = math.floor(Fraction(at) * _TICKS)
        nearest = _on_the_tick(ticks)
        around = [
            math.nextafter(nearest, -math.inf),
            nearest,
            math.nextafter(nearest, math.inf),
            _on_the_tick(ticks + 1),
        ]
        for value in around:
            moment = time_text(value)
            # 자기 칸에는 반드시 들고,
            assert _inside(moment, value), value
            # 남의 칸에는 절대 안 든다.
            for other in around:
                if time_text(other) == moment:
                    continue
                assert not _inside(moment, other), (moment, other)


def test_a_time_that_cannot_be_read_gives_no_bound() -> None:
    """못 읽는 값은 ``None`` — 판정은 부르는 자리(선언)가 이미 졌다."""
    assert parsed_time("어제쯤") is None
    assert inclusive_start_time("어제쯤") is None
    assert exclusive_end_time("어제쯤") is None
