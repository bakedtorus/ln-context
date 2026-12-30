"""TreeStateTable — 파생 상태 표의 창구.

표 둘을 만진다: 항목마다 한 행인 상태 표와, 반영한 마지막 사건의 좌표 셋을 실은
워터마크 한 행이다. **저장 형태의 일부이지만 진실이 아니다** — 진실은 판 열·파생
간선·병립 간선·이행 사건 넷이고, 이 표는 그 넷에서 언제든 전량 재계산된다.

세 가지를 한다:

- **한 노드 되세우기**(:meth:`refresh_chains` 의 알맹이) — 그 노드의 현행 자식들과
  그 자식들의 표 행, 그리고 병립 간선이 답한 살아 있는 후계를 재료로 접기 술어를
  **한 번** 적용한다. 술어는 :func:`~lncontext.body.tree_fold.fold_node` 한 벌이라
  후위 훑기와 갈릴 수 없다.
- **사슬 되세우기**(:meth:`refresh_chains`) — 영향 노드에서 현재 부모 축을 따라
  루트까지 오르며 한 노드씩 다시 세운다. **«값이 안 바뀌었으니 멈춘다»는 조기
  종료를 두지 않는다**: 상태가 같아도 자식 매듭 수·증거 번호가
  바뀔 수 있고, 그 조기 종료 하나가 표를 조용히 낡게 만드는 유일한 길이다.
- **전량 재구축**(:meth:`rebuild`) — 후위 훑기를 프로젝트 루트에서 상한 없이 돌려
  그 결과로 표를 통째로 간다. 워터마크 불일치·표 부재·기동 대조 세 자리가 이 문을
  쓴다.

★**커밋하지 않는다** — 쓰기 폼 안에서 사건과 **같은 트랜잭션**에 서야 하므로
경계는 부르는 쪽(op·설치·게이트)의 몫이다. 폼이 실패해 되돌아
가면 표의 갱신도 함께 되돌아간다.

★**다중 라이터에서 직렬은 파일 잠금이 준다**: 폼이 ``BEGIN IMMEDIATE`` 로 서므로
표의 갱신도 그 잠금 뒤에 줄을 서고, 형제 프로세스가 눕힌 사건은 읽는 쪽의 다음
워터마크 대조에 곧바로 보인다(잠금 밖에서 도는 캐시가 아니다).
"""

from __future__ import annotations

import logging
import sqlite3
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from lncontext.body.projection import Projection
from lncontext.body.schema import (
    CITATION_ROLE_EVENT_TABLE,
    WORK_DISPOSITION_EVENT_TABLE,
    ROOT_ITEM_NO,
    TREE_STATE_TABLE,
    TREE_STATE_WATERMARK_TABLE,
)
from lncontext.body.tree_fold import FOLD_RULE_VERSION, fold_node, is_open_leaf
from lncontext.body.tree_state_row import TreeStateRow
from lncontext.body.tree_state_watermark import TreeStateWatermark
from lncontext.body.tree_status import SUPERSEDED
from lncontext.store.sqlite_database import QUERY_ARGUMENT_CHUNK

logger = logging.getLogger(__name__)

_ROW_COLUMNS = (
    "item_no, state, close_no, is_open_leaf, child_knot_count, successor_no,"
    " close_basis"
)
_WATERMARK_COLUMNS = (
    "only_row, birth, migration_seq, parallel_seq, citation_role_seq,"
    " fold_rule_version, work_disposition_seq"
)


