"""WorkLedgerStore — 일의 판단 원장 넷의 창구.

원장은 넷이다: 덮임 신고(작업 축 node가 자기 현재 부모를 다 덮었다 ⊥ 덮었고 남은 것은
형제들이 진다) · 처분(legacy 닫기 ⊥ 이어받기) · 우선순위(now ⊥ normal ⊥ later) · 먼저
할 것(waiting은 first가 끝난 뒤에 한다 — 건다 ⊥ 푼다). 모두
:mod:`~lncontext.body.citation_role_store` 처럼 **지우지 않는 사건 열**이고, 이 창구는
«무엇이 눕었나»만 답한다. 지금 값(덮임·대기·끝남·막힘·차례)은
:mod:`~lncontext.body.work_computation` 이 계산한다(판단 원장 ⊥ 파생 상태).

★**검증은 여기 없다** — 관계 조건(부모·형제·순환·처분 조건)은 다른 표를 읽어야 해서
:mod:`~lncontext.body.work_ledger_validation` 이 진다. 이 창구는 어휘와 짝(범위 ⇔ 남은
형제 목록 · 처분 ⇔ 사유·후계)만 형태의 CHECK보다 먼저 raise 한다 — 그 값은 사용자 입력이
아니라 검증을 건너뛴 배선 사고다.

★**표가 없는 저장소에 따라붙은 연결**(상향 전의 저장소를 새 코드가 읽는 자리)에서는
읽기가 빈 답을 내고 표마다 오류 줄을 한 번 남긴다. 그 답은 지어낸 것이 아니다 — 표가
없으면 사건도 하나도 없다. 쓰기는 그 자리에서 그대로 죽는다.

★**커밋하지 않는다** — 트랜잭션 경계는 op의 몫이다.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass
from typing import Any, Callable, Optional, Sequence, Set, Tuple, TypeVar

from lncontext.body.schema import (
    COVERAGE_CLAIM_EVENT_TABLE,
    WORK_DEFERRAL_EVENT_TABLE,
    WORK_DISPOSITION_EVENT_TABLE,
    WORK_PRIORITY_EVENT_TABLE,
)
from lncontext.interface_text import (
    COVERAGE_SCOPE_FULL,
    COVERAGE_SCOPE_TOKENS,
    DEFERRAL_ACTION_TOKENS,
    PRIORITY_TOKENS,
    WORK_DISPOSITION_LEGACY,
    WORK_DISPOSITION_TAKEOVER,
    WORK_DISPOSITION_TOKENS,
)

logger = logging.getLogger(__name__)

_T = TypeVar("_T")


@dataclass(frozen=True)
class CoverageClaim:
    """덮임 신고 한 줄 — *claimant_no* 가 자기 현재 부모 *covered_no* 를 덮었다."""

    seq: int
    covered_no: int
    claimant_no: int
    scope_tag: str
    remaining_nos: Tuple[int, ...]
    at: float


@dataclass(frozen=True)
class WorkDisposition:
    """처분 한 줄 — legacy(사유) ⊥ takeover(후계). 한 node에 하나만 선다."""

    seq: int
    node_no: int
    disposition_tag: str
    reason_text: Optional[str]
    successor_no: Optional[int]
    at: float


@dataclass(frozen=True)
class PriorityEvent:
    """우선순위 한 줄 — node 하나에 거는 값."""

    seq: int
    node_no: int
    priority_tag: str
    at: float


@dataclass(frozen=True)
class DeferralEvent:
    """먼저 할 것 한 줄 — *waiting_no* 는 *first_no* 가 끝난 뒤에 한다(add ⊥ remove)."""

    seq: int
    waiting_no: int
    first_no: int
    action_tag: str
    at: float


@dataclass(frozen=True)
class WorkLedgerRows:
    """원장 넷의 전량 — 계산이 한 읽기 트랜잭션에서 받는 재료(순번 순)."""

    coverage_claims: Tuple[CoverageClaim, ...] = ()
    dispositions: Tuple[WorkDisposition, ...] = ()
    priorities: Tuple[PriorityEvent, ...] = ()
    deferrals: Tuple[DeferralEvent, ...] = ()


class WorkLedgerStore:
    """원장 넷의 창구 — 쓰기는 append 넷, 읽기는 전량과 좌표 조회뿐이다."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection
        # 표가 없다는 오류 줄은 표마다 한 번(모듈 도크).
        self._reported_absent: Set[str] = set()

    # ------------------------------------------------------------------ 쓰기

    def append_coverage_claim(
        self,
        covered_no: int,
        claimant_no: int,
        scope_tag: str,
        remaining_nos: Sequence[int],
        at: float,
    ) -> int:
        """덮임 신고 하나를 눕히고 그 순번을 준다."""
        _require(scope_tag, COVERAGE_SCOPE_TOKENS, "coverage scope")
        remaining = tuple(int(one) for one in remaining_nos)
        if (scope_tag == COVERAGE_SCOPE_FULL) != (not remaining):
            raise ValueError(
                f"coverage scope {scope_tag!r} does not match the remaining "
                f"siblings {remaining}: full carries none, partial carries "
                "at least one — validation was bypassed"
            )
        seq = self._insert(
            f"INSERT INTO {COVERAGE_CLAIM_EVENT_TABLE}"
            " (covered_no, claimant_no, scope_tag, remaining_nos, at)"
            " VALUES (?, ?, ?, ?, ?)",
            (covered_no, claimant_no, scope_tag, json.dumps(list(remaining)), at),
        )
        logger.debug(
            "coverage claim — %d covers %d (%s · remaining %s) · seq %d",
            claimant_no,
            covered_no,
            scope_tag,
            remaining,
            seq,
        )
        return seq

    def append_disposition(
        self,
        node_no: int,
        disposition_tag: str,
        reason_text: Optional[str],
        successor_no: Optional[int],
        at: float,
    ) -> int:
        """처분 하나를 눕히고 그 순번을 준다 — 같은 node·같은 후계의 둘째는 UNIQUE가 막는다."""
        _require(disposition_tag, WORK_DISPOSITION_TOKENS, "work disposition")
        if disposition_tag == WORK_DISPOSITION_LEGACY and (
            not reason_text or successor_no is not None
        ):
            raise ValueError(
                "a legacy disposition carries a reason and no successor — "
                "validation was bypassed"
            )
        if disposition_tag == WORK_DISPOSITION_TAKEOVER and successor_no is None:
            raise ValueError(
                "a takeover disposition carries its successor — validation "
                "was bypassed"
            )
        seq = self._insert(
            f"INSERT INTO {WORK_DISPOSITION_EVENT_TABLE}"
            " (node_no, disposition_tag, reason_text, successor_no, at)"
            " VALUES (?, ?, ?, ?, ?)",
            (node_no, disposition_tag, reason_text, successor_no, at),
        )
        logger.debug(
            "work disposition — node %d · %s · successor %s · seq %d",
            node_no,
            disposition_tag,
            successor_no,
            seq,
        )
        return seq

    def append_priority(self, node_no: int, priority_tag: str, at: float) -> int:
        """우선순위 하나를 눕히고 그 순번을 준다."""
        _require(priority_tag, PRIORITY_TOKENS, "priority")
        seq = self._insert(
            f"INSERT INTO {WORK_PRIORITY_EVENT_TABLE}"
            " (node_no, priority_tag, at) VALUES (?, ?, ?)",
            (node_no, priority_tag, at),
        )
        logger.debug(
            "priority — node %d · %s · seq %d", node_no, priority_tag, seq
        )
        return seq

    def append_deferral(
        self, waiting_no: int, first_no: int, action_tag: str, at: float
    ) -> int:
        """먼저 할 것 하나를 눕히고 그 순번을 준다."""
        _require(action_tag, DEFERRAL_ACTION_TOKENS, "deferral action")
        seq = self._insert(
            f"INSERT INTO {WORK_DEFERRAL_EVENT_TABLE}"
            " (waiting_no, first_no, action_tag, at) VALUES (?, ?, ?, ?)",
            (waiting_no, first_no, action_tag, at),
        )
        logger.debug(
            "deferral — %d after %d · %s · seq %d",
            waiting_no,
            first_no,
            action_tag,
            seq,
        )
        return seq

    # ------------------------------------------------------------------ 읽기

    def rows(self) -> WorkLedgerRows:
        """원장 넷의 전량(순번 순) — 부르는 쪽이 한 읽기 트랜잭션 안에서 부른다."""
        return WorkLedgerRows(
            coverage_claims=self.coverage_claims(),
            dispositions=self.dispositions(),
            priorities=self.priorities(),
            deferrals=self.deferrals(),
        )

    def coverage_claims(self) -> Tuple[CoverageClaim, ...]:
        return self._guarded(
            COVERAGE_CLAIM_EVENT_TABLE,
            lambda: tuple(
                CoverageClaim(
                    seq=int(row[0]),
                    covered_no=int(row[1]),
                    claimant_no=int(row[2]),
                    scope_tag=str(row[3]),
                    remaining_nos=tuple(int(one) for one in json.loads(row[4])),
                    at=float(row[5]),
                )
                for row in self._connection.execute(
                    "SELECT seq, covered_no, claimant_no, scope_tag,"
                    f" remaining_nos, at FROM {COVERAGE_CLAIM_EVENT_TABLE}"
                    " ORDER BY seq"
                )
            ),
            (),
        )

    def dispositions(self) -> Tuple[WorkDisposition, ...]:
        return self._guarded(
            WORK_DISPOSITION_EVENT_TABLE,
            lambda: tuple(
                self._disposition(row)
                for row in self._connection.execute(
                    "SELECT seq, node_no, disposition_tag, reason_text,"
                    f" successor_no, at FROM {WORK_DISPOSITION_EVENT_TABLE}"
                    " ORDER BY seq"
                )
            ),
            (),
        )

    def priorities(self) -> Tuple[PriorityEvent, ...]:
        return self._guarded(
            WORK_PRIORITY_EVENT_TABLE,
            lambda: tuple(
                PriorityEvent(
                    seq=int(row[0]),
                    node_no=int(row[1]),
                    priority_tag=str(row[2]),
                    at=float(row[3]),
                )
                for row in self._connection.execute(
                    "SELECT seq, node_no, priority_tag, at FROM"
                    f" {WORK_PRIORITY_EVENT_TABLE} ORDER BY seq"
                )
            ),
            (),
        )

    def deferrals(self) -> Tuple[DeferralEvent, ...]:
        return self._guarded(
            WORK_DEFERRAL_EVENT_TABLE,
            lambda: tuple(
                DeferralEvent(
                    seq=int(row[0]),
                    waiting_no=int(row[1]),
                    first_no=int(row[2]),
                    action_tag=str(row[3]),
                    at=float(row[4]),
                )
                for row in self._connection.execute(
                    "SELECT seq, waiting_no, first_no, action_tag, at FROM"
                    f" {WORK_DEFERRAL_EVENT_TABLE} ORDER BY seq"
                )
            ),
            (),
        )

    def disposition_of(self, node_no: int) -> Optional[WorkDisposition]:
        """작업 축 node에 선 처분 하나 — 없으면 ``None``. 접기의 자기 닫힘 재료다.

        작업 축 node의 처분은 쓰기 판정이 하나로 지킨다. generation은 후계 여럿이 이어받을
        수 있으므로 :meth:`dispositions_of` 로 읽는다 — 여기서는 첫 것이다.
        """
        found = self.dispositions_of(node_no)
        return found[0] if found else None

    def dispositions_of(self, node_no: int) -> Tuple[WorkDisposition, ...]:
        """그 node에 선 처분 전부(seq순) — generation의 이어받기 여럿을 함께 준다."""
        return self._guarded(
            WORK_DISPOSITION_EVENT_TABLE,
            lambda: tuple(
                self._disposition(row)
                for row in self._connection.execute(
                    "SELECT seq, node_no, disposition_tag, reason_text,"
                    f" successor_no, at FROM {WORK_DISPOSITION_EVENT_TABLE}"
                    " WHERE node_no = ? ORDER BY seq",
                    (node_no,),
                )
            ),
            (),
        )

    def priority_tag_of(self, node_no: int) -> Optional[str]:
        """그 node 자신에 건 마지막 우선순위 — 없으면 ``None``. 조상의 값은 보지 않는다."""
        found = self._guarded(
            WORK_PRIORITY_EVENT_TABLE,
            lambda: self._connection.execute(
                f"SELECT priority_tag FROM {WORK_PRIORITY_EVENT_TABLE}"
                " WHERE node_no = ? ORDER BY seq DESC LIMIT 1",
                (node_no,),
            ).fetchone(),
            None,
        )
        return None if found is None else str(found[0])

    def disposition_tag_of(self, node_no: int) -> Optional[str]:
        """그 node의 처분 낱말 — :class:`~lncontext.body.reflection_closure.
        DispositionLookup` 의 꼴이다."""
        found = self.disposition_of(node_no)
        return None if found is None else found.disposition_tag

    # ------------------------------------------------------------------ 내부

    def _insert(self, sql: str, values: Sequence[Any]) -> int:
        seq = self._connection.execute(sql, tuple(values)).lastrowid
        if seq is None:
            raise RuntimeError(f"no sequence number was assigned by {sql!r}")
        return int(seq)

    def _guarded(self, table: str, read: Callable[[], _T], empty: _T) -> _T:
        """표가 없는 저장소의 읽기 — 빈 답 + 표마다 한 번의 오류 줄(모듈 도크)."""
        try:
            return read()
        except sqlite3.OperationalError as absent:
            if table not in str(absent):
                raise
            if table not in self._reported_absent:
                self._reported_absent.add(table)
                logger.error(
                    "the %s table is not in this store yet (a connection "
                    "that attached to a store from before the upgrade): no "
                    "event can exist there, so none is read · sqlite: %s",
                    table,
                    absent,
                )
            return empty

    @staticmethod
    def _disposition(row: Sequence[Any]) -> WorkDisposition:
        return WorkDisposition(
            seq=int(row[0]),
            node_no=int(row[1]),
            disposition_tag=str(row[2]),
            reason_text=None if row[3] is None else str(row[3]),
            successor_no=None if row[4] is None else int(row[4]),
            at=float(row[5]),
        )


def _require(word: str, vocabulary: Sequence[str], what: str) -> None:
    if word not in vocabulary:
        raise ValueError(
            f"{what} outside the vocabulary: {word!r} — allowed: "
            f"{tuple(vocabulary)}"
        )
