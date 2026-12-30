"""ItemCompanion — 항목 한 벌의 **꼴**.

한 배역이 두 꼴이다(Companion): **가벼운 꼴**(recall) ⊥ **상태 꼴**(핀포인트).
그리고 «상태는 가벼운 꼴 **위에 얹는다**» — 그래서 여기서도 상태는 별도 타입이
아니라 같은 객체의 한 칸(:attr:`state`)이다. 꼴 일치가 규칙이 아니라 **구조로**
참이 되는 자리다(«Companion = 한 배역·두 꼴»의 실물).

가벼운 꼴의 칸: {번호·요지·본문·층 태그(**칸을 읽는다** — 계산 아님)·현재
부모·한 홉 동반(부모 요지 + 인용 발췌)·출처 표식}.

★**한 홉을 넘지 않는다**(마지막): 더 필요하면 핀포인트로 한 번 더 간다
(검색 비용 0). 자식·피인용을 싣지 않는 것도 같은 규율이다(«recall 한 홉 =
부모+인용만» — 응답 폭이 차수에 비례해 터진다).

★**예산이 다해도 히트는 사라지지 않는다**: 번호만 남고 본문이 빠진다
(:meth:`number_only`) — 목록에서 조용히 빼면 «없었다»로 읽힌다. 예산이 만든 공백은
**본문 탑재 상태의 값으로** 표시된다.

★그리고 그 공백은 **누가 만들었는지가 갈린다**(:attr:`beyond_budget`): 예산이
밀어낸 자리는 «아직 안 준 것»이라 조망 카드 층이 데려갈 꼬리이고, 장부가 접은
자리는 «이미 준 것»이라 어느 해상도에도 다시 오르지 않는다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Tuple

from lncontext.body.companion_citation import CompanionCitation
from lncontext.body.companion_state import CompanionState
from lncontext.body.notice import Notice
from lncontext.body.reliability_mark import ReliabilityMark
from lncontext.render.section_quotation import SectionQuotation


@dataclass(frozen=True)
class ItemCompanion:
    """항목 한 벌 — 가벼운 꼴, 그리고 (핀포인트면) 그 위에 얹힌 상태."""

    item_no: int
    gist: str
    body: SectionQuotation
    stage_tag: Optional[str] = None
    current_parent: Optional[int] = None
    parent_gist: str = ""
    # 부모가 요지를 가질 수 없는 자리(최상위 ⊥ 삭제됨)의 값 — 나머지 경우엔
    # ``parent_gist`` 가 차 있고 이 칸이 서지 않는다.
    parent_state: Optional[str] = None
    citations: Tuple[CompanionCitation, ...] = field(default_factory=tuple)
    origin: str = ""
    notices: Tuple[Notice, ...] = field(default_factory=tuple)
    state: Optional[CompanionState] = None
    beyond_budget: bool = False
    # stage에 선언된 신뢰 수준과 (미확인이면) 확정판 번호 — 수준이
    # 없는 stage면 ``None`` 이다. 번호만 남은 자리·접힌 자리도 같이 싣는다.
    reliability: Optional[ReliabilityMark] = None

    @classmethod
    def number_only(
        cls,
        item_no: int,
        whole_chars: Optional[int] = None,
        ordinal: Optional[int] = None,
        stage_tag: Optional[str] = None,
        reliability: Optional[ReliabilityMark] = None,
    ) -> "ItemCompanion":
        """예산이 다한 자리 — 번호와 **사유**만(빈 꼴로 접지 않는다).

        ★**접힌 자리와 갈라 둔다**(:meth:`folded`): 둘 다 «번호만»이지만 뜻이
        정반대다 — 이쪽은 «아직 안 준 것»이라 조망 카드가 데려갈 꼬리이고,
        저쪽은 «이미 준 것»이라 어느 해상도에도 다시 오르지 않는다(설계
         «수명 장부 판정이 카드 조립보다 먼저»). 상태 토큰으로 되짚으면
        두 자리가 값으로 갈려 그 갈림이 조용히 무너지지 않는다.

        ★**요지도 예산 밖이다**: 비어 있는 요지·본문은 «빈 글»이 아니라 안 실은
        글이다. 그 구별은 ``beyond_budget`` 상태와, 조립이 이미 읽어 둔 본문 길이
        *whole_chars* ·현행 판 서수 *ordinal* 이 진다 — 받는 쪽은
        그 번호와 판으로 다시 읽는다.
        """
        return cls(
            item_no=item_no,
            gist="",
            body=SectionQuotation.beyond_budget(
                whole_chars=whole_chars, ordinal=ordinal
            ),
            stage_tag=stage_tag,
            beyond_budget=True,
            reliability=reliability,
        )

    @classmethod
    def waiting_for_axis(
        cls,
        item_no: int,
        gist: str,
        whole_chars: int,
        ordinal: int,
        stage_tag: Optional[str] = None,
        current_parent: Optional[int] = None,
        parent_gist: str = "",
        parent_state: Optional[str] = None,
        origin: str = "",
        reliability: Optional[ReliabilityMark] = None,
    ) -> "ItemCompanion":
        """축이 아직 안 나간 닫음 node — 요지와 자리는 그대로이고 본문과 인용은 축과 함께 나간다."""
        return cls(
            item_no=item_no,
            gist=gist,
            body=SectionQuotation.axis_first(whole_chars, ordinal),
            stage_tag=stage_tag,
            current_parent=current_parent,
            parent_gist=parent_gist,
            parent_state=parent_state,
            origin=origin,
            reliability=reliability,
        )

    @classmethod
    def folded(
        cls,
        item_no: int,
        carriage: SectionQuotation,
        stage_tag: Optional[str] = None,
        reliability: Optional[ReliabilityMark] = None,
    ) -> "ItemCompanion":
        """이미 건넨 판이라 접은 자리 — 상태와 좌표는 **장부가** 정한다."""
        return cls(
            item_no=item_no,
            gist="",
            body=carriage,
            stage_tag=stage_tag,
            reliability=reliability,
        )

    def with_state(self, state: CompanionState) -> "ItemCompanion":
        """가벼운 꼴 위에 상태를 얹은 사본 — 꼴 일치가 구조로 참이 되는 한 수."""
        return ItemCompanion(
            item_no=self.item_no,
            gist=self.gist,
            body=self.body,
            stage_tag=self.stage_tag,
            current_parent=self.current_parent,
            parent_gist=self.parent_gist,
            parent_state=self.parent_state,
            citations=self.citations,
            origin=self.origin,
            notices=self.notices,
            state=state,
            beyond_budget=self.beyond_budget,
            reliability=self.reliability,
        )

    def is_stateful(self) -> bool:
        """상태 꼴인가 — 핀포인트가 얹었을 때만 참."""
        return self.state is not None

    def text(self) -> str:
        """본문 그대로(예산에 잘렸으면 그만큼) — 얼마나인지는 :attr:`body`."""
        return self.body.text()

    def carries_body(self) -> bool:
        """본문을 한 글자라도 실었는가 — 실었으면 조립이 수명 장부에 적은 판이다."""
        return not self.beyond_budget and bool(self.body.text())
