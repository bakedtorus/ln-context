"""RegisterOutcome — 등록이 돌려주는 것 (계약).

응답 = 확정 번호 · **검증 통과한 태그 에코** · 누운 간선 요약.

- 태그는 «계산된 층»이 아니라 에코다(2026-08-11 — 층은 계산이 아니라 태그).
- 간선 요약은 «무엇이 누웠나»의 계수다 — 링크 짓는 노동이 따로 없는 대신(계약
 ) 무엇이 눕는지가 안 보이면 행위자가 자기 응답의 결과를 모른다.

★**이행 수 칸은 초안이 밝힌 대체를 근거로 물린 확정에만 선다**: 그
길만 대상의 자식을 새 node 아래로 옮긴다. 다른 확정에서 0으로 고정된 칸을 남기면 그 0이
«옮길 자식이 없었다»로 읽히는데, 거기서 참인 문장은 «옮기는 일 자체가 없다»다 — 그 둘은
다른 사실이라 그 밖의 확정에서는 칸이 ``None`` 이다.

★**색인 조각 수와 본문 글자 수 칸이 있다**: 편입이 이
등록의 텍스트를 몇 조각으로 갈랐나, 그리고 확정된 본문이 몇 글자였나 — node
하나가 주장 하나를 지는지를 기계가 셀 수 있는 두 수다. 응답 본문에는 안 실리고
(같은 사실을 두 자리에 두지 않는다) 표면이 고지 하나의 값으로 쓴다.

★**글자 수를 표면이 세지 않고 여기서 센다**: 확정 문 넷 중 «초안 그대로» 둘은
본문을 인자로 받지 않고 op이 초안 장부에서 갈아끼우므로, 표면이 세면 그 둘에서
0을 세게 된다. 확정된 본문을 아는 자리는 이 op 하나다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Optional, Tuple

if TYPE_CHECKING:
    from lncontext.body.work_queries import NextWorkRow


@dataclass(frozen=True)
class RegisterOutcome:
    """확정 번호와 그 등록이 남긴 것들."""

    item_no: int
    stage_tag: str
    # 근거 인용만 — 쓰는 이가 넘긴 cited_nos.
    citations_laid: Tuple[int, ...]
    complements_laid: Tuple[int, ...]
    # 확정이 세운 판의 서수 — 쓰기 표면이 호출자의 수명 장부에 (번호, 서수)로 적는다.
    revision_ordinal: int
    # 결론 인수 역할 사건이 누운 reflection들 — 비면 그런 연결이 없다.
    followed_up_laid: Tuple[int, ...] = field(default_factory=tuple)
    # 덮임 신고가 누웠으면 덮인 부모 번호 — 없으면 신고가 없었다.
    covered_no: Optional[int] = None
    # 완료 신고(종단 바로 앞 stage의 신고)일 때만 선다 — 그 밖은 None.
    next_work_rows: Optional[Tuple["NextWorkRow", ...]] = None
    # 이 확정이 이어받아 닫은 옛 node들 — 비면 이어받기가 없다.
    taken_over_laid: Tuple[int, ...] = field(default_factory=tuple)
    # 이 확정이 물린 node — 없으면 물린 것이 없다.
    superseded_no: Optional[int] = None
    # 밝힌 대체를 근거로 물렸을 때 대상에서 옮긴 자식 수 — 그 밖은 None.
    migrated_children: Optional[int] = None
    # 그때 대상 아래 남긴 근거 가지의 뿌리 — 없으면 None.
    kept_child_no: Optional[int] = None
    # 대면의 related 답으로 누운 연결의 대상 — 근거 인용과 다른 표다.
    related_laid: Tuple[int, ...] = field(default_factory=tuple)
    # 초안이 밝혀 이 확정이 subtree째 데려온 자식들 — 번호 차례, 비면 데려가기가 없다.
    adopted_child_nos: Tuple[int, ...] = field(default_factory=tuple)
    # replaces 답으로 이 확정이 물린 node들 — superseded_no의 길과 따로 쌓인다.
    superseded_nos: Tuple[int, ...] = field(default_factory=tuple)

    def all_superseded(self) -> Tuple[int, ...]:
        """이 확정이 물린 node 전부 — 가벼운 길·밝힌 대체의 superseded_no와 replaces 답, 번호 차례."""
        found = set(self.superseded_nos)
        if self.superseded_no is not None:
            found.add(self.superseded_no)
        return tuple(sorted(found))

    def citation_count(self) -> int:
        """누운 근거 인용 간선의 수 — 0도 답이다(«아무것도 안 눕었다»). related 연결은 세지 않는다."""
        return len(self.citations_laid)

    def complement_count(self) -> int:
        """누운 병립 간선의 수 — 인용과 같은 이유로 0도 실린다."""
        return len(self.complements_laid)
