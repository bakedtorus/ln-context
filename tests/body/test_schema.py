"""저장 형태 설치의 공개 계약 — 루트 부트스트랩·멱등·형태 보장.

CHECK·UNIQUE는 «저장 형태가 지는 보장»이라 공개 계약의 일부다 — 이 층의
소비자(2b)가 그 위에서 검증을 짜므로, 여기서 무너지면 위층이 조용히 어긋난다.
"""

from __future__ import annotations

import logging
import sqlite3

import pytest
from stage_definition_stage import definition_of

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
    IMPLEMENTATION_ID,
    STRUCTURE_ID,
)
from lncontext.body.item_store import ItemStore
from lncontext.body.product_stages import PRODUCT_DEFINITION, product_process_definition
from lncontext.body.schema import (
    ROOT_ITEM_NO,
    UNRECORDED_RELOCATION_REASON,
    install_schema,
)
from lncontext.body.stage_definition_store import STAGE_DEFINITION_DDL, StageDefinitionStore
from lncontext.store.birth import Birth
from lncontext.store.sqlite_database import open_database


def test_root_node_stands_after_install(item_store: ItemStore) -> None:
    root = item_store.current(ROOT_ITEM_NO)
    assert root is not None
    assert root.stage_tag == product_process_definition().root_tag()
    assert root.ordinal == 1
    assert root.verb == "add"
    assert root.body_digest == ItemStore.digest_of("")


def test_install_is_idempotent(connection: sqlite3.Connection) -> None:
    install_schema(connection)
    install_schema(connection)
    rows = connection.execute(
        "SELECT COUNT(*) FROM item_revision WHERE item_no = ?",
        (ROOT_ITEM_NO,),
    ).fetchone()
    assert rows[0] == 1


def test_a_given_definition_is_not_read_once_the_store_has_its_own(
    connection: sqlite3.Connection,
) -> None:
    """정의는 저장소의 것이다 — 첫 판 뒤에 준 정의는 아무것도 바꾸지 않는다."""
    other = definition_of(("공정", "방향", "끝"))
    install_schema(connection, other)
    assert StageDefinitionStore(connection).latest_no() == 1
    latest = StageDefinitionStore(connection).latest()
    assert latest is not None and latest.definition == PRODUCT_DEFINITION


def test_a_root_of_another_definition_is_loud(connection: sqlite3.Connection) -> None:
    other = definition_of(("공정", "방향", "끝"))
    connection.execute("DELETE FROM stage_definition_revision")
    StageDefinitionStore(connection).append(other, 1.0, None)
    connection.commit()
    with pytest.raises(ValueError, match="different process definition"):
        install_schema(connection)


def test_a_blank_store_takes_the_given_definition_as_its_first_revision() -> None:
    blank = open_database(":memory:")
    definition = definition_of(("공정", "방향", "끝"))
    install_schema(blank, definition)
    latest = StageDefinitionStore(blank).latest()
    assert latest is not None and latest.definition == definition
    root = ItemStore(blank).current(ROOT_ITEM_NO)
    assert root is not None and root.stage_tag == definition.root_id()
    blank.close()


def test_stage_tag_is_storage_bound_to_add_revisions(
    item_store: ItemStore, connection: sqlite3.Connection
) -> None:
    """태그는 항목 불변 속성 ⇒ 수정 판에 태그가 실릴 수 없다."""
    with pytest.raises(sqlite3.IntegrityError):
        item_store.append_revision(
            birth=Birth(9_001),
            item_no=7,
            verb="modify",
            gist="요지",
            body="본문",
            body_digest=ItemStore.digest_of("본문"),
            captured_at=1.0,
            stage_tag=IMPLEMENTATION_ID,
            knot_ref=3,
        )


def test_revision_ordinal_pair_is_unique(
    connection: sqlite3.Connection,
) -> None:
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO item_revision (birth, item_no, ordinal, verb, gist,"
            " body, body_digest, captured_at) VALUES"
            " (5, ?, 1, 'add', '', '', X'00', 1.0)",
            (ROOT_ITEM_NO,),
        )


def test_supersede_without_a_ground_knot_is_rejected_by_storage(
    connection: sqlite3.Connection,
) -> None:
    """대체는 매듭 경유로만 — 저장 형태가 검증과 이중으로 진다."""
    with pytest.raises(sqlite3.IntegrityError):
        connection.execute(
            "INSERT INTO parallel (from_no, to_no, attr, ground_knot, at)"
            " VALUES (7, 2, 'supersedes', NULL, 1.0)"
        )