class TreeStateTable:
    """상태 표 + 워터마크의 창구 — 접기 술어는 한 벌을 빌려 쓴다."""

    def __init__(
        self, connection: sqlite3.Connection, projection: Projection
    ) -> None:
        self._connection = connection
        self._projection = projection

    # ------------------------------------------------------------------ 조회

    def row_of(self, item_no: int) -> Optional[TreeStateRow]:
        """그 번호의 상태 행 — 삭제됐거나 없으면 ``None``."""
        row = self._connection.execute(
            f"SELECT {_ROW_COLUMNS} FROM {TREE_STATE_TABLE} WHERE item_no = ?",
            (item_no,),
        ).fetchone()
        return None if row is None else self._row(row)

    def rows_of(self, numbers: Sequence[int]) -> Dict[int, TreeStateRow]:
        """여러 번호의 행을 **한 번에** — 없는 번호는 빠진 채로 온다.

        너비 우선 열거가 노드마다 자식 전량의 행을 이 한 문으로 받는다.
        한 번호씩 묻는 문만 두면 폭이 넓은 노드에서 조회가 자식 수만큼
        늘어 «전체» 조회가 저장소 크기를 다시 타게 된다.

        묶음은 sqlite의 인자 상한 아래로 나눠 던진다 — 상한을 넘기면 그 자리에서
        죽고, 그 죽음은 «자식이 아주 많은 노드»에서만 나타나 조용하다.
        """
        found: Dict[int, TreeStateRow] = {}
        wanted = list(numbers)
        for start in range(0, len(wanted), QUERY_ARGUMENT_CHUNK):
            chunk = wanted[start : start + QUERY_ARGUMENT_CHUNK]
            marks = ", ".join("?" for _ in chunk)
            for record in self._connection.execute(
                f"SELECT {_ROW_COLUMNS} FROM {TREE_STATE_TABLE}"
                f" WHERE item_no IN ({marks})",
                tuple(chunk),
            ):
                row = self._row(record)
                found[row.item_no] = row
        return found

    def open_leaf_rows(self) -> Tuple[TreeStateRow, ...]:
        """열린 잎 전량 — 지도가 기점·갈래로 좁히기 **전**의 모집단.

        전수 걷기가 사라지는 자리다: 지도는 트리를 훑는 대신
        이 한 질의로 행을 받고, 기점 밖인지는 행마다 조상 축을 걸어 본다.
        """
        rows = self._connection.execute(
            f"SELECT {_ROW_COLUMNS} FROM {TREE_STATE_TABLE}"
            " WHERE is_open_leaf = 1 ORDER BY item_no"
        ).fetchall()
        return tuple(self._row(row) for row in rows)

    def count(self) -> int:
        """표가 든 행의 수 — 경계의 진술이 싣는 계수."""
        row = self._connection.execute(
            f"SELECT COUNT(*) FROM {TREE_STATE_TABLE}"
        ).fetchone()
        return 0 if row is None else int(row[0])

    def is_fallback(self) -> bool:
        """언제나 거짓 — 표로 답하고 있다는 뜻(:class:`TreeStateReading`)."""
        return False

    def watermark(self) -> Optional[TreeStateWatermark]:
        """반영한 좌표 셋 — 행 자체가 없으면 ``None``(옛 저장소의 상향 자리)."""
        row = self._connection.execute(
            "SELECT birth, migration_seq, parallel_seq, citation_role_seq,"
            " fold_rule_version, work_disposition_seq"
            f" FROM {TREE_STATE_WATERMARK_TABLE} WHERE only_row = 1"
        ).fetchone()
        if row is None:
            return None
        return TreeStateWatermark(
            birth=int(row[0]),
            migration_seq=int(row[1]),
            parallel_seq=int(row[2]),
            citation_role_seq=int(row[3]),
            fold_rule_version=int(row[4]),
            work_disposition_seq=int(row[5]),
        )

    def event_end(self) -> TreeStateWatermark:
        """사건 열 넷의 **현재 최댓값** + 지금 코드의 접기 규칙 판.

        넷 다 단조 발급(판 열의 ``birth`` 는 나노초 PK · 세 순번은
        ``AUTOINCREMENT``)이라 최댓값이 뒤로 가지 않는다. 빈 열은 0이다. 규칙의
        판은 사건이 아니라 이 코드의 상수다(:data:`~lncontext.body.tree_fold.
        FOLD_RULE_VERSION`).
        """
        row = self._connection.execute(
            "SELECT (SELECT COALESCE(MAX(birth), 0) FROM item_revision),"
            " (SELECT COALESCE(MAX(seq), 0) FROM derivation_migration),"
            " (SELECT COALESCE(MAX(seq), 0) FROM parallel),"
            " (SELECT COALESCE(MAX(seq), 0)"
            f" FROM {CITATION_ROLE_EVENT_TABLE}),"
            " (SELECT COALESCE(MAX(seq), 0)"
            f" FROM {WORK_DISPOSITION_EVENT_TABLE})"
        ).fetchone()
        return TreeStateWatermark(
            birth=int(row[0]),
            migration_seq=int(row[1]),
            parallel_seq=int(row[2]),
            citation_role_seq=int(row[3]),
            fold_rule_version=FOLD_RULE_VERSION,
            work_disposition_seq=int(row[4]),
        )

    def is_fresh(self) -> bool:
        """워터마크가 사건 열의 현재 끝과 같은가 — 표를 믿을 유일한 조건."""
        return self.watermark() == self.event_end()

    # ------------------------------------------------------------------ 쓰기

    def stamp(self) -> None:
        """워터마크를 사건 열 넷의 현재 최댓값과 규칙의 판으로 놓는다."""
        mark = self.event_end()
        self._connection.execute(
            f"INSERT OR REPLACE INTO {TREE_STATE_WATERMARK_TABLE}"
            f" ({_WATERMARK_COLUMNS}) VALUES (1, ?, ?, ?, ?, ?, ?)",
            (
                mark.birth,
                mark.migration_seq,
                mark.parallel_seq,
                mark.citation_role_seq,
                mark.fold_rule_version,
                mark.work_disposition_seq,
            ),
        )
        logger.debug(
            "derived state table watermark — %s", mark.coordinates()
        )

    def forget(self, item_no: int) -> None:
        """그 항목의 행을 지운다 — 삭제된 항목은 행을 갖지 않는다."""
        self._connection.execute(
            f"DELETE FROM {TREE_STATE_TABLE} WHERE item_no = ?", (item_no,)
        )
        logger.debug(
            "derived state table — dropped the row of node %d "
            "(deleted)",
            item_no,
        )

    def refresh_chains(self, affected: Iterable[int]) -> None:
        """영향 노드마다 루트까지 오르며 되세우고, 끝에 워터마크를 옮긴다.

        영향 노드가 하나도 없어도 워터마크는 옮긴다 — 수정처럼 구조를 안 바꾸는
        폼이 그 자리다(설계 «수정은 영향 노드가 없고 워터마크만
        옮긴다»). 안 옮기면 다음 읽기가 «표가 사건에 뒤졌다»로 전량 재구축을
        돌린다.

        ★**영향 노드는 결론 인수의 의존까지 넓어진다**: 영향 노드가
        어떤 reflection의 후속이면 그 reflection의 행도 같은 트랜잭션에서 다시
        선다 — 후속이 물러나거나 층이 바뀌면 인수의 유효성이 바뀌는데, 그
        reflection은 후속의 조상 사슬 위에 있지 않다.

        ★**옛 규칙의 표 위에 증분을 쌓지 않는다**: 워터마크의 규칙 판이 지금 코드의
        것과 다르면(옛 코드가 그 사이에 이 표를 고쳐 썼다) 사슬 몇 개만 다시 세운
        뒤 최신 표식을 찍는 것은 낡은 행을 «최신»으로 세탁하는 일이다. 그 자리에서는
        loud로 말하고 전량을 다시 세운다.
        """
        mark = self.watermark()
        if mark is None or mark.fold_rule_version != FOLD_RULE_VERSION:
            logger.error(
                "derived state table — the watermark %s was not written "
                "by fold rule version %d (an older process rewrote the "
                "table, or the row is absent): rebuilding in full instead "
                "of refreshing chains",
                None if mark is None else mark.coordinates(),
                FOLD_RULE_VERSION,
            )
            self.rebuild()
            return
        wanted: List[int] = []
        for node in affected:
            for one in (node, *self._projection.reflections_followed_up_by(node)):
                if one not in wanted:
                    wanted.append(one)
        for node in wanted:
            self._chain(node)
        self.stamp()

    def rebuild(self) -> int:
        """전량 재구축 — 루트에서 상한 없이 훑어 표를 통째로 갈고 세운 행 수를 준다.

        한 노드 계산과 이 전량 훑기는 **같은 술어**를 쓰므로(:func:`~lncontext.
        body.tree_fold.fold_node`) 둘의 결과가 갈리면 그것이 결함이다(설계
         마지막 문장) — 검증이 그 등가를 무작위 폼 열로 건다.
        """
        survey = self._projection.tree_survey(ROOT_ITEM_NO)
        self._connection.execute(f"DELETE FROM {TREE_STATE_TABLE}")
        payload = [
            (
                state.item_no,
                state.state,
                state.close_no,
                1 if state.is_open_leaf else 0,
                state.child_knot_count,
                state.successor_no,
                state.close_basis,
            )
            for state in survey.each()
        ]
        self._connection.executemany(
            f"INSERT INTO {TREE_STATE_TABLE} ({_ROW_COLUMNS})"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            payload,
        )
        self.stamp()
        logger.info(
            "derived state table rebuilt in full — %d nodes · %d "
            "anomalies",
            len(payload),
            len(survey.anomalies()),
        )
        return len(payload)

    # ------------------------------------------------------------------ 내부

    def _chain(self, node: int) -> None:
        """*node* 에서 현재 부모 축을 따라 루트까지 한 노드씩 되세운다.

        조기 종료가 없다(위 도크). 순환은 방문 집합이 끊고 loud error를 남긴다
        — 읽기도 쓰기도 서로의 성공을 가정하지 않는다.
        """
        seen: Set[int] = set()
        cursor: Optional[int] = node
        while cursor is not None:
            if cursor in seen:
                logger.error(
                    "structural violation — the ancestor chain of "
                    "node %d came back to itself (cycle): stopping "
                    "the rebuild here",
                    node,
                )
                return
            seen.add(cursor)
            self._recompute(cursor, set())
            cursor = self._projection.current_parent_of(cursor)

    def _recompute(self, node: int, computing: Set[int]) -> None:
        """노드 하나의 행을 지금의 접기 규칙 그대로 세운다.

        재료는 셋이다 — 파생 간선의 현재 부모 축에서 읽은 **현행 자식들**, 그
        자식들의 **표 행**, 병립 간선이 답한 **살아 있는 후계**. 삭제된 자식은
        재료가 아니고(묘비 없음), 물러난 자식을 뺀 것이 유효 가지다.

        자식 전량의 행을 **한 질의로** 받는다 — 한 번호씩 물으면
        폭이 넓은 노드에서 되세우기 한 번이 자식 수만큼의 조회가 되고, 그 노드가
        사슬에 끼어 있는 모든 폼이 그 값을 치른다.

        *computing* 은 자식 행이 없어 그 자리에서 자식을 먼저 세울 때의 순환
        방지다 — 정상 경로에서는 자식 행이 이미 서 있으므로 비어 있다.
        """
        if self._projection.current_of(node) is None:
            self.forget(node)
            logger.debug(
                "derived state table — node %d is not current, so "
                "it holds no row",
                node,
            )
            return
        children = self._projection.current_children_of(node)
        rows = self._child_rows(node, children, computing)
        live = tuple(child for child in children if child in rows)
        state_of = {child: rows[child].state for child in live}
        close_no_of: Dict[int, Optional[int]] = {
            child: rows[child].close_no for child in live
        }
        branches = tuple(
            child for child in live if state_of[child] != SUPERSEDED
        )
        successor = self._projection.successor_of(node)
        outcome = fold_node(
            node=node,
            branches=branches,
            # 물러난 node 아래 남은 근거 가지는 위반이 아니다.
            has_children=self._projection.has_children_beyond_kept(
                node, live, successor
            ),
            truncated=False,  # 표의 계산에는 잘림이 없다.
            successor=successor,
            self_close_basis=self._projection.close_basis_of(node),
            state_of=state_of,
            close_no_of=close_no_of,
            set_aside=self._projection.set_aside_among(branches, state_of),
        )
        self._write(
            TreeStateRow(
                item_no=node,
                state=outcome.state,
                close_no=outcome.close_no,
                is_open_leaf=is_open_leaf(outcome.state, branches, state_of),
                child_knot_count=sum(
                    1 for child in branches if rows[child].is_knot()
                ),
                successor_no=successor,
                close_basis=outcome.close_basis,
            )
        )

    def _child_rows(
        self, node: int, children: Sequence[int], computing: Set[int]
    ) -> Dict[int, TreeStateRow]:
        """자식들의 표 행 — **행이 있다 = 현행이다**(삭제는 행을 갖지 않는다).

        행이 빠진 자식은 삭제된 것이거나 표가 뒤진 것이다. 둘을 구별하려고 그
        자식들만 판 열에 되묻는다(정상 경로에서는 삭제된 자식뿐이라 조회가 거의
        늘지 않는다). 현행인데 행이 없으면 구조 위배라 loud로 말하고 그 자리에서
        세운다 — 조용히 «자식 없음»으로 접으면 부모가 열린 잎으로 위장된다.
        """
        rows = self.rows_of(children)
        for child in children:
            if child in rows:
                continue
            if self._projection.current_of(child) is None:
                continue  # 삭제됨 — 묘비 없음·유효가지는 «현행 자식»
            logger.error(
                "structural violation — node %d has a current child "
                "%d with no row in the derived state table: "
                "building it right here",
                node,
                child,
            )
            if child in computing:
                raise RuntimeError(
                    "the derived state table rebuild hit a cycle at "
                    f"node {child}: the current-parent axis is not "
                    "a tree"
                )
            self._recompute(child, computing | {child})
            found = self.row_of(child)
            if found is None:
                raise RuntimeError(
                    f"the state row of node {child} could not be "
                    "built: the rebuild cannot read back its own "
                    "result (check the schema)"
                )
            rows[child] = found
        return rows

    def _write(self, row: TreeStateRow) -> None:
        self._connection.execute(
            f"INSERT OR REPLACE INTO {TREE_STATE_TABLE} ({_ROW_COLUMNS})"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                row.item_no,
                row.state,
                row.close_no,
                1 if row.is_open_leaf else 0,
                row.child_knot_count,
                row.successor_no,
                row.close_basis,
            ),
        )
        logger.debug(
            "derived state table — node %d: %s · evidence %r · basis %r · "
            "open leaf %s · child verdict nodes %d · successor %r",
            row.item_no,
            row.state,
            row.close_no,
            row.close_basis,
            row.is_open_leaf,
            row.child_knot_count,
            row.successor_no,
        )

    @staticmethod
    def _row(record: Sequence[Any]) -> TreeStateRow:
        return TreeStateRow(
            item_no=int(record[0]),
            state=str(record[1]),
            close_no=None if record[2] is None else int(record[2]),
            is_open_leaf=bool(record[3]),
            child_knot_count=int(record[4]),
            successor_no=None if record[5] is None else int(record[5]),
            close_basis=None if record[6] is None else str(record[6]),
        )

    def each(self) -> Tuple[TreeStateRow, ...]:
        """표 전량 — 번호순. 검증(전량 등가 대조)이 읽는 자리다.

        조회 표면은 이 문을 쓰지 않는다(그 자리는 «필요한 행만»이다) — 표 전량을
        뜨는 것은 표 자신을 검사할 때뿐이라, 문을 좁게 두면 그 규율이 흐려진다.
        """
        rows: List[TreeStateRow] = [
            self._row(record)
            for record in self._connection.execute(
                f"SELECT {_ROW_COLUMNS} FROM {TREE_STATE_TABLE}"
                " ORDER BY item_no"
            )
        ]
        return tuple(rows)
