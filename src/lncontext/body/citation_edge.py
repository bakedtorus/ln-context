"""CitationEdge — 인용 간선 한 줄.

인용은 **눕는 순간에만** 성립하고 사후 변경이 없다 — 그래서 대상의 현행 판 서수를
그 자리에서 스탬프한다(그때-판 고정은 간선의 국소 속성 · 컨셉). 판은 노드가
아니므로 대상이 개정돼도 그래프 위상은 그대로다.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CitationEdge:
    """인용자 → 원인·배경. ``target_ordinal`` 이 그때-판 스탬프다."""

    from_no: int
    to_no: int
    target_ordinal: int
    at: float
