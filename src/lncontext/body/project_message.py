"""project_message — 프로젝트 사이 메시지의 보낸 함 표.

메시지는 node가 아니다 — 소통이지 결정이 아니므로 트리와 대면에 들지 않는다. 보낸 프로젝트가 자기
저장소의 이 표에 쓰고, 받는 프로젝트는 읽기 전용으로 상대의 이 표를 읽어 간다. 그래서 한
대화 줄기는 두 저장소에 나뉘어 있고, 두 표의 행을 답 좌표(``reply_to_seq``)로 이어 보인다.

한 행의 칸은 이렇다. ``thread_id``(uuid4 hex) · ``partner_store_id``(상대 저장소) · ``seq``(그 대화 안 이
저장소의 차례, 1부터) · ``reply_to_seq``(답하는 상대 차례, 상대의 줄이 아직 없으면 NULL) · ``author_text`` ·
``caller_key`` · ``sent_at`` · ``body_text``. 행은 지우지 않는다.

★**답하지 않은 대화는 계산한다**: 상대의 마지막 차례가 자기 쪽 마지막 ``reply_to_seq`` 보다 큰
대화다. 저장하지 않는다 — :func:`unanswered` 가 두 쪽 행에서 답한다.

★**표가 없는 저장소**(이 표가 서기 전의 판이 만든 저장소를 읽기 전용으로 연 자리)에서는 읽기가 빈 답을 내고
info 줄을 남긴다. 표가 없으면 그 저장소는 메시지를 쓴 적이 없다 — 지어낸 답이 아니다. 쓰기는 그 자리에서 죽는다.

★**좌표 읽기**: 도착을 관측하는 쪽의 읽기는 둘이다 — :meth:`ProjectMessageStore.coordinates_after`
(커서 뒤 줄의 좌표)와 :meth:`ProjectMessageStore.last_orders_to` (상대마다 마지막 ``order_no``, 기준 잡기의 값)이고,
받는 쪽 자기 표에서는 :meth:`ProjectMessageStore.callers_of` 가 답장의 원래 줄을 쓴 호출자를 읽는다.
셋 다 본문을 읽지 않는다.

★**저장소의 차례 열**: ``order_no`` 는 이 저장소의 보낸 함 줄 전체에 커밋 차례로 매긴 번호다
(INTEGER PRIMARY KEY — 단일 쓰기 길이고 줄을 지우지 않으므로 커밋 차례대로 는다). ``sent_at`` 은 보낸 쪽 벽시계이고
``seq`` 는 대화마다의 차례라 그 자리를 못 한다. :meth:`ProjectMessageStore.coordinates_after` 는 상대마다의 커서
뒤 줄만 그 차례로, 본문 없이 상한 개수까지 읽는다. 이 열이 서기 전의 표는 설치의 상향이 rowid 차례로 옮긴다
(:func:`lncontext.body.project_message_order_upgrade.upgrade_project_message_order`).

★**읽음 표시**: 표 ``project_message_read`` 는 (상대 store_id, 대화)마다 이 저장소가 읽은 상대의 마지막
차례 ``read_seq`` 를 든다. 읽기 문이 상대 줄을 돌려주면 :meth:`ProjectMessageStore.mark_read` 가 그 값을 올리고 내리지
않는다. 읽은 자리는 :meth:`ProjectMessageStore.read_marks` 가 답한다.

★**커밋하지 않는다** — 트랜잭션 경계는 op의 몫이다.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

PROJECT_MESSAGE_TABLE = "project_message"
PROJECT_MESSAGE_DDL = """
CREATE TABLE IF NOT EXISTS project_message (
    order_no INTEGER PRIMARY KEY,
    thread_id TEXT NOT NULL CHECK (length(thread_id) = 32),
    partner_store_id TEXT NOT NULL CHECK (length(partner_store_id) > 0),
    seq INTEGER NOT NULL CHECK (seq >= 1),
    reply_to_seq INTEGER CHECK (reply_to_seq IS NULL OR reply_to_seq >= 1),
    author_text TEXT,
    caller_key TEXT,
    sent_at REAL NOT NULL,
    body_text TEXT NOT NULL CHECK (length(body_text) > 0),
    UNIQUE (thread_id, seq)
);
CREATE INDEX IF NOT EXISTS project_message_by_partner
    ON project_message (partner_store_id, thread_id);
