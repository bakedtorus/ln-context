"""wire_time — 표면이 말하는 시각의 **한 자리**.

저장과 본체는 시각을 epoch 초(float)로 쥔다 — 정렬·비교가 거기서 돌아야 하기
때문이다. 표면이 나르는 시각은 그 값이 아니라 **ISO 8601 문자열**이다: 뜻으로
찾는 문이 같은 이름의 인자를 이미 그 꼴로 받으므로(``after_time``·
``before_time``), 같은 이름이 문마다 다른 꼴이면 «이름만 읽고 안다»는 규율이 그
자리에서 깨진다.

★**내는 쪽과 읽는 쪽이 한 자리에서 나온다**: 답이 낸 문자열을 그대로 인자에 다시
넣을 수 있어야 왕복이 성립하는데, 두 꼴이 두 모듈에 적히면 언젠가 한쪽이 낡고 그
낡음은 «되물었더니 그 행이 없다»로만 드러난다. 그래서 :func:`time_text`(내는 쪽)와
:func:`parsed_time`(읽는 쪽)이 이 모듈 한 벌이다.

★**표면의 시각에는 눈금이 있다**(:data:`WIRE_RESOLUTION` — 마이크로초):
``datetime`` 이 마이크로초까지만 쥐므로 문자열은 눈금 위에 눕고, 저장된 float는
눈금 **사이**에 설 수 있다. 그래서 시각 하나는 순간이 아니라 **눈금 칸**을 가리키고,
이 모듈은 그 칸을 세 조각으로 정확히 짚는다:

1. **인쇄는 눈금 아래로 버린다**(:func:`time_text` · 반올림이 아니다). 버림을
   **정수 산술**로 한다(:func:`float.as_integer_ratio` — ``at * 1_000_000`` 은
   곱셈에서 한 번 더 반올림돼 칸을 한 칸 어긋나게 만들 수 있다). 반올림하면 인쇄된
   시각이 원래 값보다 **클 수도** 있어, 그 문자열이 가리키는 칸에 원래 행이 안 든다.
2. **아래 끝은 그 칸의 십진 경계 이상인 가장 작은 저장값**이다
   (:func:`inclusive_start_time`).
3. **위 끝은 다음 눈금의 십진 경계 이상인 가장 작은 저장값**이고 **배타**다
   (:func:`exclusive_end_time`).

★**여유가 필요 없다 — 경계를 정확히 짚기 때문이다**. 십진 눈금
(``T``·``T+1눈금``)은 double로 정확히 서지 않으므로 «가장 가까운 double»을 경계로
쓰면 반올림 방향에 따라 칸 안의 행이 빠지거나(누락) 옆 칸의 앞머리가 들어온다
(침입). 그래서 경계를 **십진과 정확히 비교해**(:class:`~fractions.Fraction` — double은
유리수라 오차 없이 비교된다) 필요한 자리에서만 :func:`math.nextafter` 로 한 칸 올려,
«그 십진 이상인 **가장 작은** double»을 얻는다. 그러면 두 조건이 **동시에** 참이다:

- 저장값 ``x`` 가 ``x >= start`` 면 곧 ``x >= 십진 T`` 다 — ``start`` 아래의 double은
  전부 그 십진보다 작기 때문이다(누락 0).
- ``x < end`` 면 곧 ``x < 십진 T+1눈금`` 이다 — 그 십진 이상인 double 중 가장 작은
  것이 ``end`` 이므로 그 사이에는 double이 없다(침입 0).

여유(ulp 한 칸)를 두던 앞의 꼴은 «누락 0»은 얻었으나 그 여유가 이 epoch에서 눈금의
약 1/4이라 **옆 칸의 앞머리 약 25%**를 함께 들였다(실측 143,217/572,111). 문면이
약속하는 «그다음 칸은 안 들어온다»가 반쪽만 참이던 자리이고, 정확한 경계는 그 둘을
서로 깎지 않고 함께 세운다.

★**비용은 요청당 둘이다**: 유리수 비교는 **경계를 만들 때만** 돈다(한 요청에 두
번). 행마다의 비교는 여전히 저장소의 float 비교라 질의 비용이 안 바뀐다.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from fractions import Fraction
from typing import Optional

# 표면이 말하는 시각의 **눈금** — ``datetime`` 의 해상도(마이크로초)다.
WIRE_RESOLUTION = 1e-6

_MICROSECONDS = 1_000_000
_TICK = timedelta(microseconds=1)
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def time_text(at: float) -> str:
    """epoch 초 → ISO 8601 문자열(UTC) — 눈금 **아래는 버린다**.

    버림인 이유는 모듈 도크의 1항이다: 반올림은 인쇄된 시각을 원래 값보다 크게
    만들 수 있고, 그러면 그 문자열이 가리키는 칸에 원래 행이 안 든다. 버림 자체도
    정수 산술로 해야 정확하다 — ``at * 1_000_000`` 은 곱셈의 반올림 때문에 칸
    경계에서 한 칸 어긋날 수 있다.

    UTC로 내는 이유는 **자족성**이다: 지역 시간대의 naive 문자열은 읽는 쪽의
    시계 설정에 따라 다른 순간이 되는데, 이 값은 저장소를 여는 모든 자리에서
    같은 순간을 가리켜야 한다. 오프셋을 실은 문자열은 :func:`parsed_time` 이
    그대로 되읽는다.
    """
    return (_EPOCH + timedelta(microseconds=_floor_ticks(at))).isoformat()


def parsed_time(value: str) -> Optional[float]:
    """ISO 8601 → epoch. 못 읽으면 ``None`` — **판정은 부르는 자리가** 한다.

    형식층이 이미 거절하므로 지나온 값은 언제나 읽히지만, 그 사실을 두 자리에서
    각자 파싱하면 «형식층이 통과시킨 것»과 «표면이 읽는 것»이 갈릴 수 있다.
    """
    try:
        return datetime.fromisoformat(value).timestamp()
    except ValueError:
        return None


def inclusive_start_time(value: str) -> Optional[float]:
    """구간의 **아래 끝**(포함) — 그 시각이 가리키는 눈금 칸의 시작이다.

    값은 «그 칸의 십진 경계 이상인 가장 작은 저장값»이라, ``x >= start`` 가 곧
    «``x`` 가 그 칸 이후»와 같다(모듈 도크). 못 읽는 값은 ``None`` 이다.
    """
    ticks = _ticks_of(value)
    return None if ticks is None else _smallest_at_or_after(ticks)


def exclusive_end_time(value: str) -> Optional[float]:
    """구간의 **위 끝**(배타) — 그 시각이 가리키는 칸의 **다음** 눈금이다.

    ``T`` 를 주면 ``T`` 칸은 통째로 들어오고 그다음 칸은 안 들어온다: 값이 «다음
    눈금의 십진 경계 이상인 가장 작은 저장값»이라, 그 사이에 설 수 있는 저장값이
    아예 없다.
    """
    ticks = _ticks_of(value)
    return None if ticks is None else _smallest_at_or_after(ticks + 1)


def _floor_ticks(at: float) -> int:
    """*at* 이 선 눈금 칸의 번호 — 정수 산술이라 곱셈의 반올림이 안 낀다.

    :meth:`float.as_integer_ratio` 는 double을 **정확한** 분수로 준다. 파이썬의
    ``//`` 는 아래로 내림이라 1970년 이전(음수 epoch)에서도 «그 값이 선 칸»이
    나온다.
    """
    numerator, denominator = at.as_integer_ratio()
    return (numerator * _MICROSECONDS) // denominator


def _smallest_at_or_after(ticks: int) -> float:
    """그 눈금의 십진 경계 **이상인 가장 작은 저장값**(모듈 도크의 그 항).

    :func:`float` 변환은 «가장 가까운 double»을 주므로 십진보다 **작을 수도**
    있다. 그 한 경우에만 :func:`math.nextafter` 로 한 칸 올린다 — 그러면 십진과
    그 값 사이에 double이 없으므로 경계가 정확해진다.
    """
    exact = Fraction(ticks, _MICROSECONDS)
    at = float(exact)
    if Fraction(at) < exact:
        return math.nextafter(at, math.inf)
    return at


def _ticks_of(value: str) -> Optional[int]:
    """ISO 8601 → 그 시각이 가리키는 눈금 칸의 번호(못 읽으면 ``None``).

    오프셋이 없는 문자열은 :func:`parsed_time` 과 **같은 규칙**으로 읽는다(지역
    시간대) — 두 자리가 다른 순간을 가리키면 왕복이 그 자리에서 깨진다.
    """
    try:
        moment = datetime.fromisoformat(value)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return (moment - _EPOCH) // _TICK
