"""옛 확정의 related 답 인용을 related_link로 가르는 규칙.

옛 코드의 확정은 대면의 related 답을 근거 인용과 같은 ``citation`` 행으로 눕혔고, 쓰는 이가
``cited_nos`` 에 직접 넣었는지는 남기지 않았다. 새 코드의 확정은 확정 사건 페이로드에 그
``cited_nos`` 를 싣는다(:data:`EXPLICIT_CITATIONS_KEY`). 그래서 그 칸이 **없는** 확정이 옛 코드의
확정이고, 이 모듈은 그런 확정이 남긴 인용 가운데 그 초안이 대상에 related로 답한 행을 고른다.

규칙(사용자가 골랐다 — «related로만 옮김»):

- 옛 확정의 인용 행이고 그 초안이 대상에 related로 답했으면 **옮긴다**(``moved``) —
  ``citation`` 에서 빠지고 ``related_link`` 에 선다.
- 그 행에 인용 역할 사건(결론 인수 같은 것)이 붙어 있으면 근거로 쓰인 것이 확실하므로
  ``citation`` 에 **남기고** ``related_link`` 에 한 행을 더한다(``copied``).
- 새 확정(칸이 있는 확정)의 행과 확정 사건이 없는 행(루트·분할·복구 편입)은 건드리지 않는다.

★**표식은 확정마다 있다**: 저장소 단위의 «한 번 옮겼다» 표식이 아니므로, 상향 뒤에 옛 코드
프로세스가 쓴 확정도 다음 열기에서 같은 규칙으로 옮겨진다. 이미 옮긴 행은 ``citation`` 에
없으므로 다시 열어도 결과가 같다(멱등).

규칙은 :func:`plan_split` 한 곳에만 있다. 저장소를 여는 상향(:func:`split_related_citations`)과
옛 보관물을 읽는 복구 스냅숏이 같은 함수를 부른다.

모듈 경계: 저장소를 읽고 쓰는 것은 :func:`split_related_citations` 하나이고,
나머지는 명시 인자만 받는 순수 함수다. 이 모듈은 카탈로그 토큰만 import 한다.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass
from typing import AbstractSet, Any, Dict, FrozenSet, Iterable, List, Mapping, Tuple

from lncontext.interface_text import RELATION_RELATED

logger = logging.getLogger(__name__)

RELATED_LINK_TABLE = "related_link"
# 새 코드의 확정 사건 페이로드가 싣는 칸 — 쓰는 이가 넘긴 근거 인용 번호.
EXPLICIT_CITATIONS_KEY = "cited_nos"


@dataclass(frozen=True)
class CitationRow:
    """규칙이 보는 인용 행의 칸 — 순번과 두 끝."""

    seq: int
    from_no: int
    to_no: int


@dataclass(frozen=True)
class RelatedSplit:
    """가르기의 답 — 옮길 행과, 남기고 related 행을 더할 행."""

    moved: Tuple[CitationRow, ...] = ()
    copied: Tuple[CitationRow, ...] = ()

    def is_empty(self) -> bool:
        return not self.moved and not self.copied


@dataclass(frozen=True)
class ReservationFacts:
    """예약 원장에서 규칙이 쓰는 두 사실.

    ``old_commits`` 는 옛 코드가 쓴 확정의 node 번호 → 그 예약 번호, ``related_answers`` 는
    예약 번호 → related로 답한 대상 번호들이다.
    """

    old_commits: Mapping[int, int]
    related_answers: Mapping[int, FrozenSet[int]]
    # 답의 글이 페이로드에 없는 answered 사건의 예약 번호 — 봉인 배치는 응답을 봉인 기록으로
    # 옮긴다. 그 예약의 인용은 규칙이 가를 수 없어 그대로 남는다.
    unreadable_answers: Tuple[int, ...] = ()

    def unreadable_old_answers(self) -> Tuple[int, ...]:
        """옛 확정의 예약 가운데 답을 읽지 못한 것 — 가르지 못하고 남은 자리다."""
        olds = set(self.old_commits.values())
        return tuple(res_no for res_no in self.unreadable_answers if res_no in olds)


def reservation_facts(events: Iterable[Tuple[int, str, Mapping[str, Any]]]) -> ReservationFacts:
    """``(예약 번호, 사건 종류, 페이로드)`` 들 → 규칙의 재료.

    ``committed`` 사건은 페이로드에 :data:`EXPLICIT_CITATIONS_KEY` 가 없으면 옛 확정이다.
    ``answered`` 사건은 ``responses`` 의 값이 related인 번호를 모은다. 다른 종류는 보지 않는다.
    """
    old_commits: Dict[int, int] = {}
    related: Dict[int, FrozenSet[int]] = {}
    unreadable: List[int] = []
    for res_no, kind, payload in events:
        if kind == "committed":
            if EXPLICIT_CITATIONS_KEY in payload:
                continue
            item_no = payload.get("item_no")
            if item_no is None:
                logger.error(
                    "related split — committed event of reservation %d carries no item_no; "
                    "its citations are left where they are", res_no,
                )
                continue
            old_commits[int(item_no)] = int(res_no)
        elif kind == "answered":
            if "responses" not in payload:
                unreadable.append(int(res_no))
                continue
            responses = payload.get("responses") or {}
            related[int(res_no)] = frozenset(
                int(number) for number, word in responses.items() if word == RELATION_RELATED
            )
    return ReservationFacts(
        old_commits=old_commits, related_answers=related, unreadable_answers=tuple(unreadable)
    )


def plan_split(
    citations: Iterable[CitationRow],
    facts: ReservationFacts,
    role_seqs: AbstractSet[int],
) -> RelatedSplit:
    """규칙 한 벌(모듈 도크) — 인용 행마다 옮김·남김+더함·그대로를 가른다."""
    moved: List[CitationRow] = []
    copied: List[CitationRow] = []
    for row in citations:
        res_no = facts.old_commits.get(row.from_no)
        if res_no is None:
            continue
        if row.to_no not in facts.related_answers.get(res_no, frozenset()):
            continue
        (copied if row.seq in role_seqs else moved).append(row)
    return RelatedSplit(moved=tuple(moved), copied=tuple(copied))


def split_related_citations(connection: sqlite3.Connection) -> RelatedSplit:
    """열린 저장소에서 규칙을 돌려 옮긴다 — 부르는 쪽의 트랜잭션 안에서 돈다(커밋하지 않는다).

    옮기는 행은 칸(from·to·target_ordinal·at)을 그대로 들고 ``related_link`` 에 서고,
    그 행을 가리키던 요청 영수증의 효과 참조(``request_effect_ref``)는 새 행을 가리키도록
    고친다 — 끊긴 참조를 남기지 않는다. 같은 두 끝의 related 행이 이미 있으면 새로 세우지
    않고 그 행을 가리킨다.
    """
    events = [
        (int(row[0]), str(row[1]), json.loads(row[2]))
        for row in connection.execute(
            "SELECT res_no, kind, payload FROM reservation_event"
            " WHERE kind IN ('committed', 'answered') ORDER BY seq"
        )
    ]
    facts = reservation_facts(events)
    if not facts.old_commits:
        return RelatedSplit()
    unreadable = facts.unreadable_old_answers()
    if unreadable:
        # 조용히 «옮길 것 없음»으로 접지 않는다 — 그 예약의 related 답은 근거 인용
        # 자리에 남아 있다.
        logger.warning(
            "related split — %d old commit(s) keep their relation answers outside the event payload "
            "(sealed); their citations were not split and related answers among them still read as "
            "grounds (first reservations: %s)",
            len(unreadable), list(unreadable[:5]),
        )
    role_seqs = {
        int(row[0]) for row in connection.execute("SELECT citation_seq FROM citation_role_event")
    }
    citations = [
        CitationRow(int(row[0]), int(row[1]), int(row[2]))
        for row in connection.execute("SELECT seq, from_no, to_no FROM citation ORDER BY seq")
    ]
    planned = plan_split(citations, facts, role_seqs)
    # 남기는 행은 다시 열 때마다 규칙에 다시 걸린다 — related 행이 아직 없는 것만 이번 일이다.
    split = RelatedSplit(
        moved=planned.moved,
        copied=tuple(row for row in planned.copied if _standing_related(connection, row) is None),
    )
    if split.is_empty():
        logger.debug("related split — no citation of an old commit is left to split; nothing moved")
        return split
    for row in split.moved:
        related_seq = _related_row(connection, row)
        connection.execute("DELETE FROM citation WHERE seq = ?", (row.seq,))
        connection.execute(
            "UPDATE request_effect_ref SET table_kind = ?, row_identity = ?"
            " WHERE table_kind = 'citation' AND row_identity = ?",
            (RELATED_LINK_TABLE, str(related_seq), str(row.seq)),
        )
    for row in split.copied:
        _related_row(connection, row)
    logger.info(
        "related split — %d citation(s) of old commits that answered related moved to %s; "
        "%d with a citation role stayed and gained a related row",
        len(split.moved), RELATED_LINK_TABLE, len(split.copied),
    )
    return split


def _standing_related(connection: sqlite3.Connection, row: CitationRow) -> "int | None":
    """*row* 와 같은 두 끝(같은 방향)의 related 행 순번 — 없으면 ``None``."""
    standing = connection.execute(
        f"SELECT seq FROM {RELATED_LINK_TABLE} WHERE from_no = ? AND to_no = ? ORDER BY seq LIMIT 1",
        (row.from_no, row.to_no),
    ).fetchone()
    return None if standing is None else int(standing[0])


def _related_row(connection: sqlite3.Connection, row: CitationRow) -> int:
    """*row* 의 두 끝을 잇는 related 행의 순번 — 없으면 인용 행의 칸으로 세운다."""
    standing = _standing_related(connection, row)
    if standing is not None:
        return standing
    source = connection.execute(
        "SELECT target_ordinal, at FROM citation WHERE seq = ?", (row.seq,)
    ).fetchone()
    if source is None:
        raise RuntimeError(f"related split — citation {row.seq} vanished inside the transaction")
    cursor = connection.execute(
        f"INSERT INTO {RELATED_LINK_TABLE} (from_no, to_no, target_ordinal, at) VALUES (?, ?, ?, ?)",
        (row.from_no, row.to_no, int(source[0]), float(source[1])),
    )
    if cursor.lastrowid is None:
        raise RuntimeError(f"related split — the related row for citation {row.seq} has no sequence")
    return int(cursor.lastrowid)


__all__ = [
    "EXPLICIT_CITATIONS_KEY",
    "RELATED_LINK_TABLE",
    "CitationRow",
    "RelatedSplit",
    "ReservationFacts",
    "plan_split",
    "reservation_facts",
    "split_related_citations",
]