"""

PROJECT_MESSAGE_READ_TABLE = "project_message_read"
PROJECT_MESSAGE_READ_DDL = """
CREATE TABLE IF NOT EXISTS project_message_read (
    partner_store_id TEXT NOT NULL CHECK (length(partner_store_id) > 0),
    thread_id TEXT NOT NULL CHECK (length(thread_id) = 32),
    read_seq INTEGER NOT NULL CHECK (read_seq >= 1),
    PRIMARY KEY (partner_store_id, thread_id)
);
"""

_COLUMNS = "thread_id, partner_store_id, seq, reply_to_seq, author_text, caller_key, sent_at, body_text"


@dataclass(frozen=True)
class OutboxCoordinate:
    """보낸 함 한 줄의 좌표 — 저장소의 차례와 대화의 차례, 본문 없이."""

    partner_store_id: str
    order_no: int
    thread_id: str
    seq: int
    reply_to_seq: Optional[int]
    caller_key: Optional[str]
    # The sender's clock, carried for the receiver's ledger (it orders and dates its rows); not an order.
    sent_at: float


@dataclass(frozen=True)
class MessageRow:
    """보낸 함 한 줄."""

    thread_id: str
    partner_store_id: str
    seq: int
    reply_to_seq: Optional[int]
    author_text: Optional[str]
    caller_key: Optional[str]
    sent_at: float
    body_text: str


@dataclass(frozen=True)
class ThreadState:
    """대화 하나의 두 쪽 마지막 차례 — 답하지 않았는가는 여기서 계산한다."""

    thread_id: str
    own_last_seq: int
    own_last_reply_to_seq: int
    partner_last_seq: int

    @property
    def unanswered(self) -> bool:
        """상대의 마지막 차례가 자기 쪽 마지막 답 좌표보다 크다."""
        return self.partner_last_seq > self.own_last_reply_to_seq


class ProjectMessageStore:
    """한 저장소 연결 위의 보낸 함 — 읽기와, 열린 쓰기 트랜잭션 안의 쓰기 하나."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def rows_to(self, partner_store_id: str, thread_id: Optional[str] = None) -> Tuple[MessageRow, ...]:
        """*partner_store_id* 앞으로 쓴 줄들 — *thread_id* 가 있으면 그 대화만, 시각과 차례 순."""
        if not self._has_table():
            return ()
        if thread_id is None:
            rows = self._connection.execute(
                f"SELECT {_COLUMNS} FROM {PROJECT_MESSAGE_TABLE} WHERE partner_store_id = ? ORDER BY sent_at, seq",
                (partner_store_id,),
            ).fetchall()
        else:
            rows = self._connection.execute(
                f"SELECT {_COLUMNS} FROM {PROJECT_MESSAGE_TABLE} WHERE partner_store_id = ? AND thread_id = ?"
                " ORDER BY sent_at, seq",
                (partner_store_id, thread_id),
            ).fetchall()
        return tuple(_row(row) for row in rows)

    def coordinates_after(self, cursors: Mapping[str, int], limit: int) -> Tuple[OutboxCoordinate, ...]:
        """*cursors* (상대 store_id → 그 상대 앞으로 이미 넘긴 마지막 ``order_no``) 뒤의 줄 — 차례대로, 본문 없이,
        *limit* 개까지. 커서에 없는 상대의 줄은 읽지 않는다."""
        if limit < 1:
            raise ValueError(f"limit {limit} is not a positive count")
        if not cursors or not self._has_table():
            return ()
        partners = sorted(cursors)
        clause = " OR ".join("(partner_store_id = ? AND order_no > ?)" for _ in partners)
        values: List[object] = []
        for partner in partners:
            values += [partner, int(cursors[partner])]
        rows = self._connection.execute(
            f"SELECT partner_store_id, order_no, thread_id, seq, reply_to_seq, caller_key, sent_at"
            f" FROM {PROJECT_MESSAGE_TABLE}"
            f" WHERE {clause} ORDER BY order_no LIMIT ?",
            (*values, limit),
        ).fetchall()
        return tuple(
            OutboxCoordinate(str(row[0]), int(row[1]), str(row[2]), int(row[3]),  # type: ignore[call-overload]
                             None if row[4] is None else int(row[4]),  # type: ignore[call-overload]
                             None if row[5] is None else str(row[5]), float(row[6]))  # type: ignore[arg-type]
            for row in rows
        )

    def last_orders_to(self, partners: Iterable[str]) -> Dict[str, int]:
        """상대마다 그 앞으로 쓴 마지막 ``order_no`` — 쓴 줄이 없는 상대는 0(설계의 기준 잡기)."""
        wanted = sorted(set(partners))
        if not wanted or not self._has_table():
            return {partner: 0 for partner in wanted}
        marks = ", ".join("?" for _ in wanted)
        found = {str(row[0]): int(row[1]) for row in self._connection.execute(  # type: ignore[call-overload]
            f"SELECT partner_store_id, MAX(order_no) FROM {PROJECT_MESSAGE_TABLE}"
            f" WHERE partner_store_id IN ({marks}) GROUP BY partner_store_id", wanted)}
        return {partner: found.get(partner, 0) for partner in wanted}

    def callers_of(self, keys: Iterable[Tuple[str, int]]) -> Dict[Tuple[str, int], Optional[str]]:
        """(thread_id, seq)마다 그 줄을 쓴 호출의 ``caller_key`` — 줄이 없으면 답에 없고, 귀속되지 않은 줄은 None
        (답장이 오면 물어본 세션을 찾는 자리). 본문을 읽지 않는다."""
        wanted = sorted({(str(thread), int(seq)) for thread, seq in keys})
        if not wanted or not self._has_table():
            return {}
        clause = " OR ".join("(thread_id = ? AND seq = ?)" for _ in wanted)
        values: List[object] = []
        for thread, seq in wanted:
            values += [thread, seq]
        rows = self._connection.execute(
            f"SELECT thread_id, seq, caller_key FROM {PROJECT_MESSAGE_TABLE} WHERE {clause}", values).fetchall()
        return {(str(row[0]), int(row[1])): None if row[2] is None else str(row[2])  # type: ignore[call-overload]
                for row in rows}

    def mark_read(self, partner_store_id: str, thread_id: str, seq: int) -> int:
        """그 대화에서 읽은 상대의 마지막 차례를 *seq* 까지 올린다 — 내리지 않는다. 답은 지금의 ``read_seq``.
        열린 쓰기 트랜잭션 안에서만 부른다."""
        self._connection.execute(
            f"INSERT INTO {PROJECT_MESSAGE_READ_TABLE} (partner_store_id, thread_id, read_seq) VALUES (?, ?, ?)"
            " ON CONFLICT (partner_store_id, thread_id) DO UPDATE SET read_seq = MAX(read_seq, excluded.read_seq)",
            (partner_store_id, thread_id, int(seq)))
        row = self._connection.execute(
            f"SELECT read_seq FROM {PROJECT_MESSAGE_READ_TABLE} WHERE partner_store_id = ? AND thread_id = ?",
            (partner_store_id, thread_id)).fetchone()
        return int(row[0])

    def read_marks(self, keys: Iterable[Tuple[str, str]]) -> Dict[Tuple[str, str], int]:
        """(상대 store_id, thread_id)마다 읽은 상대의 마지막 차례 — 읽은 적이 없으면 답에 없다.
        표가 없는 저장소(이 표가 서기 전의 판)는 아무것도 읽지 않은 저장소다."""
        wanted = sorted({(str(partner), str(thread)) for partner, thread in keys})
        if not wanted:
            return {}
        if self._connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                                    (PROJECT_MESSAGE_READ_TABLE,)).fetchone() is None:
            logger.info("project message — this store has no %s table; it has read no message",
                        PROJECT_MESSAGE_READ_TABLE)
            return {}
        clause = " OR ".join("(partner_store_id = ? AND thread_id = ?)" for _ in wanted)
        values: List[object] = []
        for partner, thread in wanted:
            values += [partner, thread]
        rows = self._connection.execute(
            f"SELECT partner_store_id, thread_id, read_seq FROM {PROJECT_MESSAGE_READ_TABLE} WHERE {clause}",
            values).fetchall()
        return {(str(row[0]), str(row[1])): int(row[2]) for row in rows}  # type: ignore[call-overload]

    def rows_of_thread(self, thread_id: str) -> Tuple[MessageRow, ...]:
        """*thread_id* 대화에서 이 저장소가 쓴 줄 전부 — 상대가 누구든."""
        if not self._has_table():
            return ()
        rows = self._connection.execute(
            f"SELECT {_COLUMNS} FROM {PROJECT_MESSAGE_TABLE} WHERE thread_id = ? ORDER BY seq", (thread_id,)
        ).fetchall()
        return tuple(_row(row) for row in rows)

    def append(
        self,
        thread_id: str,
        partner_store_id: str,
        seq: int,
        reply_to_seq: Optional[int],
        author_text: Optional[str],
        caller_key: Optional[str],
        sent_at: float,
        body_text: str,
    ) -> MessageRow:
        """한 줄을 눕힌다 — 열린 쓰기 트랜잭션 안에서만 부른다(커밋하지 않는다)."""
        self._connection.execute(
            f"INSERT INTO {PROJECT_MESSAGE_TABLE} ({_COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (thread_id, partner_store_id, seq, reply_to_seq, author_text, caller_key, sent_at, body_text),
        )
        return MessageRow(thread_id, partner_store_id, seq, reply_to_seq, author_text, caller_key, sent_at, body_text)

    def _has_table(self) -> bool:
        row = self._connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (PROJECT_MESSAGE_TABLE,)
        ).fetchone()
        if row is None:
            logger.info("project message — this store has no %s table; it has sent no message",
                        PROJECT_MESSAGE_TABLE)
            return False
        return True


