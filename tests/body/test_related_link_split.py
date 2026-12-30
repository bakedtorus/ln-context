"""옛 확정의 related 답 인용 가르기.

저장소를 여는 상향과 옛 보관물 붓기가 같은 규칙으로 옛 확정의 related 답 인용을 ``related_link`` 로
옮기는지, 역할 사건이 붙은 행은 남는지, 새 확정의 행은 건드리지 않는지, 두 번 열어도 같은지,
영수증의 효과 참조가 따라가는지를 본다. 옛 확정의 사건은 옛 코드가 남기던 꼴 그대로
(``{"item_no": N}``) 손으로 눕힌다.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path
from typing import List, Tuple

from lncontext.archive.archive_manifest import MANIFEST_NAME
from lncontext.archive.store_archive import LINES_SUFFIX, StoreArchive
from lncontext.body.related_link_split import (
    RELATED_LINK_TABLE,
    CitationRow,
    plan_split,
    reservation_facts,
)
from lncontext.body.schema import install_schema
from lncontext.recovery.source_snapshot import SourceSnapshot
from lncontext.store.sqlite_database import open_database

DRAFT = 10
RELATED_ONLY = 3
GROUNDS_ONLY = 4
ROLE_BEARING = 5


def _open(path: Path) -> sqlite3.Connection:
    connection = open_database(str(path))
    install_schema(connection)
    return connection


def _event(connection: sqlite3.Connection, res_no: int, kind: str, payload: object) -> None:
    connection.execute(
        "INSERT INTO reservation_event (res_no, kind, at, payload) VALUES (?, ?, 1.0, ?)",
        (res_no, kind, json.dumps(payload)),
    )


def _citation(connection: sqlite3.Connection, from_no: int, to_no: int) -> int:
    cursor = connection.execute(
        "INSERT INTO citation (from_no, to_no, target_ordinal, at) VALUES (?, ?, 2, 7.5)", (from_no, to_no)
    )
    assert cursor.lastrowid is not None
    return int(cursor.lastrowid)


def _effect(connection: sqlite3.Connection, seq: int) -> None:
    connection.execute(
        "INSERT INTO request_effect_ref (incarnation, caller_scope, request_id, table_kind, row_identity,"
        " node_no, revision) VALUES ('inc', 'scope', 'req-1', 'citation', ?, ?, 0)",
        (str(seq), DRAFT),
    )


def _old_commit(connection: sqlite3.Connection) -> Tuple[int, int, int]:
    """옛 코드의 확정 하나 — related 답 둘(하나는 역할 사건이 붙은 인용), 근거 인용 하나."""
    _event(connection, DRAFT, "answered", {
        "numbers": [RELATED_ONLY, ROLE_BEARING, 6],
        "responses": {str(RELATED_ONLY): "related", str(ROLE_BEARING): "related", "6": "unrelated"},
    })
    _event(connection, DRAFT, "committed", {"item_no": DRAFT})
    related_seq = _citation(connection, DRAFT, RELATED_ONLY)
    grounds_seq = _citation(connection, DRAFT, GROUNDS_ONLY)
    role_seq = _citation(connection, DRAFT, ROLE_BEARING)
    connection.execute(
        "INSERT INTO citation_role_event (citation_seq, role, at) VALUES (?, 'reflection_followup', 8.0)",
        (role_seq,),
    )
    _effect(connection, related_seq)
    connection.commit()
    return related_seq, grounds_seq, role_seq


def _citations(connection: sqlite3.Connection) -> List[Tuple[int, int]]:
    return [(int(r[0]), int(r[1])) for r in connection.execute("SELECT from_no, to_no FROM citation ORDER BY seq")]


def _related(connection: sqlite3.Connection) -> List[Tuple[int, int, int, float]]:
    return [
        (int(r[0]), int(r[1]), int(r[2]), float(r[3]))
        for r in connection.execute(f"SELECT from_no, to_no, target_ordinal, at FROM {RELATED_LINK_TABLE} ORDER BY seq")
    ]


def test_opening_moves_an_old_commits_related_citation_and_its_receipt_follows(tmp_path: Path) -> None:
    path = tmp_path / "store.sqlite3"
    connection = _open(path)
    related_seq, _, _ = _old_commit(connection)
    connection.close()

    reopened = _open(path)

    assert (DRAFT, RELATED_ONLY) not in _citations(reopened)
    assert (DRAFT, GROUNDS_ONLY) in _citations(reopened)
    assert (DRAFT, RELATED_ONLY, 2, 7.5) in _related(reopened)
    effect = reopened.execute("SELECT table_kind, row_identity FROM request_effect_ref").fetchone()
    moved_to = reopened.execute(
        f"SELECT seq FROM {RELATED_LINK_TABLE} WHERE from_no = ? AND to_no = ?", (DRAFT, RELATED_ONLY)
    ).fetchone()
    assert (effect[0], effect[1]) == (RELATED_LINK_TABLE, str(moved_to[0]))
    assert reopened.execute("SELECT COUNT(*) FROM citation WHERE seq = ?", (related_seq,)).fetchone()[0] == 0


def test_a_citation_with_a_role_stays_and_gains_a_related_row(tmp_path: Path) -> None:
    path = tmp_path / "store.sqlite3"
    connection = _open(path)
    _, _, role_seq = _old_commit(connection)
    connection.close()

    reopened = _open(path)

    assert reopened.execute("SELECT to_no FROM citation WHERE seq = ?", (role_seq,)).fetchone()[0] == ROLE_BEARING
    assert reopened.execute(
        "SELECT COUNT(*) FROM citation_role_event WHERE citation_seq = ?", (role_seq,)
    ).fetchone()[0] == 1
    assert [row[:2] for row in _related(reopened)].count((DRAFT, ROLE_BEARING)) == 1


def test_a_new_commit_that_cited_and_answered_related_is_left_alone(tmp_path: Path) -> None:
    """방어 시험: 새 확정의 «근거이면서 related»는 다시 열어도 근거 인용으로 남는다.

    확정 사건이 ``cited_nos`` 를 싣는 것이 옛 확정과 가르는 표식이다 — 이 표식이 없으면 규칙이 이
    행을 옛 확정의 related 답으로 읽고 옮긴다.
    """
    path = tmp_path / "store.sqlite3"
    connection = _open(path)
    _event(connection, DRAFT, "answered", {"numbers": [RELATED_ONLY], "responses": {str(RELATED_ONLY): "related"}})
    _event(connection, DRAFT, "committed", {"item_no": DRAFT, "cited_nos": [RELATED_ONLY]})
    _citation(connection, DRAFT, RELATED_ONLY)
    connection.execute(
        f"INSERT INTO {RELATED_LINK_TABLE} (from_no, to_no, target_ordinal, at) VALUES (?, ?, 2, 7.5)",
        (DRAFT, RELATED_ONLY),
    )
    connection.commit()
    connection.close()

    reopened = _open(path)

    assert _citations(reopened) == [(DRAFT, RELATED_ONLY)]
    assert _related(reopened) == [(DRAFT, RELATED_ONLY, 2, 7.5)]


def test_opening_twice_gives_the_same_tables(tmp_path: Path) -> None:
    path = tmp_path / "store.sqlite3"
    connection = _open(path)
    _old_commit(connection)
    connection.close()
    first = _open(path)
    once = (_citations(first), _related(first))
    first.close()

    second = _open(path)

    assert (_citations(second), _related(second)) == once


def _old_backup(tmp_path: Path) -> Path:
    """옛 보관물 — related_link 표가 없고, 인용 표에 related 답 인용이 섞여 있다."""
    source = _open(tmp_path / "source.sqlite3")
    _old_commit(source)
    exported = tmp_path / "export"
    StoreArchive(source).export_to(exported)
    manifest = json.loads((exported / MANIFEST_NAME).read_text(encoding="utf-8"))
    _drop_table(manifest, exported, RELATED_LINK_TABLE)
    (exported / MANIFEST_NAME).write_text(json.dumps(manifest), encoding="utf-8")
    return exported


def test_a_recovery_source_from_an_old_backup_reads_related_answers_as_related_links(tmp_path: Path) -> None:
    snapshot = SourceSnapshot.load(_old_backup(tmp_path))

    assert [(one.from_no, one.to_no) for one in snapshot.citations()] == [(DRAFT, GROUNDS_ONLY), (DRAFT, ROLE_BEARING)]
    assert [(one.from_no, one.to_no) for one in snapshot.related_links()] == [(DRAFT, RELATED_ONLY), (DRAFT, ROLE_BEARING)]


def test_an_old_backup_without_the_related_table_is_split_when_poured(tmp_path: Path) -> None:
    source = _open(tmp_path / "source.sqlite3")
    # 옛 코드가 쓴 저장소의 모습 — 상향 전이라 related 답이 인용 표에 그대로 있다.
    _old_commit(source)
    exported = tmp_path / "export"
    StoreArchive(source).export_to(exported)
    # 옛 보관물로 만든다: related_link 표가 없고, 인용 표에는 옮기기 전의 세 행이 있다.
    manifest = json.loads((exported / MANIFEST_NAME).read_text(encoding="utf-8"))
    citation_lines = [
        json.dumps({"seq": seq, "from_no": DRAFT, "to_no": to_no, "target_ordinal": 2, "at": 7.5})
        for seq, to_no in ((1, RELATED_ONLY), (2, GROUNDS_ONLY), (3, ROLE_BEARING))
    ]
    (exported / f"citation{LINES_SUFFIX}").write_text("\n".join(citation_lines) + "\n", encoding="utf-8")
    _set_rows(manifest, "citation", 3)
    _drop_table(manifest, exported, RELATED_LINK_TABLE)
    (exported / MANIFEST_NAME).write_text(json.dumps(manifest), encoding="utf-8")
    roles = exported / f"citation_role_event{LINES_SUFFIX}"
    roles.write_text(json.dumps({"seq": 1, "citation_seq": 3, "role": "reflection_followup", "at": 8.0}) + "\n",
                     encoding="utf-8")

    target = _open(tmp_path / "target.sqlite3")
    StoreArchive(target).import_from(exported)

    assert _citations(target) == [(DRAFT, GROUNDS_ONLY), (DRAFT, ROLE_BEARING)]
    assert [row[:2] for row in _related(target)] == [(DRAFT, RELATED_ONLY), (DRAFT, ROLE_BEARING)]
    shutil.rmtree(exported)


def _set_rows(manifest: dict, table: str, rows: int) -> None:
    manifest[table]["rows"] = rows


def _drop_table(manifest: dict, directory: Path, table: str) -> None:
    del manifest[table]
    (directory / f"{table}{LINES_SUFFIX}").unlink()


def test_the_rule_alone_sorts_rows_by_commit_answer_and_role() -> None:
    facts = reservation_facts([
        (DRAFT, "answered", {"responses": {"3": "related", "5": "related", "6": "unrelated"}}),
        (DRAFT, "committed", {"item_no": DRAFT}),
        (20, "answered", {"responses": {"3": "related"}}),
        (20, "committed", {"item_no": 20, "cited_nos": [3]}),
    ])
    rows = [CitationRow(1, DRAFT, 3), CitationRow(2, DRAFT, 4), CitationRow(3, DRAFT, 5),
            CitationRow(4, DRAFT, 6), CitationRow(5, 20, 3), CitationRow(6, 99, 3)]

    split = plan_split(rows, facts, role_seqs={3})

    assert [row.seq for row in split.moved] == [1]
    assert [row.seq for row in split.copied] == [3]


def test_an_old_commit_whose_answers_are_sealed_stays_and_says_so(tmp_path: Path, caplog) -> None:  # type: ignore[no-untyped-def]
    """봉인 배치는 답을 페이로드 밖으로 옮긴다 — 가를 수 없는 자리는 조용히 넘기지 않고 warning으로 남는다."""
    path = tmp_path / "store.sqlite3"
    connection = _open(path)
    _event(connection, DRAFT, "answered", {"numbers": [RELATED_ONLY], "sealed_revision": 1})
    _event(connection, DRAFT, "committed", {"item_no": DRAFT})
    _citation(connection, DRAFT, RELATED_ONLY)
    connection.commit()
    connection.close()

    with caplog.at_level("WARNING", logger="lncontext.body.related_link_split"):
        reopened = _open(path)

    assert _citations(reopened) == [(DRAFT, RELATED_ONLY)]
    assert _related(reopened) == []
    assert any("were not split" in record.getMessage() for record in caplog.records)
