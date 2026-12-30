"""Confrontation — 검색 한 벌의 **주입 자리**.

정본의 배역: «검색 한 벌 — 벡터 유사 + 축어 정확일치 + 사슬. 예약 대면과
질의 recall이 공유. 표류 계량도 이 자리». 그 한 벌의 실 조립(임베더·
색인·축어 창구)은 **다음 단계(2c)의 몫**이고, 여기서는 쓰기 층이 의존하는
**모양**만 못박는다 — 그래야 2b가 검색 층의 완성을 기다리지 않는다.

★**대면에 실릴 것을 정하는 자리는 여기 하나다**. 형제를 따로 얹는 몫이
없으므로 — 형제도 같은 눈금으로 경쟁한다 — 이 seam이 안 준 것은 대면에 없다.
:class:`~lncontext.body.reserve_op.ReserveOp` 이 더하는 것은 히트가 아니라
**경계의 진술의 계수**뿐이다(«형제 N»).

모집단은 **검색 가능 현행**(= 현행 ∧ ¬물러남)이다 — 물러난 항목을 정본으로
제시하지 않는다(«물러남 → recall·대면: 제외»).
"""

from __future__ import annotations

from typing import Optional, Protocol

from lncontext.body.confrontation_result import ConfrontationResult


class Confrontation(Protocol):
    """예약 대면의 검색 한 벌 — 질의 재료를 받아 히트/경계의 진술을 준다."""

    def search(
        self,
        gist: str,
        body: str,
        stage_tag: str,
        parent_ref: Optional[int],
    ) -> ConfrontationResult:
        """질의 재료(요지+본문·사슬 위치)로 정본과 대면한다.

        0건이면 히트 대신 **경계의 진술**을 실어 돌려준다(«0건은 거절이
        아니라 경계의 진술»). 절단·근사 대체는 하지 않는다 — 상한을 넘으면
        자르지 말고 고지를 싣는다.
        """
        ...