def test_a_retag_revision_must_carry_both_a_tag_and_a_reason(
    item_store: ItemStore,
) -> None:
    """재분류 판의 두 칸은 저장 형태가 진다 — 태그 필수 · 사유 필수.

    태그 없는 재분류는 아무것도 재분류하지 않고, 사유 없는 재분류는 «왜 성격이
    바뀌었나»를 영영 비운다. 둘 다 조용히 통과하면 이력이 거짓을 말한다.
    """
    for missing in ("stage_tag", "note"):
        with pytest.raises(sqlite3.IntegrityError):
            item_store.append_revision(
                birth=Birth(9_100 + len(missing)),
                item_no=11,
                verb="retag",
                gist="요지",
                body="본문",
                body_digest=ItemStore.digest_of("본문"),
                captured_at=1.0,
                stage_tag=None if missing == "stage_tag" else IMPLEMENTATION_ID,
                note=None if missing == "note" else "사유",
            )


def test_a_reason_cannot_ride_on_any_other_verb(
    item_store: ItemStore,
) -> None:
    # 사유 칸을 다른 판에도 열어 두면 «어느 판의 사유인가»가 흐려진다.
    with pytest.raises(sqlite3.IntegrityError):
        item_store.append_revision(
            birth=Birth(9_200),
            item_no=12,
            verb="add",
            gist="요지",
            body="본문",
            body_digest=ItemStore.digest_of("본문"),
            captured_at=1.0,
            stage_tag=CONCEPT_ID,
            note="추가 판에 붙인 사유",
        )


def _with_first_revision(connection: sqlite3.Connection) -> None:
    """옮긴 저장소의 첫 판 — 형태의 상향은 글자를 식별자로 옮긴 뒤에 돈다."""
    connection.executescript(STAGE_DEFINITION_DDL)
    StageDefinitionStore(connection).append(PRODUCT_DEFINITION, 1.0, None)
    connection.commit()


def test_an_older_store_is_upgraded_in_place_without_losing_a_row() -> None:
    """★옛 저장소는 **상향된다** — 안 그러면 새 문이 옛 저장소에서만 죽는다.

    ``CREATE TABLE IF NOT EXISTS`` 는 이미 선 표에 닿지 못하므로, 상향 없이는
    첫 재분류가 ``IntegrityError`` 로 터진다(설계된 거절이 아니라 사고 · dogfood
    저장소가 바로 그 자리다). 상향은 **멱등**이고 행을 하나도 잃지 않는다.
    """
    old = open_database(":memory:")
    # 상향 전 형태를 손으로 세운다 — 동사 셋·``note`` 칸 없음.
    old.executescript(
        "CREATE TABLE item_revision ("
        " birth INTEGER PRIMARY KEY, item_no INTEGER NOT NULL,"
        " ordinal INTEGER NOT NULL, verb TEXT NOT NULL"
        "   CHECK (verb IN ('add', 'modify', 'delete')),"
        " stage_id TEXT CHECK (verb = 'add' OR stage_id IS NULL),"
        " gist TEXT NOT NULL, body TEXT NOT NULL, body_digest BLOB NOT NULL,"
        " knot_ref INTEGER, disposition TEXT, captured_at REAL NOT NULL,"
        " actor TEXT, UNIQUE (item_no, ordinal));"
    )
    old.execute(
        "INSERT INTO item_revision (birth, item_no, ordinal, verb, stage_id,"
        " gist, body, body_digest, captured_at, actor)"
        " VALUES (7, 3, 1, 'add', ?, '옛 요지', '옛 본문', X'00', 5.0,"
        " '옛 행위자')",
        (CONCEPT_ID,),
    )
    _with_first_revision(old)

    install_schema(old)
    install_schema(old)  # 멱등 — 두 번째는 상향할 것이 없다.

    store = ItemStore(old)
    survivor = store.head(3)
    assert survivor is not None
    assert (survivor.gist, survivor.body) == ("옛 요지", "옛 본문")
    assert (survivor.stage_tag, survivor.actor) == (CONCEPT_ID, "옛 행위자")
    assert survivor.note is None
    assert survivor.caller_key is None, "옛 판은 호출자를 남기지 않았다"
    assert store.current(ROOT_ITEM_NO) is not None, "루트도 함께 선다"
    # 상향된 표는 재분류를 받는다(상향의 목적).
    retagged = store.append_revision(
        birth=Birth(9_300),
        item_no=3,
        verb="retag",
        gist="옛 요지",
        body="옛 본문",
        body_digest=ItemStore.digest_of("옛 본문"),
        captured_at=6.0,
        stage_tag=STRUCTURE_ID,
        note="제자리가 밝혀졌다",
    )
    assert retagged.ordinal == 2
    # 표를 다시 세웠으니 그 표의 색인도 되서 있어야 한다.
    indexes = {
        str(row[0])
        for row in old.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
            " AND tbl_name = 'item_revision'"
        ).fetchall()
    }
    assert {
        "item_revision_by_item",
        "item_revision_by_digest",
        "item_revision_by_knot",
    } <= indexes
    old.close()


