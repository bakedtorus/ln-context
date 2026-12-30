"""HierarchyReport — 계층구조 조회 한 번의 응답.

행들만 돌려주면 «0건»이 침묵이 된다. 그래서 이 봉투는 행과 함께 **경계의 값들**을
나른다(0건은 거절이 아니라 무엇이 0인가·어디까지 봤나·전부가 아니다를 실은
정상 응답).

★**경계는 문장이 아니라 칸이다**: 옛 진술은 기점·필터·훑은 수·실린
수·잘린 가지를 라벨과 구분자로 이어 붙인 한 줄이었는데, 그 다섯은 이미 응답의
칸이거나 칸이 될 값이었다. 뜻(«훑은 수란 무엇인가» · «물러남은 남고 삭제는
없다»)은 부를 때마다 같은 말이라 도구 설명이 나른다.

행의 차례는 여기서 이미 서 있다 — **층 절 순서**(:class:`~lncontext.body.
process_definition.ProcessDefinition` 에서 읽는다 · 지도가 어휘를 복제하지
않는다) + 절 안 최근순(잠정). 구조는 차례가 아니라 ``depth`` ·
``current_parent`` 열이 나른다 — 어느 정렬도 «부모 다음 자식»을 보증하지 않기
때문이다(정렬 자리의 문면 그대로).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from lncontext.body.hierarchy_row import HierarchyRow


class HierarchyReport:
    """정렬된 행 + 경계의 값들 + 잘림·이상 고지."""

    def __init__(
        self,
        origin: int,
        rows: Sequence[HierarchyRow],
        surveyed: int,
        origin_given: bool = False,
        state_filter: Optional[Tuple[str, ...]] = None,
        stage_filter: Optional[Tuple[str, ...]] = None,
        derived_state_table_repaired: bool = True,
        anomalies: Sequence[Tuple[int, str]] = (),
    ) -> None:
        self._origin = origin
        self._rows: Tuple[HierarchyRow, ...] = tuple(rows)
        self._surveyed = surveyed
        self._origin_given = origin_given
        self._state_filter = state_filter
        self._stage_filter = stage_filter
        self._repaired = derived_state_table_repaired
        self._anomalies: Tuple[Tuple[int, str], ...] = tuple(anomalies)

    def origin(self) -> int:
        """기점 번호 — «전체»면 프로젝트 루트다(행으로는 안 나온다)."""
        return self._origin

    def rows(self) -> Tuple[HierarchyRow, ...]:
        """행 전량 — 층 절 순서 · 절 안 최근순."""
        return self._rows

    def is_empty(self) -> bool:
        """행이 0인가 — 그래도 침묵이 아니다(:meth:`boundary`)."""
        return not self._rows

    def boundary(self) -> Dict[str, Any]:
        """어디까지 봤나의 **값들** — 0행이어도(특히 0행이면) 실린다.

        ``origin_no`` 는 부르는 쪽이 기점을 준 자리에만 선다: 안 주면 이 문은
        뿌리 목록을 답하므로 «기점 = 루트»는 반향이지 답이 아니다.
        ``derived_state_table_repaired_flag`` 가 거짓이면 파생 상태 표를
        고치지 못해 트리 순회로 답했다는 뜻이라, 답이 «계산된 상태»가 아니다.
        """
        boundary: Dict[str, Any] = {
            "surveyed_count": self._surveyed,
            "row_count": len(self._rows),
            "truncated_nos": [
                row.item_no for row in self.truncated_rows()
            ],
            "derived_state_table_repaired_flag": self._repaired,
        }
        if self._origin_given:
            boundary["origin_no"] = self._origin
        if self._state_filter is not None:
            boundary["state_filter"] = list(self._state_filter)
        if self._stage_filter is not None:
            boundary["stage_filter"] = list(self._stage_filter)
        return boundary

    def surveyed(self) -> int:
        """상태 계산이 훑은 노드 수 — 필터로 걸러지기 **전**의 모집단."""
        return self._surveyed

    def section_tags(self) -> Tuple[str, ...]:
        """행이 실제로 실린 층 절들 — 차례는 프로세스 정의의 사슬 순서."""
        tags: List[str] = []
        for row in self._rows:
            if row.stage_tag not in tags:
                tags.append(row.stage_tag)
        return tuple(tags)

    def rows_in(self, stage_tag: str) -> Tuple[HierarchyRow, ...]:
        """그 층 절의 행들 — 절 안은 최근순."""
        return tuple(row for row in self._rows if row.stage_tag == stage_tag)

    def row_of(self, item_no: int) -> Optional[HierarchyRow]:
        """번호로 한 행 — 없으면 ``None``(필터에 걸렸거나 범위 밖)."""
        index: Dict[int, HierarchyRow] = {
            row.item_no: row for row in self._rows
        }
        return index.get(item_no)

    def truncated_rows(self) -> Tuple[HierarchyRow, ...]:
        """가지를 못 본 행들 — 잘림은 숨기지 않는다."""
        return tuple(row for row in self._rows if row.truncated_by is not None)

    def anomalies(self) -> Tuple[Tuple[int, str], ...]:
        """관측된 구조 위배 (번호·표식) — 계산이 남긴 것 전량(마지막).

        필터로 걸러진 행의 이상도 여기 남는다 — 이상은 «보고 싶은 것»과 무관한
        관측이라 필터가 지울 수 있는 것이 아니다.
        """
        return self._anomalies
