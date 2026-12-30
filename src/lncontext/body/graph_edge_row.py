"""GraphEdgeRow — 연결관계도의 간선 행 하나.

§11이 든 칸 그대로다: {from·to·종류(**파생**[현재 축·이행 표식·생성 부모 번호] ·
**인용** · **병립**[속성]) · 근거 매듭(번호 + 처분 — **대체 간선만 참·나머지는
«없음» 명시**) · 끝점 표식(삭제됨·물러남 + 후계)}.

★**요지·본문은 싣지 않는다** — 위상만 답한다. 내용이 필요하면 번호로 다른 문에
간다(핀포인트 §8·recall). 이 규율이 깨지면 연결관계도가 recall의 못난 사본이
된다.

★**«없음»을 명시한다**: 근거 매듭이 없는 간선(파생·인용·보완)에서 그 자리를 그냥
비우면 «조회를 안 한 것»과 «없는 것»이 같은 화면이 된다(의 결). 그래서
:meth:`ground_statement` 는 언제나 말을 한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple

from lncontext.body.node_mark import NodeMark
from lncontext.interface_text import (
    EDGE_CITATION,
    EDGE_DERIVATION,
    EDGE_PARALLEL,
    EDGE_RELATED,
    EDGE_TOKENS,
)

# 간선 종류 — §2.2의 셋과 related 연결. 토큰의 정본은
# 카탈로그다(:mod:`lncontext.interface_text`). related는 방향이 없다:
# from은 답한 초안, to는 대상이라는 저장 차례를 그대로 싣지만 근거의 방향을 뜻하지 않는다.
DERIVATION = EDGE_DERIVATION
CITATION = EDGE_CITATION
PARALLEL = EDGE_PARALLEL
RELATED = EDGE_RELATED

EDGE_KINDS: Tuple[str, ...] = EDGE_TOKENS


@dataclass(frozen=True)
class GraphEdgeRow:
    """간선 한 줄 — 위상 + 표식. 내용은 없다."""

    from_no: int
    to_no: int
    kind: str
    from_mark: NodeMark
    to_mark: NodeMark
    born_parent: Optional[int] = None
    has_migrated: bool = False
    attr: Optional[str] = None
    ground_knot_no: Optional[int] = None
    ground_disposition: Optional[str] = None

    def __post_init__(self) -> None:
        if self.kind not in EDGE_KINDS:
            raise ValueError(
                f"edge kind outside the vocabulary: {self.kind!r} — allowed "
                f"kinds {EDGE_KINDS}"
            )

    def key(self) -> Tuple[str, int, int, Optional[str]]:
        """같은 간선인가를 정하는 좌표 — 다이아몬드 접기의 열쇠."""
        return (self.kind, self.from_no, self.to_no, self.attr)
