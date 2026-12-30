"""ResultBreadth — 답의 **폭**: 문턱(무엇이 들어오나) ⊥ 상한(몇 개까지).

★**개수를 정하는 것은 top-*k*가 아니라 문턱이다**: *"Top-K 자체보다는 조금 다른 접근이 필요할 수도 있습니다. **파일당
Top-K 1개** 정도 제약이라던가. 어차피 파일은 보러 가서 관심 있으면 더 보게 될
거니까요?"* → *"**파일 수는 무제약**으로 라던가."*

두 절반 중 **파일당 1개**는 이미 섰다(파일 단위 접기). 남은
절반이 여기다 — 상한을 **선택**으로 내리고 문턱을 들인다.

**왜 값 객체인가**: 둘은 *함께* 답의 폭을 정하고 스토어→색인→스코프→어셈블리
네 층을 **같이** 흐른다. 나란한 두 인자로 흘리면 층마다 짝을 다시 맞춰야 하고
, 무엇보다 ``top_k``가 계속 주인공으로 남는다 — 사용자 논지는 그
주인공이 바뀐다는 것이다. 같은 이유로 시간창이 :class:`TimeRange`가 됐다.

★**왜 최소가 함께 가나**: 문턱 단독은 *질의 전체의 점수가
낮을 때* **0개**를 준다 — 정답이 5위에 있어도. 점수는 질의마다 스케일이 달라서
(실측 최고 0.6961~0.8379), *"관련 있나"*를 절대값 하나로는 못 가른다.
문턱은 **넘치는 쪽**에서만 믿을 수 있고, 모자란 쪽은 최소가 받는다.

**왜 상한이 남는가**: 실측 최악이 38이라 안전망이 필요한 근거는 아직 없다
(사용자 *"파일 수는 무제약으로"*). 상한은 정책이 아니라 **안전망**이라 기본이
무제한이고, 필요해지면 그때 씌운다.

```
고른 수 = min( max( 문턱 넘은 수, 최소 ), 상한 )
```

★**한 연산이므로 경로도 하나다**: 문턱·최소·상한을 따로
물어보게 하면 호출자가 셋을 조립하게 되고, 그 조립이 자리마다 갈린다.
:meth:`selected`가 유일한 경로다.

★**은퇴한 것을 누르지 않는다**: 문턱은 *관련도*만 본다. 오래됐다·
끝났다로 점수를 깎는 자리가 아니다 — 그 판단은 **읽는 쪽**이 한다.
"""

from __future__ import annotations

from typing import List, Optional, Sequence, Tuple, TypeVar

_Row = TypeVar("_Row")

# ★문턱 없음 = 0.0이 **아니다**: 코사인은 음수가 될 수 있어(반대 방향) 0으로
# 두면 옛 top-*k*가 조용히 좁아진다. "안 거른다"는 −∞로만 정직하다.
_NO_FLOOR = float("-inf")


class ResultBreadth:
    """소환 한 번이 얼마나 넓게 답하나 — 문턱 ∧ 최소 ∧ (선택) 상한."""

    def __init__(
        self,
        floor: float = _NO_FLOOR,
        least: int = 0,
        cap: Optional[int] = None,
    ) -> None:
        self._floor = floor
        self._least = least
        self._cap = cap

    @classmethod
    def top(cls, cap: int) -> "ResultBreadth":
        """옛 top-*k* 그대로 — 문턱 없이 상한만(기존 호출자의 어휘)."""
        return cls(cap=cap)

    @classmethod
    def above(cls, floor: float) -> "ResultBreadth":
        """★문턱만 — 개수는 질의가 정한다(최소·상한 없음)."""
        return cls(floor=floor)

    def cap_count(self) -> Optional[int]:
        """상한 — 없으면 None(개수는 문턱과 최소가 정한다)."""
        return self._cap

    def clears(self, score: float) -> bool:
        """이 점수가 **문턱을 넘었나**.

        고르는 것(:meth:`selected`)과 다른 물음이다: 최소 보장으로 실린 줄은
        *답에는 있으나 문턱은 못 넘었다*. 표면이 그것을 말해야 조용한 폴백이
        되지 않는다.
        """
        return score >= self._floor

    def selected(self, scored: Sequence[Tuple[_Row, float]]) -> List[_Row]:
        """점수 **내림차순**으로 정렬된 줄에서 고른 만큼 돌려준다.

        정렬을 여기서 하지 않는 것은 무엇으로 정렬할지가 호출자의 앎이기
        때문이다(파일 접기는 *이긴 조각*의 점수로 줄을 세운다). 이미 정렬돼
        있으므로 *문턱 넘은 수* = 앞에서부터 세면 나온다.

        음수 상한은 0과 같이 *"주지 않는다"*로 다룬다 — 슬라이스 뒤끝
        잘림(``[:-1]``)을 막기 위함이다.
        """
        passing = sum(1 for _, score in scored if self.clears(score))
        taken = max(passing, self._least)
        if self._cap is not None:
            taken = min(taken, max(0, self._cap))
        return [row for row, _ in scored[:taken]]