def test_a_store_without_the_caller_column_gains_it_by_add_column() -> None:
    """판 열의 호출자 칸은 **덧붙이기**로 온다 — 행을 옮기지 않고 옛 판은 비어 있다.

    바로 앞 형태(지금 DDL 에서 ``caller_key`` 만 없는 표)를 칸을 떨궈 재현한다.
    """
    old = open_database(":memory:")
    install_schema(old)
    store = ItemStore(old)
    store.append_revision(
        birth=Birth(9_100), item_no=4, verb="add", gist="칸 전의 요지",
        body="칸 전의 본문", body_digest=ItemStore.digest_of("칸 전의 본문"),
        captured_at=5.0, actor="Writer", stage_tag=CONCEPT_ID,
    )
    old.commit()
    old.execute("ALTER TABLE item_revision DROP COLUMN caller_key")
    rowids_before = old.execute(
        "SELECT rowid, birth FROM item_revision ORDER BY birth"
    ).fetchall()

    install_schema(old)
    install_schema(old)  # 멱등

    columns = [str(row[1]) for row in old.execute("PRAGMA table_info(item_revision)")]
    assert columns[-1] == "caller_key", "ADD COLUMN 은 맨 뒤에 붙고 새 DDL 도 같은 자리다"
    assert old.execute(
        "SELECT rowid, birth FROM item_revision ORDER BY birth"
    ).fetchall() == rowids_before, "행을 옮기지 않는다"
    before = store.head(4)
    assert before is not None
    assert (before.actor, before.caller_key) == ("Writer", None)
    after = store.append_revision(
        birth=Birth(9_200), item_no=4, verb="retag", gist="칸 전의 요지",
        body="칸 전의 본문", body_digest=ItemStore.digest_of("칸 전의 본문"),
        captured_at=6.0, actor="아무 이름", stage_tag=STRUCTURE_ID,
        note="구조설계였다", caller_key="claude:s1/agent:a1",
    )
    assert after.caller_key == "claude:s1/agent:a1"
    stored = store.revision_at(4, 2)
    assert stored is not None
    assert (stored.actor, stored.caller_key) == ("아무 이름", "claude:s1/agent:a1")
    root = store.current(ROOT_ITEM_NO)
    assert root is not None and root.caller_key is None, "루트 판은 비어 있다"
    old.close()


def test_an_older_migration_table_gains_the_cause_column() -> None:
    """★이행 사건 열도 상향된다 — 2026-08-13 실 사고가 난 자리다.

    재배치의 신설은 표 **둘**을 바꿨는데(판 열의 ``retag``·``note`` · 이 표의
    ``cause``) 상향이 판 열에만 붙어 있었다. 그래서 dogfood 저장소의 첫 재배치가
    ``no column named cause`` 로 죽었다 — 판 열 상향의 도크가 예견한 바로 그 병이
    옆 표에서 난 것이다. 옛 행의 사유는 **대체이행**으로 채운다(지어낸 값이 아니라
    사실 — 재배치 문이 서기 전의 이행은 대체이행뿐이었다).
    """
    old = open_database(":memory:")
    # 상향 전 형태 — ``cause`` 칸이 없다.
    old.executescript(
        "CREATE TABLE derivation_migration ("
        " seq INTEGER PRIMARY KEY AUTOINCREMENT, child_no INTEGER NOT NULL,"
        " old_parent INTEGER NOT NULL, new_parent INTEGER NOT NULL,"
        " ground_from INTEGER, ground_to INTEGER, at REAL NOT NULL);"
    )
    old.execute(
        "INSERT INTO derivation_migration (child_no, old_parent, new_parent,"
        " ground_from, ground_to, at) VALUES (5, 2, 9, 9, 2, 4.0)"
    )

    install_schema(old)
    install_schema(old)  # 멱등 — 두 번째는 상향할 것이 없다.

    row = old.execute(
        "SELECT child_no, old_parent, new_parent, cause, ground_from,"
        " ground_to, at FROM derivation_migration"
    ).fetchall()
    assert row == [(5, 2, 9, "supersession", 9, 2, 4.0)], "행도 근거도 그대로다"
    # 상향된 표는 재배치 사건을 받는다(상향의 목적) — 사유 칸이 살아 있다.
    old.execute(
        "INSERT INTO derivation_migration (child_no, old_parent, new_parent,"
        " cause, ground_from, ground_to, reason, at)"
        " VALUES (8, 0, 14, 'relocation', NULL, NULL, '제자리를 찾았다', 7.0)"
    )
    causes = [
        str(each[0])
        for each in old.execute(
            "SELECT cause FROM derivation_migration ORDER BY seq"
        ).fetchall()
    ]
    assert causes == ["supersession", "relocation"]
    indexes = {
        str(each[0])
        for each in old.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
            " AND tbl_name = 'derivation_migration'"
        ).fetchall()
    }
    assert "derivation_migration_by_child" in indexes, "표를 다시 세우면 색인도"
    old.close()


