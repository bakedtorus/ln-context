"""BoundedLines — 예산 안에 앞에서부터 담긴 줄들.

★**이 객체가 왜 생겼나**: 《앞에서부터 담다가 예산을 넘으면 멈춘다》는 누적
규칙이 뼈대 렌더 **둘**에 똑같이 필요해졌다 — 평탄 `■ WBS`(캐시 없을 때) ⊥
두 절 줄기 지도(캐시 있을 때). 같은 셈이 두 벌이면 한쪽만 고쳐지는 날 두
무대의 주입이 조용히 갈린다.

★**셈의 규약은 옛 `_bounded` 그대로**다 — 바꾸면 현행 렌더가 한 줄씩
달라진다: 선두 줄은 *길이만* · 뒤따르는 줄마다 《길이+1》(개행).

★**《보장 줄》이 두 문을 가른다**(문마다 다른 정직이 있다):

- :meth:`headed` — 선두 + **첫 줄은 예산을 넘겨도 싣는다**. 항목이 하나뿐인
  좁은 예산에서 블록이 통째로 비면 *열린 일이 없다*는 거짓말이 된다.
- :meth:`fitting` — **들어가는 줄만** 싣는다. 몫을 나눠 쓰는 절(줄기)에서
  넘겨 싣으면 옆 절의 몫을 말없이 먹는다 — 그 절은 못 실을 바에 비는 편이
  정직하고([설계] 《걸음 못 실은 줄기는 줄기 줄도 안 싣는다》와 같은
  결), 그래야 《두 몫의 합 ≤ 예산》이 계산이 아니라 **구조**로 참이 된다.

★**남은 몫을 스스로 말한다**: 두 절이 한 예산을 나눌 때 한 절이 안 쓴 몫은
다른 절이 쓴다. 그 《얼마나 남았나》는 담긴 결과가 알고 있어야
호출자가 같은 셈을 다시 하지 않는다(Tell-Don't-Ask).

상태는 private, 개념적 읽기로만.
"""

from __future__ import annotations

from typing import List, Sequence, Tuple


class BoundedLines:
    """한 예산 안에 담긴 줄들 — 담긴 것·잘렸나·남은 몫."""

    def __init__(
        self,
        lead: str,
        lines: Sequence[str],
        max_chars: int,
        guaranteed: int,
    ) -> None:
        """*lead* 아래로 *lines*를 담는다 — 앞의 *guaranteed* 줄은 무조건.

        직접 부르기보다 :meth:`headed`·:meth:`fitting`이 문이다(그 이름이
        《어떤 정직을 고르는가》를 말한다).
        """
        kept, used, truncated = self._filled(
            lead, tuple(lines), max_chars, guaranteed
        )
        self._lines = kept
        self._truncated = truncated
        self._spare = 0 if truncated else max(0, max_chars - used)
        self._floor = (1 if lead else 0) + guaranteed

    @classmethod
    def headed(
        cls, lead: str, lines: Sequence[str], max_chars: int
    ) -> "BoundedLines":
        """선두 줄을 이고 담는다 — 선두와 **첫 줄은 예산을 넘겨도 산다**."""
        return cls(lead, lines, max_chars, 1)

    @classmethod
    def fitting(
        cls, lines: Sequence[str], max_chars: int
    ) -> "BoundedLines":
        """예산에 **들어가는 줄만** 담는다 — 안 들어가면 아무것도 안 담는다."""
        return cls("", lines, max_chars, 0)

    def each(self) -> Tuple[str, ...]:
        """담긴 줄들(선두 포함) — 절을 잇는 쪽이 읽는다."""
        return self._lines

    def text(self) -> str:
        """담긴 줄들을 한 블록으로."""
        return "\n".join(self._lines)

    def is_empty(self) -> bool:
        """한 줄도 못 담았나."""
        return not self._lines

    def was_truncated(self) -> bool:
        """예산 때문에 뒤를 버렸나 — 잘렸다는 사실은 숨기지 않는다."""
        return self._truncated

    def spare(self) -> int:
        """안 쓰고 남은 몫(잘렸으면 0) — 옆 절이 이월받을 수 있는 크기."""
        return self._spare

    def is_at_floor(self) -> bool:
        """담긴 것이 **보장 줄뿐**인가 — 예산이 아니라 보장이 세운 상태.

        이 상태에서는 블록이 예산을 넘을 수 있다(보장 줄이 그 자체로 몫보다
        길면). 그건 몫 분할이 깨진 게 아니라 *한 줄이 긴 것*이고, 평탄 렌더도
        똑같이 그 줄을 싣는다 — 예산 검증이 이 둘을 구분해야 진짜 버그만
        잡는다.
        """
        return len(self._lines) <= self._floor

    @staticmethod
    def _filled(
        lead: str,
        lines: Tuple[str, ...],
        max_chars: int,
        guaranteed: int,
    ) -> Tuple[Tuple[str, ...], int, bool]:
        """옛 `_bounded`와 **같은 셈**(선두는 길이만·뒤는 길이+1)."""
        kept: List[str] = [lead] if lead else []
        floor = len(kept) + guaranteed
        used = len(lead)
        for line in lines:
            if used + len(line) + 1 > max_chars and len(kept) >= floor:
                return tuple(kept), used, True
            used += len(line) + 1
            kept.append(line)
        return tuple(kept), used, False
