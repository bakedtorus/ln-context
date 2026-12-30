"""EarnedBudget — 「아직 더 벌어야 하나」를 답하는 하나의 계수기.

압축은 토큰을 **번다**(earn): 무언가를 접을 때마다 그만큼이 목표에서 깎인다.
이 객체는 남은 목표만 쥔다.

★**지갑이 아니다.** 「쓸 수 있는 한도」로 읽으면 «다음 것이 들어가나»를 미리
재려 하게 되는데, 그 예약(reserve) 의미는 여기 없다. 묻는 것은 하나뿐이다 —
**목표가 아직 안 찼는가**. 한 그룹을 더 접어 목표를 넘겨도 괜찮다(초과 한 번은
허용): 그룹은 원자라 반쪽을 남길 수 없기 때문이고, 조금 더 접힌 창이 반쪽짜리
툴콜이 남은 창보다 언제나 낫다.

★**닫히면 멈춘다**: 목표를 넘긴 순간 남은 값을 음수 표식으로 고정해, 다음
:meth:`needs_more` 가 반드시 «아니오»를 낸다.
"""

from __future__ import annotations

# 목표를 넘겼음을 고정하는 표식. 실제 초과분을 그대로 두면 여러 번 초과할수록
# 값이 커지는데, 그 크기는 아무 뜻이 없고 「닫혔다」만이 뜻이다.
CLOSED = -1


class EarnedBudget:
    """벌어야 할 토큰 목표 — 0까지 벌면 닫힌다(초과 한 번 허용)."""

    def __init__(self, budget: int) -> None:
        self._budget = max(0, budget)
        self._remaining = self._budget

    def target(self) -> int:
        """처음 세운 목표."""
        return self._budget

    def needs_more(self) -> bool:
        """목표가 아직 안 찼는가. **다음 것이 들어가는지는 안 묻는다.**"""
        return self._remaining > 0

    def earn(self, tokens: int) -> bool:
        """*tokens* 만큼 벌었다고 적는다 — 이미 닫혔거나 음수면 거절.

        음수를 거절하는 이유: 잘못 부른 쪽이 목표를 되레 부풀릴 수 있고, 그러면
        압축이 영영 안 끝난다.
        """
        if tokens < 0 or self._remaining <= 0:
            return False
        self._remaining -= tokens
        if self._remaining < 0:
            self._remaining = CLOSED
        return True

    def earned(self) -> int:
        """지금까지 번 토큰 — 닫혔으면 목표만큼 벌었다고 본다."""
        if self._remaining <= 0:
            return self._budget
        return self._budget - self._remaining