def test_an_older_migration_table_gains_the_reason_column() -> None:
    """★재배치 사유 칸의 상향 — 옛 재배치 행은 고정 문구로 채워진다.

    사유가 두 갈래 모두 필수가 되면서 저장 형태에 «재배치 ⇔ 사유 있음» CHECK가
    섰다. 그 CHECK는 옛 저장소의 재배치 행을 그대로 옮기면 **거짓이 되어 상향
    자체가 실패**하고 저장소가 안 열린다. 사유를 지어낼 수도 없으므로 «그 시절엔
    묻지 않았다»는 사실을 표기로 남긴다 — 그리고 그 자리를 몇 행 채웠는지 로그가
    말한다(조용한 채움은 지어낸 사유와 구별되지 않는다).
    """
    old = open_database(":memory:")
    # 상향 전 형태 — ``cause`` 는 있고 ``reason`` 만 없다.
    old.executescript(
        "CREATE TABLE derivation_migration ("
        " seq INTEGER PRIMARY KEY AUTOINCREMENT, child_no INTEGER NOT NULL,"
        " old_parent INTEGER NOT NULL, new_parent INTEGER NOT NULL,"
        " cause TEXT NOT NULL, ground_from INTEGER, ground_to INTEGER,"
        " at REAL NOT NULL);"
    )
    old.executescript(
        "INSERT INTO derivation_migration (child_no, old_parent, new_parent,"
        " cause, ground_from, ground_to, at)"
        " VALUES (5, 2, 9, 'supersession', 9, 2, 4.0),"
        "        (6, 2, 3, 'relocation', NULL, NULL, 5.0);"
    )

    install_schema(old)
    install_schema(old)  # 멱등 — 두 번째는 상향할 것이 없다.

    rows = old.execute(
        "SELECT child_no, cause, reason FROM derivation_migration"
        " ORDER BY seq"
    ).fetchall()
    assert rows == [
        (5, "supersession", None),
        (6, "relocation", UNRECORDED_RELOCATION_REASON),
    ]
    # 상향된 표는 사유를 실은 재배치를 받고, 빈 사유는 CHECK가 막는다.
    old.execute(
        "INSERT INTO derivation_migration (child_no, old_parent, new_parent,"
        " cause, ground_from, ground_to, reason, at)"
        " VALUES (7, 0, 14, 'relocation', NULL, NULL, '제자리를 찾았다', 8.0)"
    )
    with pytest.raises(sqlite3.IntegrityError):
        old.execute(
            "INSERT INTO derivation_migration (child_no, old_parent,"
            " new_parent, cause, ground_from, ground_to, reason, at)"
            " VALUES (8, 0, 14, 'relocation', NULL, NULL, NULL, 9.0)"
        )
    with pytest.raises(sqlite3.IntegrityError):
        old.execute(
            "INSERT INTO derivation_migration (child_no, old_parent,"
            " new_parent, cause, ground_from, ground_to, reason, at)"
            " VALUES (9, 0, 14, 'supersession', 14, 0, '있으면 안 된다', 9.0)"
        )
    indexes = {
        str(each[0])
        for each in old.execute(
            "SELECT name FROM sqlite_master WHERE type = 'index'"
            " AND tbl_name = 'derivation_migration'"
        ).fetchall()
    }
    assert "derivation_migration_by_child" in indexes, "표를 다시 세우면 색인도"
    old.close()