def thread_states(own: Iterable[MessageRow], partner: Iterable[MessageRow]) -> Dict[str, ThreadState]:
    """두 쪽 줄에서 대화마다의 마지막 차례 — *own* 은 자기 줄, *partner* 는 상대가 자기 앞으로 쓴 줄."""
    own_seq: Dict[str, int] = {}
    own_reply: Dict[str, int] = {}
    partner_seq: Dict[str, int] = {}
    for row in own:
        own_seq[row.thread_id] = max(own_seq.get(row.thread_id, 0), row.seq)
        own_reply[row.thread_id] = max(own_reply.get(row.thread_id, 0), row.reply_to_seq or 0)
    for row in partner:
        partner_seq[row.thread_id] = max(partner_seq.get(row.thread_id, 0), row.seq)
    threads = {*own_seq, *partner_seq}
    return {
        thread: ThreadState(thread, own_seq.get(thread, 0), own_reply.get(thread, 0), partner_seq.get(thread, 0))
        for thread in threads
    }


def unanswered(own: Sequence[MessageRow], partner: Sequence[MessageRow]) -> List[str]:
    """답하지 않은 대화의 thread_id — 상대의 마지막 차례가 자기 쪽 마지막 답 좌표보다 큰 대화."""
    return sorted(thread for thread, state in thread_states(own, partner).items() if state.unanswered)


def _row(row: Sequence[object]) -> MessageRow:
    reply = row[3]
    return MessageRow(
        thread_id=str(row[0]),
        partner_store_id=str(row[1]),
        seq=int(row[2]),  # type: ignore[call-overload]
        reply_to_seq=None if reply is None else int(reply),  # type: ignore[call-overload]
        author_text=None if row[4] is None else str(row[4]),
        caller_key=None if row[5] is None else str(row[5]),
        sent_at=float(row[6]),  # type: ignore[arg-type]
        body_text=str(row[7]),
    )


__all__ = [
    "MessageRow",
    "OutboxCoordinate",
    "PROJECT_MESSAGE_DDL",
    "PROJECT_MESSAGE_READ_DDL",
    "PROJECT_MESSAGE_READ_TABLE",
    "PROJECT_MESSAGE_TABLE",
    "ProjectMessageStore",
    "ThreadState",
    "thread_states",
    "unanswered",
]
