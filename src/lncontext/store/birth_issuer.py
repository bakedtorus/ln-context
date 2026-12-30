"""BirthIssuer — 관측이 태어난 **시각**을 정체성으로 발급한다.

서버 프로세스가 소유하는 발급기. 두 코어(compress ⊥ recall)가 한 프로세스라
이 발급기 *하나*를 공유해 두 birth 시계 문제가 소멸한다.

★**발급값 = 나노초 시각**(사용자 원안·2026-07-28 복원): *"시작 시 **고정 시간점**
+ 시스템 **monotonic 카운터**에 의한 나노초 단위 카운터 시간으로 birth 하고,
**겹치면 +1**"*. 옛 구현은 그것을 *"시작만 now **초**로 하고 그냥 +1"*로 축소해
놓았고, 그 축소가 유일한 취약점을 만들었다 — **초 해상도**에선 초당 한 건을
넘기면 카운터가 시각을 앞질러 재시작 바닥(now)이 무의미해진다. 나노초면 그
조건이 사실상 성립하지 않는다.

- **고정 시간점 ⊕ monotonic**: 절대 시각은 시작 때 한 번만 읽고, 이후 경과는
  monotonic으로 더한다 → 프로세스가 도는 동안 **NTP 되감김과 무관**하게 단조.
  재시작 때 다시 wall clock을 읽으므로 되감김은 그때 바닥(아래)이 막는다.
- ★**하한이 둘이다**(2026-08-04 · 설계): 위 투영만으로는
  **monotonic이 멈추는** 병을 못 막는다 — 기계 **절전** 중 macOS
  ``mach_absolute_time``은 안 흐르므로, 오래 사는 프로세스(MCP 서버)의 발급값이
  벽시계보다 뒤처진다(실측 최대 **12.7시간**). 그래서 발급은 매번
  **벽시계 지금**도 하한으로 본다: ``max(고정점+monotonic 경과, 벽시계 지금,
  직전+1)``. 벽시계가 앞서면(절전 후) 재정박하고, 벽시계가 뒤지면(되감김)
  monotonic 투영이 이겨 **무시된다** ⇒ 되감김의 방패(monotonic)와 정지의
  방패(벽시계)가 서로를 보완한다. 원안의 목적 셋(생존 중 단조·되감김 무관·
  동률 전순서)은 **불변**이다.
- **겹치면 +1**: 같은 나노초에 둘 이상이면 뒤엣것이 앞엣것보다 1 크다. 시각이
  곧 순서이되, 동률에서도 전순서가 깨지지 않는다.
- **바닥(재시작 안전망)** = ``store_floor`` = **이미 눕은 최대 birth**. 정상
  경로에선 시각이 이미 크므로 잉여지만, 시계 되감김 때 **눕은 birth를 재사용해
  데이터를 덮는 것**을 막는 근거다. 조립이 durable 스토어들의 최대
  birth로 넘겨준다.
- ★**바닥의 진실은 열 하나**(2026-07-28): 옛 구현은 `meta` 행에 *마지막 발급
  서수*를 따로 영속해 바닥을 `max(persisted, store_floor)`로 잡았는데, 그 정수는
  **`store_floor`의 덜 정확한 사본**이었다 — 둘의 차이는 *"발급했지만 안 누운
  번호"*뿐이고, 그건 그 번호를 쓴 레코드도 함께 유실됐다는 뜻이라 재사용돼도
  가리킬 대상이 없다(무해·사용자). 사본을 지우니 같은 사실이 두 곳에 살던 것이
  닫히고, 발급기가 **write 커넥션 의존에서 풀려** 관측 시점으로 나올 수 있다.
- 시각·monotonic은 **주입**받는다(clock 의존 없음·결정적 시험·계승의 관례).
  벽시계는 *값 하나*가 아니라 **함수**로 받는다 — 매 발급이 다시 읽어야
  둘째 하한이 서고, 절전(monotonic 정지 ⊕ 벽시계 진행)을 주입으로 재현한다.

★birth 값은 나노초라 **간격이 시각의 것**이지 "몇 번째"가 아니다 — 거리·지평은
값의 차이가 아니라 **열 순회로 센다**.
"""

from __future__ import annotations

import threading
from typing import Callable, Optional

from lncontext.store.birth import Birth


class BirthIssuer:
    """관측 시각(ns)을 정체성으로 발급 — 단조·동률 해소·재시작 안전."""

    def __init__(
        self,
        wall_ns: Callable[[], int],
        monotonic_ns: Callable[[], int],
        store_floor: Optional[int] = None,
    ) -> None:
        self._lock = threading.Lock()
        self._wall = wall_ns
        self._monotonic = monotonic_ns
        self._started_at = monotonic_ns()
        self._epoch_ns = wall_ns()
        self._last = store_floor or 0

    def issue(self) -> Birth:
        """지금 이 관측의 출생 — 두 시계의 늦은 쪽, 동률이면 직전보다 1 크게."""
        with self._lock:
            self._last = max(
                self._elapsed_now(), self._wall(), self._last + 1
            )
            return Birth(self._last)

    def _elapsed_now(self) -> int:
        """고정 시간점 + monotonic 경과 = 되감김 무관 현재 나노초."""
        return self._epoch_ns + (self._monotonic() - self._started_at)
