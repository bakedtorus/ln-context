"""VersionSnapshot — 이력열람 **2단계**의 응답 (2단계).

(번호 + 판 서수) 좌표 하나 → 그때-판의 요지·본문·동사·시각·근거 매듭(**처분
동반**) + «과거 판» 표식 + **현행 좌표**.

★**한 홉 동반이 없다**: 간선에 시제가 없어 그때-판의 관계를 재구성할 수 없다 —
관계는 현행 축의 몫이다. 여기서 부모·인용을 얹으면 «그때 그랬다»가 아니라 «지금
이렇다»를 과거 판에 붙이는 거짓이 된다.

★**근거 매듭은 번호만으로 끝내지 않는다**(probe 03): 처분을 함께 실어야 그
개정이 «완료»의 결론이었는지 «변경»의 결론이었는지가 그 자리에서 읽힌다.

★**층 태그는 판의 칸이 아니다**: 태그는 ``add`` 판에만 실리는 항목 불변
속성이라, 이 응답은 판별로 다른 태그를 말하지 않는다 — 항목의 태그가 필요하면
현행 창구로 간다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple


@dataclass(frozen=True)
class VersionSnapshot:
    """그때-판 하나 — 내용과 좌표, 그리고 «지금은 어디인가»."""

    item_no: int
    ordinal: int
    verb: str
    gist: str
    body: str
    captured_at: float
    knot_ref: Optional[int] = None
    knot_disposition: Optional[str] = None
    actor: Optional[str] = None
    total_versions: int = 1
    # 그 판을 쓴 호출의 호출자 key — ``actor``(자기 신고)와 따로 답한다.
    caller_key: Optional[str] = None

    def is_past(self) -> bool:
        """이 좌표가 과거 판인가 — 마지막 판이 아니면 참."""
        return self.ordinal < self.total_versions

    def current_coordinate(self) -> Tuple[int, int]:
        """현행 좌표 (번호, 마지막 판 서수) — 되돌아갈 자리."""
        return (self.item_no, self.total_versions)
