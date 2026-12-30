"""TodoEntry — TODO 지도의 한 행.

행이 되는 것은 **열린 잎 + 미상뿐**이다. 그루핑으로 열린 조상은 행이 아니라 이
행에 **동행하는 문맥**(조상 경로 요지)이다 — 조상을 행으로 세면 사슬 하나가
층마다 한 줄씩 뜨고, 그러면 압박의 단위가 «열린 사슬»이 아니라 «열린 노드»가 되어
지도가 자기 목적을 잃는다.

★줄의 **형식**은 정본이 정하지 않은 국소 선택이다(구현 시 확정). 그래서
싣는 것을 정본이 든 것으로 좁혔다: 번호·요지·상태(미상일 때)·조상 경로 요지·
**이행 표식**(«문맥이 과거와 달라졌다»의 신호). 그 밖의 칸을 여기서
지어내면 지도가 다른 표면의 몫을 흉내내게 된다(상태 전부는 핀포인트).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Tuple

from lncontext.body.tree_status import UNKNOWN
from lncontext.interface_text import text

# 조상 경로의 이음쇠 — 위에서 아래로 읽는다.
CONTEXT_JOINT = " › "


@dataclass(frozen=True)
class TodoEntry:
    """열린 잎(또는 미상) 하나 + 그 사슬의 문맥."""

    item_no: int
    gist: str
    stage_tag: str
    state: str
    ancestor_gists: Tuple[str, ...]
    has_migrated: bool = False
    # 이 잎 아래 설 수 있는 작업 축 stage 들 — 다음에 쓸 stage.
    next_stage_tags: Tuple[str, ...] = ()

    def is_unknown(self) -> bool:
        """미상인가 — 접지 않는다(조용히 사라지면 규율 손실)."""
        return self.state == UNKNOWN

    def line(self, shared_ancestor_count: int = 0) -> str:
        """한 줄 — `[번호] 요지 [· 표식들]`.

        ★**이 줄은 응답의 칸이 아니다**: 응답은 번호·요지·표식을
        각자의 칸으로 싣고, 이 줄은 **세션 주입**(훅·warm-up)이 읽는 지도의
        한 행이다. 그래서 문면은 카탈로그의 훅 갈래(``hook.map_row*``)가 진다 —
        여기서 만드는 것은 **표식의 목록**이고, 그 목록이 비었나 아닌가가
        키를 고른다.

        ``shared_ancestor_count`` 앞부분은 절 머리가 이미 나른다. 나머지를
        suffix로 명시하며, 기본 호출은 언제나 완전한 독립 행이다.
        """
        if not 0 <= shared_ancestor_count <= len(self.ancestor_gists):
            raise ValueError("shared ancestor count is outside this path")
        marks: List[str] = []
        ancestors = self.ancestor_gists[shared_ancestor_count:]
        if ancestors:
            marks.append(
                text(
                    "hook.map_row_context_suffix" if shared_ancestor_count
                    else "hook.map_row_context",
                    ancestors=CONTEXT_JOINT.join(ancestors),
                )
            )
        if self.is_unknown():
            marks.append(UNKNOWN)
        if self.has_migrated:
            marks.append(text("hook.map_row_migrated"))
        if not marks:
            return text(
                "hook.map_row",
                item_no=self.item_no,
                gist=self.gist,
            )
        return text(
            "hook.map_row_with_marks",
            item_no=self.item_no,
            gist=self.gist,
            marks=" · ".join(marks),
        )
