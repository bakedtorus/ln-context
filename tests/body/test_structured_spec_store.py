"""the ``item_structured_spec`` table, the four new citation roles, and the item store's spec doors.

Each older store is built inside the test: one without the spec table, and one whose citation role
table still checks the three earlier roles and holds a row. Opening them installs the table and widens the check,
keeping every row; the refusals (an unknown kind, a second row for one revision, a sealed store) leave nothing.
"""

from __future__ import annotations

import sqlite3
from typing import Iterator

import pytest
from write_stage import CONCEPT, WriteStage

from lncontext.body.schema import CITATION_ROLE_EVENT_TABLE, STRUCTURED_SPEC_TABLE, expected_shape, install_schema
from lncontext.body.structured_specs import KIND_CONCEPT, KIND_NOUN, NUMBER_SINGULAR, NounSpec
from lncontext.interface_text import CITATION_ROLE_TOKENS

NEW_ROLES = ("subject_noun", "object_noun", "singular_noun", "assumption")
OLD_ROLE_TABLE = (f"CREATE TABLE {CITATION_ROLE_EVENT_TABLE} (seq INTEGER PRIMARY KEY AUTOINCREMENT,"
                  " citation_seq INTEGER NOT NULL, role TEXT NOT NULL CHECK (role IN"
                  " ('reflection_followup', 'probe', 'reason')), at REAL NOT NULL, UNIQUE (citation_seq, role))")
SPEC = NounSpec("사용자", NUMBER_SINGULAR, "가입한 사람 하나").to_json()


@pytest.fixture()
def opened() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(":memory:")
    install_schema(connection)
    try:
        yield connection
    finally:
        connection.close()


def _count(connection: sqlite3.Connection, table: str) -> int:
    return int(connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def test_the_shape_holds_the_spec_table_and_the_roles_hold_the_four_new_ones() -> None:
    assert expected_shape()[STRUCTURED_SPEC_TABLE] == {"node_no", "revision_ordinal", "kind_tag", "spec_json"}
    assert CITATION_ROLE_TOKENS[:3] == ("reflection_followup", "probe", "reason")
    assert CITATION_ROLE_TOKENS[3:] == NEW_ROLES


def test_the_spec_table_takes_the_two_kinds_and_refuses_any_other(opened: sqlite3.Connection) -> None:
    for number, kind in ((1, KIND_NOUN), (2, KIND_CONCEPT)):
        opened.execute(f"INSERT INTO {STRUCTURED_SPEC_TABLE} VALUES (?, 1, ?, '{{}}')", (number, kind))
    with pytest.raises(sqlite3.IntegrityError):
        opened.execute(f"INSERT INTO {STRUCTURED_SPEC_TABLE} VALUES (3, 1, 'verb', '{{}}')")
    with pytest.raises(sqlite3.IntegrityError):
        opened.execute(f"INSERT INTO {STRUCTURED_SPEC_TABLE} VALUES (1, 1, 'noun', '{{}}')")
    assert _count(opened, STRUCTURED_SPEC_TABLE) == 2


def test_an_older_store_without_the_table_gets_it_and_keeps_its_rows(opened: sqlite3.Connection) -> None:
    opened.execute(f"DROP TABLE {STRUCTURED_SPEC_TABLE}")
    opened.commit()
    revisions = _count(opened, "item_revision")
    install_schema(opened)
    install_schema(opened)
    assert _count(opened, STRUCTURED_SPEC_TABLE) == 0 and _count(opened, "item_revision") == revisions


def test_an_older_role_check_is_widened_and_its_rows_kept(opened: sqlite3.Connection) -> None:
    opened.execute(f"DROP TABLE {CITATION_ROLE_EVENT_TABLE}")
    opened.execute(OLD_ROLE_TABLE)
    opened.execute(f"INSERT INTO {CITATION_ROLE_EVENT_TABLE} (citation_seq, role, at) VALUES (7, 'probe', 1.0)")
    with pytest.raises(sqlite3.IntegrityError):
        opened.execute(f"INSERT INTO {CITATION_ROLE_EVENT_TABLE} (citation_seq, role, at) VALUES (8, 'assumption', 1.0)")
    opened.commit()
    install_schema(opened)
    install_schema(opened)
    rows = opened.execute(f"SELECT citation_seq, role FROM {CITATION_ROLE_EVENT_TABLE} ORDER BY seq").fetchall()
    assert rows == [(7, "probe")]
    for seq, role in enumerate(NEW_ROLES, start=10):
        opened.execute(f"INSERT INTO {CITATION_ROLE_EVENT_TABLE} (citation_seq, role, at) VALUES (?, ?, 2.0)",
                       (seq, role))
    assert _count(opened, CITATION_ROLE_EVENT_TABLE) == 1 + len(NEW_ROLES)


def test_the_current_specs_are_read_for_the_head_revision_only() -> None:
    stage = WriteStage()
    items = stage.ctx.items()
    with_spec, without = stage.plant("명세 있는 컨셉", CONCEPT), stage.plant("명세 없는 컨셉", CONCEPT)
    head = items.head(with_spec)
    assert head is not None
    items.put_structured_spec(with_spec, head.ordinal, KIND_NOUN, SPEC)
    # A spec of a revision that is not the head is not the current one.
    items.put_structured_spec(without, head.ordinal + 5, KIND_NOUN, SPEC)
    assert items.current_structured_specs([with_spec, without, 999_999]) == {with_spec: (KIND_NOUN, SPEC)}
    with pytest.raises(sqlite3.IntegrityError):
        items.put_structured_spec(with_spec, head.ordinal, KIND_NOUN, SPEC)
