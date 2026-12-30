"""LinkNeighbours — 한 항목의 관계 그래프 이웃 번호.

핀포인트(get_nodes)가 현행 항목의 상태에 얹는 이웃 번호 다섯이다. 간선 종류와
방향으로 갈리고, **자르지 않는다** — 본문을 상한까지만 싣는 ``citations`` 와 달리
여기는 번호뿐이라 상한이 필요 없다(응답 전체의 바깥 경계는 요청 번호 묶음 상한).

- ``cited_nos`` — 이 항목이 인용한 항목 전부(인용 간선 from = 이 항목).
- ``citing_nos`` — 이 항목을 인용한 뒤 항목 전부(같은 간선을 반대로 읽는다 —
  새 간선을 쓰지 않는다).
- ``related_nos`` — 이 항목과 related로 이어진 항목 전부. 방향이 없다 —
  이 항목이 초안일 때 related로 답한 것과, 나중 초안이 이 항목을 related로 답한 것을 함께
  싣는다. 근거 인용(``cited_nos``·``citing_nos``)과는 다른 표의 사실이다.
- ``child_nos`` — 현재 부모가 이 항목인 항목 전부(현재-부모 축).
- ``predecessor_nos`` — 이 항목이 대체한 항목 전부(``successor_no`` 의 반대 방향).
- ``grounds_of`` — 이 항목을 근거(ground_knot)로 선 대체들, (물러난 번호, 후계 번호)
  쌍의 열. 근거 integration을 리뷰하는 쪽이 어느 이행을 리뷰하는지 읽는
  자리다. 한 근거가 여러 대체를 물릴 수 있어 쌍이 여럿일 수 있다.

번호 열 다섯은 오름차순·중복 없음이고, 쌍의 열은 간선이 누운 차례다. 삭제된 이웃도 간선이 남아 있으므로 번호로
남는다 — 이 값은 간선의 사실이지 이웃의 상태가 아니다.

값을 채우는 자리는 :meth:`~lncontext.body.edge_store.EdgeStore.link_neighbours_of`
(번호 묶음 한 벌을 종류마다 질의 하나로 읽는다)이고, 표면 wire 층은 그리기만 한다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Tuple


@dataclass(frozen=True)
class LinkNeighbours:
    """간선 종류 × 방향으로 갈린 이웃 번호 다섯 — 각 오름차순·잘림 없음."""

    cited_nos: Tuple[int, ...] = ()
    citing_nos: Tuple[int, ...] = ()
    related_nos: Tuple[int, ...] = ()
    child_nos: Tuple[int, ...] = ()
    predecessor_nos: Tuple[int, ...] = ()
    # (물러난 번호, 후계 번호) — 이 항목이 근거로 선 대체들.
    grounds_of: Tuple[Tuple[int, int], ...] = ()

