"""CitationRoleStore — 인용의 역할 사건 열.

이미 누운 인용 간선에 **나중에** 더할 수 있는 것은 하나, 그 인용이 대상 reflection의
결론을 전량 이어받는다는 역할 사건이다. 사건은 새 간선이 아니라서
인용의 두 끝·새긴 판·이웃을 바꾸지 않고, ``citation`` 표도 손대지 않는다 — 역할은
제 표(``citation_role_event``)에 ``(seq, citation_seq, role, at)`` 로 눕는다.

★**지우지 않는다**: 역할 사건은 이력으로 남는다(설계 «한때의 인수 사실은 사건
이력에 남긴다»). 인수가 지금 유효한가는 저장하지 않고 계산한다 — 그 판정은
:mod:`~lncontext.body.reflection_closure` 의 몫이고, 이 창구는 «무엇이 눕었나»만
답한다(판단 원장 ⊥ 파생 상태).

★**표가 없는 저장소에 따라붙은 연결**(상향 전의 저장소를 새 코드가 읽는 자리)에서는
읽기가 빈 답을 내되 오류 로그를 남긴다. 그 답은 지어낸 것이 아니다 — 표가 없으면
역할 사건도 하나도 없다. 쓰기는 그 자리에서 그대로 죽는다(설치가 선 저장소에만
쓴다).

★**커밋하지 않는다** — 트랜잭션 경계는 op의 몫이다.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from functools import partial
from typing import Any, Callable, List, Sequence, Tuple, TypeVar

from lncontext.body.schema import CITATION_ROLE_EVENT_TABLE
from lncontext.interface_text import CITATION_ROLE_TOKENS
from lncontext.store.sqlite_database import QUERY_ARGUMENT_CHUNK

logger = logging.getLogger(__name__)

_T = TypeVar("_T")


@dataclass(frozen=True)
class CitationLink:
    """인용 간선 한 줄의 좌표 — 역할 사건이 가리키는 ``citation.seq`` 를 함께 든다.

    :class:`~lncontext.body.citation_edge.CitationEdge` 는 순번을 안 나른다(위상만
    답하는 값이다). 역할 사건은 순번으로 인용을 가리키므로 그 순번을 실은 꼴이
    따로 선다.
    """

    seq: int
    from_no: int
    to_no: int
    target_ordinal: int


@dataclass(frozen=True)
class CitationRoleEvent:
    """역할 사건 한 줄 — 보관·복구가 옮기는 꼴 그대로."""

    seq: int
    citation_seq: int
    role: str
    at: float


class CitationRoleStore:
    """역할 사건 열의 창구 — 쓰기는 append 하나, 읽기는 좌표 조회뿐이다."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    # ------------------------------------------------------------------ 쓰기

    def append(self, citation_seq: int, role: str, at: float) -> int:
        """역할 사건 하나를 눕히고 그 순번을 준다.

        어휘 밖 역할은 저장 형태의 CHECK보다 먼저 여기서 raise 한다 — 그 값은
        사용자 입력이 아니라 배선 사고다(역할 값은 하나뿐이고 문이 고정해 넘긴다).
        """
        if role not in CITATION_ROLE_TOKENS:
            raise ValueError(
                f"citation role outside the vocabulary: {role!r} — "
                f"allowed: {CITATION_ROLE_TOKENS}"
            )
        cursor = self._connection.execute(
            f"INSERT INTO {CITATION_ROLE_EVENT_TABLE}"
            " (citation_seq, role, at) VALUES (?, ?, ?)",
            (citation_seq, role, at),
        )
        seq = cursor.lastrowid
        if seq is None:
            raise RuntimeError(
                f"the role event for citation {citation_seq} was not "
                "assigned a sequence number"
            )
        logger.debug(
            "citation role event — citation seq %d · role %s · seq %d",
            citation_seq,
            role,
            seq,
        )
        return int(seq)

    # ------------------------------------------------------------------ 읽기

    def citations_between(
        self, from_no: int, to_no: int
    ) -> Tuple[CitationLink, ...]:
        """*from_no* → *to_no* 인용 간선 전량(순번 순) — 순번을 실은 꼴로."""
        rows = self._connection.execute(
            "SELECT seq, from_no, to_no, target_ordinal FROM citation"
            " WHERE from_no = ? AND to_no = ? ORDER BY seq",
            (from_no, to_no),
        ).fetchall()
        return tuple(self._link(row) for row in rows)

    def has_role(self, citation_seq: int, role: str) -> bool:
        """그 인용에 그 역할 사건이 이미 누웠나 — 재호출의 무변경 판정 재료."""
        return self._guarded(
            lambda: self._connection.execute(
                f"SELECT 1 FROM {CITATION_ROLE_EVENT_TABLE}"
                " WHERE citation_seq = ? AND role = ? LIMIT 1",
                (citation_seq, role),
            ).fetchone()
            is not None,
            False,
        )

    def marked_citations_to(
        self, to_no: int, role: str
    ) -> Tuple[CitationLink, ...]:
        """*to_no* 를 가리키고 그 역할이 표시된 인용 전량 — 유효성은 안 본다."""
        return self._guarded(
            lambda: tuple(
                self._link(row)
                for row in self._connection.execute(
                    "SELECT DISTINCT c.seq, c.from_no, c.to_no,"
                    " c.target_ordinal FROM citation c"
                    f" JOIN {CITATION_ROLE_EVENT_TABLE} e"
                    " ON e.citation_seq = c.seq"
                    " WHERE c.to_no = ? AND e.role = ? ORDER BY c.seq",
                    (to_no, role),
                )
            ),
            (),
        )

    def marked_targets_from(self, from_no: int, role: str) -> Tuple[int, ...]:
        """*from_no* 가 그 역할로 가리키는 대상 번호들(중복 접고 번호순)."""
        return self._guarded(
            lambda: tuple(
                int(row[0])
                for row in self._connection.execute(
                    "SELECT DISTINCT c.to_no FROM citation c"
                    f" JOIN {CITATION_ROLE_EVENT_TABLE} e"
                    " ON e.citation_seq = c.seq"
                    " WHERE c.from_no = ? AND e.role = ? ORDER BY c.to_no",
                    (from_no, role),
                )
            ),
            (),
        )

    def events_of_citations(
        self, citation_seqs: Sequence[int]
    ) -> Tuple[CitationRoleEvent, ...]:
        """그 인용들에 누운 역할 사건 전량(순번 순)."""
        wanted = list(citation_seqs)
        if not wanted:
            return ()
        found: List[CitationRoleEvent] = []
        for start in range(0, len(wanted), QUERY_ARGUMENT_CHUNK):
            found.extend(
                self._guarded(
                    partial(
                        self._events_chunk,
                        tuple(wanted[start : start + QUERY_ARGUMENT_CHUNK]),
                    ),
                    (),
                )
            )
        return tuple(sorted(found, key=lambda one: one.seq))

    def latest_seq(self) -> int:
        """역할 사건 열의 마지막 순번 — 비면 0(워터마크의 좌표 하나)."""
        row = self._connection.execute(
            f"SELECT COALESCE(MAX(seq), 0) FROM {CITATION_ROLE_EVENT_TABLE}"
        ).fetchone()
        return 0 if row is None else int(row[0])

    # ------------------------------------------------------------------ 내부

    def _events_chunk(
        self, chunk: Tuple[int, ...]
    ) -> Tuple[CitationRoleEvent, ...]:
        marks = ", ".join("?" for _ in chunk)
        return tuple(
            CitationRoleEvent(
                seq=int(row[0]),
                citation_seq=int(row[1]),
                role=str(row[2]),
                at=float(row[3]),
            )
            for row in self._connection.execute(
                "SELECT seq, citation_seq, role, at FROM"
                f" {CITATION_ROLE_EVENT_TABLE}"
                f" WHERE citation_seq IN ({marks})",
                chunk,
            )
        )

    def _guarded(self, read: Callable[[], _T], empty: _T) -> _T:
        """표가 없는 저장소의 읽기 — 빈 답 + 오류 로그(모듈 도크)."""
        try:
            return read()
        except sqlite3.OperationalError as absent:
            if CITATION_ROLE_EVENT_TABLE not in str(absent):
                raise
            logger.error(
                "the %s table is not in this store yet (a connection that "
                "attached to a store from before the upgrade): no role "
                "event can exist there, so none is read · sqlite: %s",
                CITATION_ROLE_EVENT_TABLE,
                absent,
            )
            return empty

    @staticmethod
    def _link(row: Sequence[Any]) -> CitationLink:
        return CitationLink(
            seq=int(row[0]),
            from_no=int(row[1]),
            to_no=int(row[2]),
            target_ordinal=int(row[3]),
        )
