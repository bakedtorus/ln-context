"""VerbatimQuery — 질의의 **축어 몫** (열이 답하는 창구가 공유하는 규칙).

★**두 축이 같은 규칙을 쓴다**: 진술 축은 *진술 텍스트*에,
파일 축은 *경로*에 질의의 말이 들었는지를 묻는다. 규칙(무엇이 말인가 · 얼마나
겹쳐야 축어인가 · 어떤 순서인가)이 **한 벌**이어야 한다 — 두 벌이면 한쪽만
고쳐지고 그 어긋남은 조용하다.

**왜 이 창구가 필요한가**: 벡터 색인은 프로세스마다 비고 재임베드에
**86초**가 걸린다. 그 사이 durable은 **이미 전량을 갖고
있다** — 그래서 축어 일치를 *색인 밖에서* 읽는 것이 콜드 창을 메운다. 진술
축은 그것을 이미 갖고 있고(실측: 정답 90초·2위 → 콜드 0초·**1위**), 파일 축은
안 갖고 있어 실 호출의 **43%가 `unindexed`로 졌다**.

★**충분히 겹친 것만 준다**(실측): 낱말 하나로 걸린 후보를 실으면
*자리를 잡음으로 채운다*. 문턱이 있어야 **헛친 질의에서 이 창구가 통째로
물러나고** 벡터가 받는다.
"""

from __future__ import annotations

import math
import re
from typing import Callable, List, Optional, Sequence, Tuple, TypeVar

_WORD = re.compile(r"[0-9A-Za-z_]+|[가-힣]+")
# 한 글자 토큰은 어디에나 걸려 잡음이므로 뺀다.
_SHORTEST = 2

_Row = TypeVar("_Row")


class VerbatimQuery:
    """질의를 **축어 조건**으로 옮기는 값 객체 — 말·문턱·순서를 한 자리에."""

    def __init__(self, query: str) -> None:
        self._words = [
            word for word in _WORD.findall(query) if len(word) >= _SHORTEST
        ]

    def is_empty(self) -> bool:
        """쓸 말이 없나 — 그러면 **빈손**이 답이다(조용한 오답보다 낫다)."""
        return not self._words

    def condition(self, column: str) -> str:
        """*column*에 대한 SQL 조건 — 겹침 수가 문턱 이상.

        SQL 조각을 내는 것은 이 객체가 **저장소의 seam**이기 때문이다(호스트
        dict 경계와 같은 결·코딩표준 예외). 조건과 인자가 **짝**이라 둘을
        따로 만들면 어긋나므로 :meth:`parameters`와 함께 쓴다.
        """
        matched = " + ".join(f"({column} LIKE ?)" for _ in self._words)
        return f"({matched}) >= ?"

    def parameters(self) -> Tuple[object, ...]:
        """:meth:`condition`의 인자 — LIKE 패턴들 + 문턱."""
        return (*(f"%{word}%" for word in self._words), self._enough())

    def by_overlap(
        self, rows: Sequence[_Row], text_of: Callable[[_Row], str]
    ) -> List[_Row]:
        """겹친 말이 많은 순 — 같으면 원래 순서(안정 정렬)."""
        return sorted(
            rows, key=lambda row: self._overlap(text_of(row)), reverse=True
        )

    def strongest(
        self, rows: Sequence[_Row], text_of: Callable[[_Row], str]
    ) -> Optional[_Row]:
        """겹친 말이 **가장 많은 하나** — 하나도 안 겹치면 **없다**.

        :meth:`by_overlap`의 짝이다(순서가 아니라 *하나*를 고른다). 0 겹침을
        빈손으로 만드는 것이 이 창구의 정직 — 아무 말도 안 겹친 후보를 고르면
        그건 «가장 가까운 것»이 아니라 «아무거나»다(기계 폴백이
        재서술을 발췌로 위장하지 않게 하는 자리).

        같은 겹침이면 **먼저 온 것**을 지킨다(안정).
        """
        best: Optional[_Row] = None
        highest = 0
        for row in rows:
            overlap = self._overlap(text_of(row))
            if overlap > highest:
                best, highest = row, overlap
        return best

    def _overlap(self, text: str) -> int:
        """*text*에 든 질의 말의 수 — 순서·하나 고르기가 공유하는 자."""
        return sum(1 for word in self._words if word in text)

    def _enough(self) -> int:
        """축어로 칠 **최소 겹침** — 질의 말의 절반(최소 둘)은 들어야 한다.

        낱말 하나로 걸리는 것은 축어 일치가 아니라 우연이다. 질의가 한
        낱말뿐이면 그 하나가 곧 전부라 문턱도 하나다 — 상한을 말의 수로 씌워
        *만족 불가능한 문턱*(빈손이 규칙이 되는 상태)을 만들지 않는다.
        """
        count = len(self._words)
        return min(count, max(2, math.ceil(count / 2)))
