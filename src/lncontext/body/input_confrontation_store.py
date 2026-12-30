"""InputConfrontationStore — the confrontations a function's run holds while it writes under its input.


``confront_input`` opens one row: which caller opened it, the input, the parent and stage a write takes, the nodes it
showed with the revision each was shown at, the decisions upstream of the parent it showed, when it opened and when it
expires, and the nodes written through it (empty at first). ``commit_under_input`` reads the row, checks the caller and
the expiry, and adds each node it writes. A row is never changed otherwise and never removed by these doors: an expired
row answers ``confrontation_expired``.

The table is in the store's schema (:mod:`~lncontext.body.schema`) and its backups like the other ledgers; an older
backup without it is a store that never opened one.

Module boundary: the connection is an argument; it knows nothing of search or of the doors.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass
from typing import Mapping, Optional, Tuple

logger = logging.getLogger(__name__)

INPUT_CONFRONTATION_TABLE = "input_confrontation"
INPUT_CONFRONTATION_DDL = f"""
CREATE TABLE IF NOT EXISTS {INPUT_CONFRONTATION_TABLE} (
    confrontation_id TEXT PRIMARY KEY,
    caller_key TEXT NOT NULL,
    input_no INTEGER NOT NULL,
    parent_no INTEGER NOT NULL,
    stage_tag TEXT NOT NULL,
    shown TEXT NOT NULL,
    upstream_concepts TEXT NOT NULL,
    opened_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    written TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class InputConfrontationRow:
    """One confrontation: *shown* maps each shown node to the revision ordinal it was shown at."""

    confrontation_id: str
    caller_key: str
    input_no: int
    parent_no: int
    stage_tag: str
    shown: Mapping[int, int]
    upstream_concepts: Tuple[int, ...]
    opened_at: float
    expires_at: float
    written: Tuple[int, ...] = ()


class InputConfrontationStore:
    """The rows on one connection; the caller's transaction commits them."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._connection = connection

    def open(self, row: InputConfrontationRow) -> None:
        self._connection.execute(
            f"INSERT INTO {INPUT_CONFRONTATION_TABLE} (confrontation_id, caller_key, input_no, parent_no, stage_tag,"
            " shown, upstream_concepts, opened_at, expires_at, written) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (row.confrontation_id, row.caller_key, row.input_no, row.parent_no, row.stage_tag,
             json.dumps({str(number): ordinal for number, ordinal in sorted(row.shown.items())}),
             json.dumps(sorted(row.upstream_concepts)), row.opened_at, row.expires_at,
             json.dumps(list(row.written))))
        logger.debug("input confrontation opened — %s input %d parent %d stage %s shown %s by %s",
                     row.confrontation_id, row.input_no, row.parent_no, row.stage_tag, sorted(row.shown),
                     row.caller_key)

    def get(self, confrontation_id: str) -> Optional[InputConfrontationRow]:
        found = self._connection.execute(
            f"SELECT confrontation_id, caller_key, input_no, parent_no, stage_tag, shown, upstream_concepts,"
            f" opened_at, expires_at, written FROM {INPUT_CONFRONTATION_TABLE} WHERE confrontation_id = ?",
            (confrontation_id,)).fetchone()
        if found is None:
            return None
        shown = {int(number): int(ordinal) for number, ordinal in json.loads(str(found[5])).items()}
        return InputConfrontationRow(str(found[0]), str(found[1]), int(found[2]), int(found[3]), str(found[4]),
                                     shown, tuple(int(one) for one in json.loads(str(found[6]))),
                                     float(found[7]), float(found[8]),
                                     tuple(int(one) for one in json.loads(str(found[9]))))

    def add_written(self, confrontation_id: str, node_no: int) -> None:
        row = self.get(confrontation_id)
        if row is None:
            raise RuntimeError(f"input confrontation {confrontation_id} vanished inside its write")
        self._connection.execute(
            f"UPDATE {INPUT_CONFRONTATION_TABLE} SET written = ? WHERE confrontation_id = ?",
            (json.dumps([*row.written, node_no]), confrontation_id))


__all__ = ["INPUT_CONFRONTATION_DDL", "INPUT_CONFRONTATION_TABLE", "InputConfrontationRow",
           "InputConfrontationStore"]
