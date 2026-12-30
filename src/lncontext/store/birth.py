"""Birth — 불투명 comparable 출생 서수.

서버가 발급하는 프로세스-유일 monotonic 출생 순번의 값 표현.
내부 서수(정수)는 은닉하고 *비교·해시*만 노출한다 —
소비자는 "무엇이 먼저 태어났나" 개념으로만 말하고 원시 정수를 만지지
않는다. 발급은 :class:`BirthIssuer`가 소유하고, 영속·직렬화가 필요한
정수는 발급기가 port로 다룬다(원시값을 이 객체가 새지 않게).

두 birth 시계 문제는 한 프로세스·한 발급기로 소멸 —
모든 Birth는 같은 발급기에서 나와 전순서가 well-defined하다. 순서·동등·
해시면 정렬(front-truncation)·dedup 소비가 충족돼, 나머지 비교(>=,<=)는
YAGNI로 뺀다(파이썬 반사 비교가 ``>``를 __lt__로 커버).
"""

from __future__ import annotations


class Birth:
    """한 발급 순번. 순서 비교·동등·해시만 노출, 서수 값은 은닉."""

    def __init__(self, ordinal: int) -> None:
        self._ordinal = ordinal

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Birth):
            return NotImplemented
        return self._ordinal == other._ordinal

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Birth):
            return NotImplemented
        return self._ordinal < other._ordinal

    def __hash__(self) -> int:
        return hash(self._ordinal)

    def ordinal_for_storage(self) -> int:
        """durable/wire 영속 seam 전용 서수 평탄화(예외 = 명시적
        serialize 경계). *일반 getter 아님* — 비교·정체성은 여전히 은닉
        (`__eq__`/`__lt__`/`__hash__`가 유일 소비), 이 정수는 오직 영속
        저장·복원 경계에서만 쓴다("영속 정수는 port로 다룬다"·
        IngestOutcome 도크 "observation 평탄화는 serialize seam"). durable
        birth 컬럼(정체성 primary)이 이 값을 저장한다."""
        return self._ordinal

    def __repr__(self) -> str:
        return f"Birth(#{self._ordinal})"
