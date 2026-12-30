"""TodoReport — TODO 지도 한 판의 응답.

예산에 담긴 **블록**과, 담기 전의 **행 전량**과, 경계의 진술과, 못 담은 것의
고지를 함께 나른다. 넷이 한 봉투에 있어야 «지도에 안 보이는 것»이 언제나 어딘가에
적혀 있다 — 이 지도에서 무언가 조용히 사라지는 것은 기능 손실이 아니라 규율
손실이다(매듭 회피의 교정 기제가 이 압박뿐이므로).

**열린 잎 0건은 침묵이 아니라 경계의 진술이다**(마지막).
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Sequence, Tuple

from lncontext.body.notice import Notice
from lncontext.body.todo_entry import TodoEntry


class TodoReport:
    """담긴 블록 + 행 전량 + 경계의 값들 + 못 담은 것의 고지.

    ★**진술과 값이 갈려 있다**: :meth:`boundary` 는 응답이 싣는 칸이고,
    :meth:`boundary_statement` 는 **세션 주입**이 읽는 한 줄이다 — 훅은 지도를 산문
    으로 문맥에 넣으므로 그 자리에는 문장이 남는다(문장이 사는 세 자리 중 하나).
    """

    def __init__(
        self,
        entries: Sequence[TodoEntry],
        blocks: Sequence[str],
        boundary_statement: str,
        notices: Sequence[Notice] = (),
        surveyed: int = 0,
        origin_no: Optional[int] = None,
        extras: Optional[Mapping[str, int]] = None,
        derived_state_table_repaired: bool = True,
        map_basis: str = "",
        routes_not_shown: Optional[int] = None,
        role_ids: Sequence[str] = (),
    ) -> None:
        if not boundary_statement.strip():
            raise ValueError(
                "the boundary statement is empty — if zero rows becomes "
                "silence, the map claims there is nothing open; the caller "
                "of this constructor has to pass one"
            )
        self._entries: Tuple[TodoEntry, ...] = tuple(entries)
        self._blocks: Tuple[str, ...] = tuple(blocks)
        self._boundary = boundary_statement
        self._notices: Tuple[Notice, ...] = tuple(notices)
        self._surveyed = surveyed
        self._origin_no = origin_no
        self._extras: Dict[str, int] = dict(extras or {})
        self._repaired = derived_state_table_repaired
        # 재료가 무엇이었나 — given_origin · session_writes · store_writes.
        self._basis = map_basis
        # 기점 없는 판에서 예산에 못 담은 경로의 수 — 기점 판에는 없다(``None``).
        self._routes_not_shown = routes_not_shown
        # 지도를 거른 호출자의 역할 — 미선언이면 빈 꼴.
        self._role_ids: Tuple[str, ...] = tuple(role_ids)

    def entries(self) -> Tuple[TodoEntry, ...]:
        """행 전량 — **예산 이전**. 담긴 것과 있는 것을 구별해 물을 수 있다."""
        return self._entries

    def unknown_entries(self) -> Tuple[TodoEntry, ...]:
        """미상 행들 — 접히지 않아야 하는 것들."""
        return tuple(entry for entry in self._entries if entry.is_unknown())

    def blocks(self) -> Tuple[str, ...]:
        """층 절마다의 블록(예산에 담긴 것) — 차례는 프로세스 정의의 사슬."""
        return self._blocks

    def text(self) -> str:
        """지도 한 판 — 절들을 빈 줄로 잇는다."""
        return "\n\n".join(self._blocks)

    def is_empty(self) -> bool:
        """행이 0인가(담긴 것이 아니라 **있는 것**이 0인가)."""
        return not self._entries

    def boundary_statement(self) -> str:
        """세션 주입이 읽는 한 줄 — 응답의 칸은 :meth:`boundary` 다."""
        return self._boundary

    def boundary(self) -> Dict[str, Any]:
        """어디까지 봤나의 **값들** — 0행이어도(특히 0행이면) 실린다.

        ``extras`` 는 행이 되지 못한 잎의 계수들이고, 0인 사유는 칸을 안 세운다 —
        없는 갈래를 매번 해명하면 그 자리가 잡음이 된다.
        """
        boundary: Dict[str, Any] = {
            "open_leaf_count": len(self._entries),
            "surveyed_count": self._surveyed,
            "derived_state_table_repaired_flag": self._repaired,
            "role_names": list(self._role_ids) or None,
        }
        if self._basis:
            boundary["map_basis"] = self._basis
        if self._routes_not_shown is not None:
            boundary["routes_not_shown"] = self._routes_not_shown
        if self._origin_no is not None:
            boundary["origin_no"] = self._origin_no
        if self._extras:
            boundary["extras"] = dict(self._extras)
        return boundary

    def notices(self) -> Tuple[Notice, ...]:
        """예산이 못 담은 것의 고지 — 비면 담긴 것이 전량이라는 뜻이다."""
        return self._notices

    def was_truncated(self) -> bool:
        """예산 때문에 못 담은 행(또는 경로)이 있는가."""
        return bool(self._notices) or bool(self._routes_not_shown)

    def map_basis(self) -> str:
        """재료가 무엇이었나 — given_origin · session_writes · store_writes."""
        return self._basis

    def routes_not_shown(self) -> Optional[int]:
        """기점 없는 판에서 예산에 못 담은 경로의 수 — 기점 판이면 ``None``."""
        return self._routes_not_shown

    def surveyed(self) -> int:
        """상태 계산이 훑은 노드 수 — 경계의 진술이 싣는 계수."""
        return self._surveyed
