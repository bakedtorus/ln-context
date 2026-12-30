"""IndexCompaction — copy live rows into an unused pair.

죽은 행과 고아가 쌓이면 행렬이 «읽히지 않는데 자리를 먹는 행»으로 부풀고, 전수
경로와 버킷 조회가 그 무게를 함께 진다. 재구축은 그 무게를 걷어내는 유일한 길이며,
행 번호가 파일 안의 물리적 위치라 **번호를 갈아 끼우는 일**이 곧 재구축이다.

절차는 하나의 원자적 교대다:

1. 현재 장부에 즉시 쓰기 트랜잭션을 열어 **편입을 막는다**.
2. 살아 있는 행을 행 번호 순으로 새 행렬 파일에 옮겨 적는다(값은 안 건드린다).
3. 새 장부에 새 행 번호로 눕히고 버킷과 메타(차원·판 번호·판 행 수)를 그대로
   옮긴다. 죽은 행 계수만 안 옮긴다 — 그 행들을 실제로 걷어냈으므로 0이 참이다.
4. 포인터 파일을 새 쌍으로 원자 교체한다. 이전 파일은 삭제하지 않는다.

편입과 읽기는 잠금을 얻거나 질의를 시작할 때 포인터를 다시 읽으므로 옛 쌍에 쓰는
일이 없다. 옛 행렬을 매핑한 채인 읽기는 그 질의를 마치고 다음 질의에서 새 쌍을
연다.

★**실패하면 옛 쌍이 그대로 산다**: 포인터 교체가 마지막이라, 중간에 죽으면 새 쌍의
파일 둘이 남을 뿐 답은 옛 쌍이 계속 낸다. 부분 파일의 이름도 재사용하지 않는다.
호출자는 전체 연산 동안 IndexAccess를 보유한다.
"""

from __future__ import annotations

import logging
from typing import List, Tuple

import numpy as np

from lnsealedrecord.index_layout import IndexLayout
from lnsealedrecord.index_ledger import IndexLedger
from lnsealedrecord.vector_matrix import RESIDENT_ROW_BLOCK, VectorMatrix

logger = logging.getLogger(__name__)



class IndexCompaction:
    """한 번의 재구축 — 옛 쌍을 읽어 새 쌍을 세우고 포인터를 갈아 끼운다."""

    def __init__(self, layout: IndexLayout) -> None:
        self._layout = layout

    def compact(
        self,
        pair: int,
        ledger: IndexLedger,
        matrix: VectorMatrix,
    ) -> int:
        """옛 *pair* 를 새 쌍으로 옮겨 적고 **새 쌍 번호**를 준다."""
        if self._layout.current_pair() != pair:
            raise RuntimeError("index compaction received a stale pair")
        fresh_pair = self._layout.unused_pair()
        with ledger.writing():
            rows = ledger.rows_in_order()
            fresh_matrix = VectorMatrix(
                self._layout.matrix_path(fresh_pair), matrix.dimension()
            )
            self._carry_vectors(rows, matrix, fresh_matrix)
            fresh_ledger = IndexLedger(
                self._layout.ledger_path(fresh_pair), self._layout.generation()
            )
            try:
                fresh_ledger.align()
                with fresh_ledger.writing() as connection:
                    fresh_ledger.absorb_meta_from(connection, ledger)
                    fresh_ledger.seat_rows(connection, rows)
            finally:
                fresh_ledger.close()
            self._layout.point_at(fresh_pair)
        matrix.close()
        logger.info(
            "index rebuild — pair %d -> %d (%d live rows copied over; old files retained)",
            pair,
            fresh_pair,
            len(rows),
        )
        return fresh_pair

    # ------------------------------------------------------------------ 내부

    @staticmethod
    def _carry_vectors(
        rows: List[Tuple[int, int, int, str, str, object]],
        source: VectorMatrix,
        sink: VectorMatrix,
    ) -> None:
        """살아 있는 행의 벡터를 순서대로 새 행렬에 잇는다(값 불변)."""
        numbers = np.fromiter(
            (row[0] for row in rows), dtype=np.int64, count=len(rows)
        )
        for start in range(0, len(numbers), RESIDENT_ROW_BLOCK):
            block = numbers[start:start + RESIDENT_ROW_BLOCK]
            sink.append_units(source.gather(block))
