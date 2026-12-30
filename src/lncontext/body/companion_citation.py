"""CompanionCitation — 한 홉 동반의 **인용 발췌 한 줄**.

정본: «인용 발췌는 5상태 값 {인용됨·자리 미상·대상 삭제됨·못 찾음·예산 밖} —
**조용한 빈 문자열 금지**». 계승 A12(:class:`~lncontext.render.
section_quotation.SectionQuotation`)가 «원문 조각 또는 못 한 사유»를 값으로 나르는
층이고, 0.3에서는 대상이 파일이 아니라 **항목 본문**이라 상태가 하나 늘었다
(4상태 → 5상태: «대상 삭제됨» 추가 — 삭제된 잎을 가리키던 인용은 지우지 않고 끝점
표식으로 남기 때문이다).

★**«그때-판»이 인용의 시제다**: 인용 간선은 눕는 순간 대상의 현행 판 서수를
스탬프한다. 그래서 발췌는 지금의 현행이 아니라 **그때 그 판**에서 뜬다 — 대상이
개정돼도 인용이 가리키던 문장이 조용히 바뀌지 않는다.

★**여섯째는 «중복 생략»이다**(+ 2026-08-14 설계): 이
어휘가 답하는 물음은 하나이고(이 자리에 글이 왜 없는가) 그 답이 하나 늘었다 —
이미 이 응답의 다른 자리에 같은 판의 글이 있어서 싣지 않은 경우다. 기존 다섯 중
어느 것도 이 답을 담지 못한다: 대상을 찾았고, 살아 있고, 좌표를 알고, 예산이
남아 있어도 안 싣고, 그러면서 이 자리에는 글이 없다.

★**앞의 다섯은 실을 수 «없었던» 사유이고 이것은 실을 «필요가 없었던» 사유다** —
못한 것과 안 한 것은 다른 물건이라 이름이 «생략»을 담는다. 안 실린 자리를
«이미 실림»이라 부르면 주어가 뒤바뀌어 이 인용이 실린 것으로 읽힌다(폐기된
초안의 이름이 그것이었다).

★**위치는 상태가 말하지 않는다**: 대상 번호와 판 서수가 같은 자리에 이미 있고
그것이 인덱스다. 다른 다섯도 어디로 가면 되는지 말하지 않으므로, 여기에만
위치를 얹으면 이 값만 다른 물건이 된다.

★**«자리 미상»의 0.3 착지**: 계승에서 그것은 «색인 밖 히트라 절을 모른다»였다.
0.3에는 절 앵커가 아니라 판 좌표가 있으므로, 이 상태는 **그때-판 좌표가 결손된
간선**을 만났을 때 선다(저장 형태가 막지만 읽기는 쓰기의 성공을 가정하지 않는다
§0). 지어낸 상태가 아니라 그 자리에 남긴 관측이다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from lncontext.interface_text import (
    CITATION_ALREADY_SHOWN,
    CITATION_BEYOND_BUDGET,
    CITATION_CITED,
    CITATION_DELETED,
    CITATION_NOT_FOUND,
    CITATION_PLACELESS,
    CITATION_REVISION_MISSING,
    CITATION_TOKENS,
)
from lncontext.body.reliability_mark import ReliabilityMark
from lncontext.render.section_quotation import SectionQuotation

# 7상태(여섯째는 설계 · 일곱째는) — 이 어휘 밖의 값을
# 만들지 않는다. 토큰의 정본은 카탈로그다(:mod:`lncontext.interface_text`).
# ★일곱째(``revision_missing``)가 갈려 나온 이유: 옛 꼴은 «대상의 판 열이 없다»와
# «그때-판만 없다»를 둘 다 ``not_found`` 로 답하고 차이를 **문장**으로만 말했다.
# 문장이 걷힌 자리에서 그 둘이 한 토큰이면 고칠 길이 다른 두 사실이 뭉개진다.
CITED = CITATION_CITED
PLACELESS = CITATION_PLACELESS
TARGET_DELETED = CITATION_DELETED
NOT_FOUND = CITATION_NOT_FOUND
REVISION_MISSING = CITATION_REVISION_MISSING
BEYOND_BUDGET = CITATION_BEYOND_BUDGET
FOLDED_DUPLICATE = CITATION_ALREADY_SHOWN
CITATION_STATES = CITATION_TOKENS


@dataclass(frozen=True)
class CompanionCitation:
    """인용 한 홉 — 어느 번호의 그때-판을 어떻게 실었나(또는 왜 못 실었나)."""

    target_no: int
    target_ordinal: int
    state: str
    quotation: SectionQuotation
    # 인용된 node의 stage와 신뢰 값 — stage가 없으면 비고, 수준이
    # 선언되지 않은 stage면 신뢰 값이 없다.
    stage_tag: Optional[str] = None
    reliability: Optional[ReliabilityMark] = None
    # 인용된 node의 요지 — 요지만 싣는 인용(:meth:`is_summary_only`)에만 선다. 그 자리는
    # 본문 대신 요지·stage·수준·확정판 번호만 싣는다.
    gist: str = ""

    def __post_init__(self) -> None:
        if self.state not in CITATION_STATES:
            raise ValueError(
                f"citation state outside the vocabulary: {self.state!r} "
                f"— allowed: {CITATION_STATES}"
            )

    def is_unconfirmed(self) -> bool:
        """인용된 node가 unconfirmed 수준인가 — 본문·탑재 칸 없이 실리는 자리."""
        return self.reliability is not None and self.reliability.is_unconfirmed()

    def is_summary_only(self) -> bool:
        """요지만 싣는 인용인가 — unconfirmed 수준이거나, 축과 함께만 읽는 닫음 node 다."""
        return self.is_unconfirmed() or bool(self.gist)

    def text(self) -> str:
        """실린 원문 그대로 — 못 실었으면 빈 문자열(사유는 :attr:`state`)."""
        return self.quotation.text()

    def is_partial(self) -> bool:
        """일부만 실었나 — 통짜로 위장하지 않는다."""
        return self.quotation.is_partial()
