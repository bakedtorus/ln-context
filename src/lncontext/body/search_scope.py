"""Scope — 검색이 좁힌 **축들의 값**.

옛 응답은 스코프를 문장으로 실었다 — 「층 idea·concept 안에서 · 설계 아래에서
· 2026-01-01 이후」. 그 문장은 축 이름과 구분자를 매번 다시 적은 것이고, 받는 쪽이
«어느 층으로 좁혔나»를 되읽으려면 그 문면을 파싱해야 했다. 여기 사는 것은 그
문장의 **재료**뿐이다: 걸린 축과 그 값.

★**안 걸린 축은 키도 없다**: «층 한정 없음»은 정보 0인 자리라 «없음»이라고 적을
이유가 없다 — 축이 하나도 안 걸리면 :meth:`is_open` 이 참이고, 그때는 응답에서
스코프 칸 자체가 빠진다(부르는 쪽이 안 준 것을 되돌리는 반향이 아니다).

★**기간은 받은 문자열 그대로다**: 파싱된 시각(:class:`~lncontext.search.
time_range.TimeRange`)은 판정이 쓰는 값이고, 여기 서는 것은 부르는 쪽이 보낸 ISO
8601 두 끝이다 — 둘을 한 칸에 뭉치면 «내가 무엇을 보냈나»와 «서버가 무엇으로
읽었나»가 구별되지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple


@dataclass(frozen=True)
class Scope:
    """층 태그 ∧ 사슬 기점 ∧ 기간 — 걸린 축만 값으로 선다."""

    stage_tags: Optional[Tuple[str, ...]] = None
    under_no: Optional[int] = None
    after_time: Optional[str] = None
    before_time: Optional[str] = None
    # 범위를 정한 역할 — 부른 쪽이 stage 를 직접 지정한 검색에는 없다.
    role_ids: Tuple[str, ...] = ()

    def is_open(self) -> bool:
        """아무 축도 안 걸렸나(= 모집단 전량)."""
        return (
            self.stage_tags is None
            and self.under_no is None
            and self.after_time is None
            and self.before_time is None
        )

    def has_period(self) -> bool:
        """기간 축이 걸렸나 — 한쪽 끝만 있어도 참이다."""
        return self.after_time is not None or self.before_time is not None

    def as_dict(self) -> Dict[str, Any]:
        """응답에 실리는 꼴 — **걸린 축만** 든다(열린 스코프면 빈 사전)."""
        payload: Dict[str, Any] = {}
        if self.stage_tags is not None:
            payload["stage_names"] = list(self.stage_tags)
        if self.role_ids:
            payload["role_names"] = list(self.role_ids)
        if self.under_no is not None:
            payload["under_no"] = self.under_no
        if self.has_period():
            period: Dict[str, Any] = {}
            if self.after_time is not None:
                period["after_time"] = self.after_time
            if self.before_time is not None:
                period["before_time"] = self.before_time
            payload["period"] = period
        return payload
