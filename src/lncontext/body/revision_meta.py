"""RevisionMeta — 한 항목의 «수정 이력» 요약 (핀포인트 현행).

핀포인트가 상태로 싣는 것은 {판 수·최종 개정 시각·최종 근거 매듭}이다 — 본문은
안 싣는다(그건 이력열람 2단계의 몫). 전부 저장 사실이라 검색 비용 0·결정론이
유지된다(문단).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class RevisionMeta:
    """판 수와 마지막 판의 좌표. «수정됨»은 표식이 아니라 이 사실들이다."""

    item_no: int
    revision_count: int
    latest_captured_at: float
    latest_knot_ref: Optional[int]
