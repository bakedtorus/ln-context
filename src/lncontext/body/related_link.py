"""RelatedLink — 대면의 related 답 하나가 남긴 연결.

근거 인용(:class:`~lncontext.body.citation_edge.CitationEdge`)과 갈린 제 표(``related_link``)의
한 줄이다. 칸은 인용과 같다 — ``from_no`` 는 related로 답한 초안, ``to_no`` 는 그 대상,
``target_ordinal`` 은 답할 때 대상의 현행 판 서수(그때-판), ``at`` 은 누운 시각이다.

★**방향이 없다**: 저장은 «답한 쪽 → 대상»으로 하지만 읽는 쪽은 두 끝을 같은 이웃으로 읽는다
(:meth:`~lncontext.body.edge_store.EdgeStore.related_of`). 근거 인용처럼 «누가 누구를 근거로
삼았나»를 말하지 않으므로, 인용을 읽는 자리(upstream report·adopted_by·followup 검사)에는
들어가지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RelatedLink:
    """related로 답한 초안 ↔ 대상. ``target_ordinal`` 이 그때-판 스탬프다."""

    from_no: int
    to_no: int
    target_ordinal: int
    at: float

    def other_end(self, item_no: int) -> int:
        """*item_no* 의 반대쪽 끝 — 방향 없이 읽는 자리가 쓴다."""
        return self.to_no if item_no == self.from_no else self.from_no
