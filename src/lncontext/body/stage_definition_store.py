"""StageDefinitionStore — 저장소가 쥔 정의의 판 열.

판 한 줄은 번호, 정의 전문의 정규 JSON, 적용 시각, 부른 이다. 고치거나 지우는 문이 없다 — 새 판은 줄 하나를 더하는
것이다. 번호는 1부터 빈틈없이 늘고, 마지막 줄이 지금 정의다. 커밋은 부르는 쪽의 트랜잭션이 진다.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from typing import Callable, Dict, Optional, Tuple

from lncontext.body.stage_definition import StageDefinition, definition_from_text

logger = logging.getLogger(__name__)

STAGE_DEFINITION_TABLE = "stage_definition_revision"
STAGE_DEFINITION_DDL = f"""
    -- 정의의 판 열 — stage·전이·역할의 정의 전문이 판마다 한 줄이다. 고치거나 지우지 않는다.
    CREATE TABLE IF NOT EXISTS {STAGE_DEFINITION_TABLE} (
        revision_no     INTEGER PRIMARY KEY CHECK (revision_no >= 1),
        definition_json TEXT    NOT NULL,
        applied_at      REAL    NOT NULL,
        applied_by      TEXT
    );
"""


@dataclass(frozen=True)
class DefinitionRevision:
    """판 한 줄."""

    revision_no: int
    definition: StageDefinition
    applied_at: float
    applied_by: Optional[str]


class StageDefinitionStore:
    """판 열의 읽기와 덧붙이기 — 판정하지 않는다."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def latest_no(self) -> int:
        """마지막 판의 번호 — 판이 하나도 없으면 0."""
        row = self._connection.execute(f"SELECT MAX(revision_no) FROM {STAGE_DEFINITION_TABLE}").fetchone()
        return 0 if row is None or row[0] is None else int(row[0])

    def latest(self) -> Optional[DefinitionRevision]:
        number = self.latest_no()
        return None if number == 0 else self.revision(number)

    def revision(self, revision_no: int) -> DefinitionRevision:
        """판 하나 — 없으면 :class:`LookupError`, 줄의 글이 틀렸으면 :class:`StageDefinitionError` 로 크게 실패한다."""
        row = self._connection.execute(
            f"SELECT revision_no, definition_json, applied_at, applied_by FROM {STAGE_DEFINITION_TABLE}"
            " WHERE revision_no = ?",
            (revision_no,),
        ).fetchone()
        if row is None:
            raise LookupError(f"the store has no stage definition revision {revision_no}")
        return DefinitionRevision(
            int(row[0]), definition_from_text(str(row[1])), float(row[2]), None if row[3] is None else str(row[3])
        )

    def append(self, definition: StageDefinition, applied_at: float, applied_by: Optional[str]) -> int:
        """새 판 한 줄 — 번호는 마지막 다음이다. 같은 트랜잭션의 쓰기 잠금 아래에서 부른다."""
        number = self.latest_no() + 1
        self._connection.execute(
            f"INSERT INTO {STAGE_DEFINITION_TABLE} (revision_no, definition_json, applied_at, applied_by)"
            " VALUES (?, ?, ?, ?)",
            (number, definition.canonical_text(), applied_at, applied_by),
        )
        logger.info("stage definition revision %d laid (by %s)", number, applied_by or "(unknown)")
        return number

    def former_names(self) -> Dict[str, str]:
        """옛 이름 → 그 이름을 가졌던 stage 의 식별자 — 지금 이름은 빠진다.

        한 번 쓰인 이름을 다른 stage 가 다시 쓰지 않으므로 이름 하나의 식별자는 하나다.
        """
        return self._former(StageDefinition.names_by_stage_id)

    def former_role_names(self) -> Dict[str, str]:
        """옛 역할 이름 → 그 이름을 가졌던 역할의 식별자 — 지금 이름은 빠진다."""
        return self._former(StageDefinition.names_by_role_id)

    def _former(self, names: Callable[[StageDefinition], Dict[str, str]]) -> Dict[str, str]:
        numbers = self._numbers()
        if not numbers:
            return {}
        found: Dict[str, str] = {}
        for number in numbers[:-1]:
            for one, name in names(self.revision(number).definition).items():
                found[name] = one
        for name in names(self.revision(numbers[-1]).definition).values():
            found.pop(name, None)
        return found

    def _numbers(self) -> Tuple[int, ...]:
        return tuple(
            int(row[0])
            for row in self._connection.execute(
                f"SELECT revision_no FROM {STAGE_DEFINITION_TABLE} ORDER BY revision_no"
            )
        )


__all__ = ["DefinitionRevision", "STAGE_DEFINITION_DDL", "STAGE_DEFINITION_TABLE", "StageDefinitionStore"]
