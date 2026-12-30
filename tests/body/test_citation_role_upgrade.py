"""역할 표의 어휘 상향 — 옛 저장소도 지금 역할을 받고, 옛 이름 premise의 행은 probe로 옮겨진다.

옛 저장소를 시험 안에서 만든다: 역할 표를 옛 CHECK로 다시 세우고 행을 둔다. 그 저장소를 다시 열면 표가 지금 어휘로
다시 서고, 행 수는 그대로이며, premise 행은 probe로 남고 새 premise 행은 거절된다(설계 규칙의 꼴).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from lncontext.body.schema import install_schema
from lncontext.store.sqlite_database import open_database


def _old_table(roles: str) -> str:
    return f"""CREATE TABLE citation_role_event (
    seq          INTEGER PRIMARY KEY AUTOINCREMENT,
    citation_seq INTEGER NOT NULL,
    role         TEXT    NOT NULL CHECK (role IN ({roles})),
    at           REAL    NOT NULL,
    UNIQUE (citation_seq, role)
)"""


def _old_store(path: Path, roles: str, rows: list) -> sqlite3.Connection:
    connection = open_database(str(path))
    install_schema(connection)
    connection.execute("DROP TABLE citation_role_event")
    connection.execute(_old_table(roles))
    for citation_seq, role, at in rows:
        connection.execute(
            "INSERT INTO citation_role_event (citation_seq, role, at) VALUES (?, ?, ?)", (citation_seq, role, at)
        )
    connection.commit()
    return connection


FOLLOWUP_ONLY = "'reflection_followup'"
PREMISE_ERA = "'reflection_followup', 'premise', 'reason'"


def _rows(connection: sqlite3.Connection) -> list:
    return [tuple(row) for row in connection.execute(
        "SELECT seq, citation_seq, role, at FROM citation_role_event ORDER BY seq").fetchall()]


def test_the_old_check_refuses_probe(tmp_path: Path) -> None:
    connection = _old_store(tmp_path / "old.sqlite3", FOLLOWUP_ONLY, [(7, "reflection_followup", 1.0)])
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute("INSERT INTO citation_role_event (citation_seq, role, at) VALUES (8, 'probe', 2.0)")
    connection.close()


def test_reopening_widens_the_vocabulary_and_keeps_the_rows(tmp_path: Path) -> None:
    _old_store(tmp_path / "old.sqlite3", FOLLOWUP_ONLY, [(7, "reflection_followup", 1.0)]).close()
    connection = open_database(str(tmp_path / "old.sqlite3"))
    install_schema(connection)
    connection.execute("INSERT INTO citation_role_event (citation_seq, role, at) VALUES (8, 'probe', 2.0)")
    connection.execute("INSERT INTO citation_role_event (citation_seq, role, at) VALUES (8, 'reason', 2.0)")
    rows = connection.execute("SELECT citation_seq, role FROM citation_role_event ORDER BY seq").fetchall()
    assert [tuple(row) for row in rows] == [(7, "reflection_followup"), (8, "probe"), (8, "reason")]
    # UNIQUE는 다시 선 표에도 붙어 있다.
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute("INSERT INTO citation_role_event (citation_seq, role, at) VALUES (8, 'probe', 3.0)")
    connection.close()


def test_reopening_a_premise_era_store_moves_premise_rows_to_probe(tmp_path: Path) -> None:
    """premise를 받던 표 — 다시 열면 premise 행이 같은 seq·citation_seq·at으로 probe가 되고, 나머지 행은 그대로다."""
    before = [(7, "reflection_followup", 1.0), (8, "premise", 2.0), (9, "reason", 3.0)]
    old = _old_store(tmp_path / "old.sqlite3", PREMISE_ERA, before)
    old_rows = _rows(old)
    old.close()
    connection = open_database(str(tmp_path / "old.sqlite3"))
    install_schema(connection)
    after = _rows(connection)
    assert len(after) == len(old_rows)
    assert after == [(seq, cited, "probe" if role == "premise" else role, at) for seq, cited, role, at in old_rows]
    # 지금 표는 premise를 받지 않는다 — 옛 이름으로는 더 쓸 수 없다.
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute("INSERT INTO citation_role_event (citation_seq, role, at) VALUES (10, 'premise', 4.0)")
    connection.close()


def test_a_current_store_is_not_rebuilt(tmp_path: Path) -> None:
    connection = open_database(str(tmp_path / "new.sqlite3"))
    install_schema(connection)
    before = connection.execute("SELECT sql FROM sqlite_master WHERE name = 'citation_role_event'").fetchone()[0]
    install_schema(connection)
    after = connection.execute("SELECT sql FROM sqlite_master WHERE name = 'citation_role_event'").fetchone()[0]
    assert before == after and "'probe'" in after and "'reason'" in after and "'premise'" not in after
    connection.close()
