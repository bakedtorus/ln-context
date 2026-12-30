"""RecoveryStore — 복구 병합이 대상 저장소에 묻고 쓰는 것 전량.

한 자리에 모으는 이유는 :class:`~lncontext.body.item_store.ItemStore` 와 같다 —
SQL 은 저장 핵의 것이고, 복구 경계(:mod:`lncontext.recovery`)는 연결을 만지지
않는다. 여기 사는 것은 넷이다:

- **대상 지문**(:meth:`fingerprint`) — 사건 열의 끝 좌표와 번호 공간의 최대. 계획이
  찍어 두고 적용이 ``BEGIN IMMEDIATE`` 뒤에 다시 읽어 대조한다(설계
  «하나라도 바뀌면 대상 무변경으로 stale_plan»).
- **출처 대응**(``recovery_provenance``) — (출처, 원본 번호) → 대상 번호. 같은 원본을
  두 번 편입하는 것을 PK 가 막고, 역조회가 «어디서 왔나»를 답한다.
- **영수증**(``recovery_receipt``) — 복구 건 하나의 적용 결과. 재호출은 이 행을 본다.
- **복원 삽입** — 정상 문이 쓰지 않는 두 꼴: 생성 부모 ≠ 현재 부모인 파생 행,
  원본의 사유·시각을 그대로 실은 이행 사건. 정상 등록은 «생성 = 현재»만 눕히고
  이행은 그 순간의 시각으로만 눕히므로, 원본 이력을 옮기는 자리에만 이 문이 있다.
  다른 어느 op 도 부르지 않는다 — 이 모듈의 이름이 그 제한이다.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

from lncontext.body.schema import (
    INDEX_STATE_PENDING,
    INDEX_STATES,
    PROVENANCE_KINDS,
    RECOVERY_PROVENANCE_TABLE,
    RECOVERY_RECEIPT_TABLE,
    RECOVERY_STAGE_ANSWER_TABLE,
    ROOT_ITEM_NO,
)

logger = logging.getLogger(__name__)

_RECEIPT_COLUMNS = (
    "recovery_id, plan_digest, source_id, mapping_digest, node_count, "
    "revision_count, citation_count, parallel_count, migration_count, "
    "applied_at, index_state"
)


@dataclass(frozen=True)
class TargetFingerprint:
    """대상의 «지금» — 사건 열 다섯의 끝과 번호 공간의 최대."""

    birth: int
    migration_seq: int
    citation_seq: int
    parallel_seq: int
    reservation_seq: int
    largest_number: int

    def as_dict(self) -> Dict[str, int]:
        return {
            "birth": self.birth,
            "migration_seq": self.migration_seq,
            "citation_seq": self.citation_seq,
            "parallel_seq": self.parallel_seq,
            "reservation_seq": self.reservation_seq,
            "largest_number": self.largest_number,
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "TargetFingerprint":
        return cls(**{key: int(raw[key]) for key in cls.__dataclass_fields__})


@dataclass(frozen=True)
class ProvenanceRow:
    source_id: str
    source_no: int
    target_no: int
    recovery_id: str
    kind: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "source_no": self.source_no,
            "target_no": self.target_no,
            "recovery_id": self.recovery_id,
            "kind_tag": self.kind,
        }


@dataclass(frozen=True)
class ReceiptRow:
    recovery_id: str
    plan_digest: str
    source_id: str
    mapping_digest: str
    node_count: int
    revision_count: int
    citation_count: int
    parallel_count: int
    migration_count: int
    applied_at: float
    index_state: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "recovery_id": self.recovery_id,
            "plan_digest": self.plan_digest,
            "source_id": self.source_id,
            "mapping_digest": self.mapping_digest,
            "node_count": self.node_count,
            "revision_count": self.revision_count,
            "citation_count": self.citation_count,
            "parallel_count": self.parallel_count,
            "migration_count": self.migration_count,
            "applied_at": self.applied_at,
            "index_state_tag": self.index_state,
        }


class RecoveryStore:
    """복구 표 둘의 읽기·쓰기와 대상 지문 — 커밋은 하지 않는다(op 의 몫)."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    # ------------------------------------------------------------ 지문

    def fingerprint(self) -> TargetFingerprint:
        row = self._connection.execute(
            "SELECT (SELECT COALESCE(MAX(birth), 0) FROM item_revision),"
            " (SELECT COALESCE(MAX(seq), 0) FROM derivation_migration),"
            " (SELECT COALESCE(MAX(seq), 0) FROM citation),"
            " (SELECT COALESCE(MAX(seq), 0) FROM parallel),"
            " (SELECT COALESCE(MAX(seq), 0) FROM reservation_event),"
            " (SELECT COALESCE(MAX(item_no), 0) FROM item_revision),"
            " (SELECT COALESCE(MAX(res_no), 0) FROM reservation_event)"
        ).fetchone()
        return TargetFingerprint(
            birth=int(row[0]),
            migration_seq=int(row[1]),
            citation_seq=int(row[2]),
            parallel_seq=int(row[3]),
            reservation_seq=int(row[4]),
            largest_number=max(int(row[5]), int(row[6]), ROOT_ITEM_NO),
        )

    # ------------------------------------------------------------ 대응

    def provenance_of_source(self, source_id: str) -> Tuple[ProvenanceRow, ...]:
        rows = self._connection.execute(
            f"SELECT source_id, source_no, target_no, recovery_id, kind"
            f" FROM {RECOVERY_PROVENANCE_TABLE} WHERE source_id = ? ORDER BY source_no",
            (source_id,),
        ).fetchall()
        return tuple(ProvenanceRow(str(r[0]), int(r[1]), int(r[2]), str(r[3]), str(r[4])) for r in rows)

    def provenance_of_target(self, target_no: int) -> Tuple[ProvenanceRow, ...]:
        rows = self._connection.execute(
            f"SELECT source_id, source_no, target_no, recovery_id, kind"
            f" FROM {RECOVERY_PROVENANCE_TABLE} WHERE target_no = ? ORDER BY source_id, source_no",
            (target_no,),
        ).fetchall()
        return tuple(ProvenanceRow(str(r[0]), int(r[1]), int(r[2]), str(r[3]), str(r[4])) for r in rows)

    def add_provenance(self, row: ProvenanceRow) -> None:
        if row.kind not in PROVENANCE_KINDS:
            raise ValueError(f"provenance kind outside the vocabulary: {row.kind!r}")
        self._connection.execute(
            f"INSERT INTO {RECOVERY_PROVENANCE_TABLE}"
            " (source_id, source_no, target_no, recovery_id, kind) VALUES (?, ?, ?, ?, ?)",
            (row.source_id, row.source_no, row.target_no, row.recovery_id, row.kind),
        )

    # ------------------------------------------------------------ 영수증

    def receipt_of(self, recovery_id: str) -> Optional[ReceiptRow]:
        row = self._connection.execute(
            f"SELECT {_RECEIPT_COLUMNS} FROM {RECOVERY_RECEIPT_TABLE} WHERE recovery_id = ?",
            (recovery_id,),
        ).fetchone()
        if row is None:
            return None
        return ReceiptRow(
            recovery_id=str(row[0]),
            plan_digest=str(row[1]),
            source_id=str(row[2]),
            mapping_digest=str(row[3]),
            node_count=int(row[4]),
            revision_count=int(row[5]),
            citation_count=int(row[6]),
            parallel_count=int(row[7]),
            migration_count=int(row[8]),
            applied_at=float(row[9]),
            index_state=str(row[10]),
        )

    def add_receipt(self, receipt: ReceiptRow) -> None:
        if receipt.index_state not in INDEX_STATES:
            raise ValueError(f"index state outside the vocabulary: {receipt.index_state!r}")
        self._connection.execute(
            f"INSERT INTO {RECOVERY_RECEIPT_TABLE} ({_RECEIPT_COLUMNS})"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                receipt.recovery_id,
                receipt.plan_digest,
                receipt.source_id,
                receipt.mapping_digest,
                receipt.node_count,
                receipt.revision_count,
                receipt.citation_count,
                receipt.parallel_count,
                receipt.migration_count,
                receipt.applied_at,
                receipt.index_state,
            ),
        )

    def set_index_state(self, recovery_id: str, state: str) -> bool:
        """영수증의 색인 상태를 놓는다 — 행이 없으면 거짓(놓을 것이 없다)."""
        if state not in INDEX_STATES:
            raise ValueError(f"index state outside the vocabulary: {state!r}")
        cursor = self._connection.execute(
            f"UPDATE {RECOVERY_RECEIPT_TABLE} SET index_state = ? WHERE recovery_id = ?",
            (state, recovery_id),
        )
        return cursor.rowcount == 1

    # ------------------------------------------------------------ stage 의 답

    def stage_answers(self, source_name: str) -> Dict[str, Tuple[str, Optional[str]]]:
        """그 출처의 글자마다 마지막 답 — (식별자, 새로 들어올 이름)."""
        rows = self._connection.execute(
            f"SELECT source_word, stage_id, entry_name FROM {RECOVERY_STAGE_ANSWER_TABLE}"
            " WHERE source_name = ? ORDER BY seq",
            (source_name,),
        ).fetchall()
        return {str(row[0]): (str(row[1]), None if row[2] is None else str(row[2])) for row in rows}

    def add_stage_answer(
        self, source_name: str, source_word: str, stage_id: str, entry_name: Optional[str], at: float,
        answered_by: Optional[str],
    ) -> None:
        self._connection.execute(
            f"INSERT INTO {RECOVERY_STAGE_ANSWER_TABLE}"
            " (source_name, source_word, stage_id, entry_name, answered_at, answered_by) VALUES (?, ?, ?, ?, ?, ?)",
            (source_name, source_word, stage_id, entry_name, at, answered_by),
        )

    # ------------------------------------------------------------ 복원 삽입

    def restore_derivation(self, item_no: int, born_parent: int, current_parent: int) -> None:
        """생성·현재 부모가 다를 수 있는 파생 행 — 원본 이력을 옮기는 자리에만."""
        if item_no in (born_parent, current_parent):
            raise ValueError(f"a node cannot be its own derivation parent: {item_no}")
        self._connection.execute(
            "INSERT INTO derivation (item_no, born_parent, current_parent) VALUES (?, ?, ?)",
            (item_no, born_parent, current_parent),
        )

    def restore_migration(
        self,
        child_no: int,
        old_parent: int,
        new_parent: int,
        cause: str,
        ground_from: Optional[int],
        ground_to: Optional[int],
        reason: Optional[str],
        at: float,
    ) -> None:
        """원본의 이행 사건 그대로(사유·시각 포함) — seq 만 대상이 새로 센다."""
        self._connection.execute(
            "INSERT INTO derivation_migration (seq, child_no, old_parent, new_parent,"
            " cause, ground_from, ground_to, reason, at)"
            " VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?)",
            (child_no, old_parent, new_parent, cause, ground_from, ground_to, reason, at),
        )

    def relocate_top(self, item_no: int, new_parent: int) -> None:
        """편입한 묶음의 상위를 검토자가 고른 자리로 — 현재 부모만 바꾼다."""
        self._connection.execute(
            "UPDATE derivation SET current_parent = ? WHERE item_no = ?",
            (new_parent, item_no),
        )


__all__ = [
    "INDEX_STATE_PENDING",
    "ProvenanceRow",
    "ReceiptRow",
    "RecoveryStore",
    "TargetFingerprint",
]
