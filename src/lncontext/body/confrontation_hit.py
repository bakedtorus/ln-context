"""ConfrontationHit — 대면이 돌려준 항목 한 줄 (계약).

계약이 정한 꼴 = {번호 · 요지 · 본문 발췌 · 사슬 위치(층 태그·부모) · **유사
근거**}. 근거 어휘는 «유사»뿐이다 — 2026-08-11에 «충돌»이 삭제됐다(모순 판정은
시스템의 일이 아니다·기계 판정은 SMT급 별도 안건).

★**«형제라서 왔다»는 근거는 없다**: 실리는 것은 전부 검색 한
벌이 같은 눈금으로 고른 것이라, 근거 어휘는 그 창구(벡터·벡터↓·축어)만 말한다.
유사도에 안 걸린 형제는 히트가 아니라 **경계의 진술의 계수**로 알려진다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ConfrontationHit:
    """대면 결과 한 줄 — 제시 집합에 들어가는 번호의 몸."""

    item_no: int
    gist: str
    excerpt: str
    stage_tag: Optional[str]
    current_parent: Optional[int]
    similarity_ground: str
    # 닫혔으면 파생 상태 표의 닫힘 근거 — 초안 대면의 출구만 채운다.
    close_basis: Optional[str] = None
    # node 인덱스가 읽는 상태 — open 또는 닫힘 근거, 표에 행이 없거나 출구를
    # 지나지 않았으면 None(번호만 나간다). 초안 대면의 출구만 채운다.
    node_state: Optional[str] = None
