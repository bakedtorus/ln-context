"""QuotationBudget — 인용이 응답에서 차지할 자리의 예산.

★**문턱이 답의 폭을 정하듯 예산이 인용을 정한다**: 히트 목록의 길이는 문턱이
정하고, 그 목록 중 **어디까지 원문을 싣나**는 여기가 정한다.
둘은 다른 축이라 서로의 값을 빌리지 않는다.

두 상한이 함께 걸린다:

| 상한 | v1 값 | 왜 |
|---|---|---|
| 히트당 | **420자** | 한 자리가 응답을 독식하면 나머지가 라벨로 되돌아간다 |
| 총합 | **2,000자** | 주입 예산 — 인용이 답을 밀어내면 안 된다 |

v1 값은 **관측 대상**이다(실사용 관측으로 정한다). 예산이 다한 뒤의
히트는 사라지지 않고 줄만 남으며, 표면이 *"인용 예산 밖"*이라 말한다 — 조용히
비면 받는 쪽은 *"인용할 것이 없었다"*로 읽는다.

★**두 값의 용도가 다르다**: 위 표의 v1 값은 이 값객체의 **단독
기본값**이다 — 조립을 거치지 않고 값객체를 직접 세우는 자리(값객체 단위 시험·
계승 격리 코드)의 눈금이다. 제품이 실제로 쓰는 유효값은 조립 정책 한 곳
(:class:`~lncontextservice.surface.surface_settings.SurfaceSettings` 의
``QUOTE_PER_HIT_CHARS``·``QUOTE_TOTAL_CHARS``)이 :meth:`~lncontextservice.surface.
surface_settings.SurfaceSettings.budget` 으로 주입하고, 그 값이 도구 설명·기동
진단 로그·시험으로 전달된다. 여기 값을 제품의 예산으로 읽지 않는다.

상태는 private, 개념적 읽기·명령으로만.
"""

from __future__ import annotations

# 계약 v1: 한 자리가 실을 수 있는 최대 · 한 답에 실릴 인용의 총량.
# 값객체의 단독 기본값이다 — 제품 유효값은 SurfaceSettings가 주입한다(모듈 도크).
PER_QUOTE_LIMIT = 420
TOTAL_LIMIT = 2000


class QuotationBudget:
    """순위순으로 인용을 배분하는 잔액 — 히트당 상한 ∧ 총 상한."""

    def __init__(
        self,
        per_quote: int = PER_QUOTE_LIMIT,
        total: int = TOTAL_LIMIT,
    ) -> None:
        self._per_quote = per_quote
        self._left = total

    def allowance(self) -> int:
        """다음 인용이 쓸 수 있는 글자 수(0이면 예산이 다했다)."""
        return max(0, min(self._per_quote, self._left))

    def spend(self, used: int) -> None:
        """*used*자를 썼다 — 잔액을 그만큼 줄인다(음수로 안 내려간다).

        **실제로 인용된 만큼만** 줄인다: 허용치가 아니라 소비량이라, 짧은
        절이 뒤 순위의 몫을 가져가지 않는다.
        """
        self._left = max(0, self._left - max(0, used))