def test_the_reason_upgrade_says_how_many_rows_it_filled(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """채운 건수를 로그가 말한다 — 조용한 채움은 지어낸 사유와 구별되지 않는다."""
    old = open_database(":memory:")
    old.executescript(
        "CREATE TABLE derivation_migration ("
        " seq INTEGER PRIMARY KEY AUTOINCREMENT, child_no INTEGER NOT NULL,"
        " old_parent INTEGER NOT NULL, new_parent INTEGER NOT NULL,"
        " cause TEXT NOT NULL, ground_from INTEGER, ground_to INTEGER,"
        " at REAL NOT NULL);"
        "INSERT INTO derivation_migration (child_no, old_parent, new_parent,"
        " cause, ground_from, ground_to, at)"
        " VALUES (6, 2, 3, 'relocation', NULL, NULL, 5.0),"
        "        (7, 2, 4, 'relocation', NULL, NULL, 6.0);"
    )

    with caplog.at_level(logging.INFO, logger="lncontext.body.schema"):
        install_schema(old)

    said = " ".join(record.getMessage() for record in caplog.records)
    assert "2 old relocations" in said
    assert UNRECORDED_RELOCATION_REASON in said
    old.close()


def test_both_tables_upgrade_in_one_open() -> None:
    """★두 상향이 **한 번의 기동에서 함께** 돈다 — 반만 올라가면 병이 남는다.

    앞의 상향이 참이라고 뒤를 건너뛰면(or 단락) 저장소가 반만 새 형태가 되고,
    다음 문에서 같은 죽음이 되살아난다.
    """
    old = open_database(":memory:")
    old.executescript(
        "CREATE TABLE item_revision ("
        " birth INTEGER PRIMARY KEY, item_no INTEGER NOT NULL,"
        " ordinal INTEGER NOT NULL, verb TEXT NOT NULL"
        "   CHECK (verb IN ('add', 'modify', 'delete')),"
        " stage_id TEXT CHECK (verb = 'add' OR stage_id IS NULL),"
        " gist TEXT NOT NULL, body TEXT NOT NULL, body_digest BLOB NOT NULL,"
        " knot_ref INTEGER, disposition TEXT, captured_at REAL NOT NULL,"
        " actor TEXT, UNIQUE (item_no, ordinal));"
        "CREATE TABLE derivation_migration ("
        " seq INTEGER PRIMARY KEY AUTOINCREMENT, child_no INTEGER NOT NULL,"
        " old_parent INTEGER NOT NULL, new_parent INTEGER NOT NULL,"
        " ground_from INTEGER, ground_to INTEGER, at REAL NOT NULL);"
    )

    _with_first_revision(old)
    install_schema(old)

    revision_columns = {
        str(column[1])
        for column in old.execute("PRAGMA table_info(item_revision)")
    }
    migration_columns = {
        str(column[1])
        for column in old.execute("PRAGMA table_info(derivation_migration)")
    }
    assert "note" in revision_columns, "판 열이 올랐다"
    assert "cause" in migration_columns, "이행 사건 열도 함께 올랐다"
    old.close()


def test_a_shape_that_does_not_match_is_loud_at_open() -> None:
    """★기동이 형태를 대조한다 — 빠뜨린 상향은 «몇 시간 뒤 어떤 문»이 아니라 여기서.

    2026-08-13 사고의 형태는 «상향 함수가 표마다 개별이라 하나를 빠뜨려도
    조용하다»였다. 검사가 서면 같은 빠뜨림이 기동 즉시, **어느 표의 어느 칸**인지
    까지 말하며 뜬다(결정 — 규칙 14의 «선행조건은 기억을 요구하지 않는다»).
    """
    stale = open_database(":memory:")
    install_schema(stale)
    # 상향이 닿지 못한 표 하나를 손으로 만든다(칸 하나가 없는 옛 형태).
    stale.executescript(
        "DROP TABLE citation;\n"
        "CREATE TABLE citation (seq INTEGER PRIMARY KEY AUTOINCREMENT,"
        " from_no INTEGER NOT NULL, to_no INTEGER NOT NULL,"
        " at REAL NOT NULL);"
    )

    with pytest.raises(RuntimeError) as raised:
        install_schema(stale)

    message = str(raised.value)
    assert "citation" in message
    assert "target_ordinal" in message, "없는 칸을 이름으로 말한다"
    stale.close()


def test_an_unknown_column_is_loud_too() -> None:
    """잉여도 raise — «새 코드가 만든 저장소를 옛 코드로 열었다»의 신호다."""
    ahead = open_database(":memory:")
    install_schema(ahead)
    ahead.executescript("ALTER TABLE citation ADD COLUMN 미래의_칸 TEXT;")

    with pytest.raises(RuntimeError) as raised:
        install_schema(ahead)

    assert "미래의_칸" in str(raised.value)
    ahead.close()


def test_schema_survives_a_fresh_database() -> None:
    fresh = open_database(":memory:")
    install_schema(fresh)
    assert (
        ItemStore(fresh).current(ROOT_ITEM_NO) is not None
    ), "루트는 설치의 산출이다(§2.3)"
    fresh.close()
