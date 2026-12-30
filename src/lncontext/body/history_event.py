"""HistoryEvent — 이력 1단계가 시각 축에 세우는 한 줄 (1단계).

§9: «판 열 전량 [{판 서수·시각·동사·근거 매듭}] + **시스템 주도 사건**(대체 이행)을
시각 축으로 병합». 두 출처가 한 열로 서므로 종류 칸이 그 둘을 가른다.

★**이행 사건의 병합이 없으면 «어쩌다 여기 매달렸나»가 어느 창구로도 안 답해진다**
: 대체는 자기 판이 아니라 **남이 선 사건**이다 — 항목의 판 열만 읽으면 그
항목에는 아무 일도 없었던 것처럼 보인다.

★**본문이 없다**: 판 한 줄이 상수 크기라 전수가 유계이고, 그래서 이 창구에는
예산 축 자체가 없다. 내용이 필요하면 판 좌표로 2단계에 간다.

★**이 열에 서는 사건은 이행 하나뿐이고, 그 이행에 사유가 둘이다**(잠정 ·
2026-08-13 재배치 신설): «대체이행»은 시스템이 말없이 하는 재배선이고 «재배치»는
**행위자의 동사**다. 그래서 종류 칸(:data:`MIGRATION`) 아래 ``cause`` 가 한
겹 더 갈린다 — 뭉뚱그리면 «남이 데려갔다»와 «내가 옮겼다»가 한 문장으로 읽혀 이력
이 거짓을 말한다(재배선이 아닌 것을 «시스템이 재배선했다»로 적는 것). 색인·만료
같은 운영 사건은 여전히 여기 없고 별도 로그의 몫이다. 재론 조건: 색인 사고의 흔적
이 이력에 남아야 한다는 요구가 서면(그 대가는 이력이 운영 로그로 번지는 것).

★**재배치 줄은 사유를 싣는다**(``reason``): 이사는 두 갈래 모두 사유가
필수이고, 부모만 옮기는 갈래에는 그 사유가 실릴 판이 없어 이 줄이 유일한 자리다.

★**줄은 문장을 안 짓는다**: 옛 꼴은 이 칸들을 갈래마다 다른 틀에 끼워
한 줄로 냈는데, 그 줄이 나르는 사실이 전부 이미 칸이었다. 남는 것은 칸에 없던
하나뿐이고 그것도 계산이다 — :meth:`validation_bypassed`.

★**판의 동사가 넷이 되고, 넷째가 자기 문면을 갖는다**(2026-08-13 «자리» 재배치):
재분류(``retag``) 판은 내용이 그대로 승계돼 판 서수·동사만으로는 «아무 일도
없는 판»으로 읽힌다. 그래서 이 자리에서 **옛 태그 → 새 태그와 사유**를 싣는다 —
태그 변경 재배치 한 번은 이력 1단계에 **두 줄**(이행 사건 + 재분류 판)로 서고, 둘이
시각 축에서 나란히 «어쩌다 여기 매달렸나»(이행)와 «왜 성격이 바뀌었나»(재분류)를
함께 답한다. 한 줄로 뭉치지 않는 이유는 둘이 **다른 사실**이기 때문이다: 자리를
옮긴 것과 그 항목이 무엇이었나를 다시 본 것.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from lncontext.body.migration_event import (
    CAUSE_RELOCATION,
    CAUSE_SUPERSESSION,
    MIGRATION_CAUSES,
)
from lncontext.body.schema import VERB_RETAG
from lncontext.interface_text import (
    EVENT_KIND_TOKENS,
    EVENT_MIGRATION,
    EVENT_REVISION,
)

# 토큰의 정본은 카탈로그다(:mod:`lncontext.interface_text`) — 이 모듈이 쥐는
# 것은 «이 어휘가 무엇을 뜻하는가»뿐이다.
REVISION = EVENT_REVISION
MIGRATION = EVENT_MIGRATION
EVENT_KINDS = EVENT_KIND_TOKENS


@dataclass(frozen=True)
class HistoryEvent:
    """판 하나 또는 이행 하나 — 시각으로 한 열에 선다."""

    kind: str
    at: float
    ordinal: Optional[int] = None
    verb: Optional[str] = None
    knot_ref: Optional[int] = None
    old_parent: Optional[int] = None
    new_parent: Optional[int] = None
    ground: Optional[Tuple[int, int]] = None
    is_ungrounded: bool = False
    cause: Optional[str] = None
    # 재배치 이행의 사유 — 대체이행 줄에는 비어 있다.
    reason: Optional[str] = None
    # 재분류 판의 세 칸 — 다른 판에는 비어 있다.
    old_stage_tag: Optional[str] = None
    new_stage_tag: Optional[str] = None
    note: Optional[str] = None

    def __post_init__(self) -> None:
        if self.kind not in EVENT_KINDS:
            raise ValueError(
                f"history event kind outside the vocabulary: {self.kind!r} — "
                f"allowed kinds {EVENT_KINDS}"
            )
        # 사유 없는 이행은 문면을 지을 수 없다 — 조용히 «대체이행»으로 접으면
        # 행위자가 옮긴 것을 시스템의 재배선이라 적게 된다(그 반대도 같다).
        # 이건 사용자 입력의 병이 아니라 **이 층의 버그**라 거절이 아니라 raise다.
        if self.kind == MIGRATION and self.cause not in MIGRATION_CAUSES:
            raise ValueError(
                f"migration event has no cause, or one outside the "
                f"vocabulary: {self.cause!r} — allowed causes "
                f"{MIGRATION_CAUSES}"
            )
        if self.kind == REVISION and self.cause is not None:
            raise ValueError(
                f"revision event carries a migration cause: {self.cause!r} — "
                "cause is a field of migration events only"
            )
        if self.kind == REVISION and self.reason is not None:
            raise ValueError(
                f"revision event carries a relocation reason: "
                f"{self.reason!r} — a revision states its reason in note "
                "(retag); this field belongs to migration events"
            )
        if self.cause == CAUSE_SUPERSESSION and self.reason is not None:
            raise ValueError(
                f"supersession migration carries a reason: {self.reason!r} — "
                "the reason node of the supersession edge answers why; leave "
                "this field empty"
            )
        # 재분류의 세 칸은 판의 것이다 — 이행 사건에 실리면 «자리를 옮긴 사실»과
        # «성격이 달라진 사실»이 한 줄로 뭉개진다(둘은 다른 사실이다 · 위 도크).
        if self.kind == MIGRATION and (
            self.old_stage_tag is not None
            or self.new_stage_tag is not None
            or self.note is not None
        ):
            raise ValueError(
                "migration event carries retag fields — the stage tags and "
                "the note belong to the retag revision, not to the "
                f"migration: {self.old_stage_tag!r} -> "
                f"{self.new_stage_tag!r}"
            )

    def is_retag(self) -> bool:
        """이 줄이 재분류 판인가."""
        return self.kind == REVISION and self.verb == VERB_RETAG

    def validation_bypassed(self) -> bool:
        """이 사건이 **검증을 우회한 흔적**을 남기는가.

        셋이 같은 답을 낸다 — 근거 매듭 없이 눕은 판, 사유 없이 선 재분류 판,
        사유 없이 선 재배치. 셋 다 저장 형태가 요구한 «왜»가 비어 있다는 뜻이고,
        그 사실이 응답에서 조용해지면 우회한 쓰기가 정상 쓰기와 구별되지 않는다.
       저장 사실 하나가 아니라 **계산**인 이유는 세 자리가 «왜»를
        서로 다른 칸에 적기 때문이다.
        """
        if self.is_retag():
            return not self.note
        if self.cause == CAUSE_RELOCATION:
            return not self.reason
        return self.is_ungrounded
