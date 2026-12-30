"""보관의 공개 계약 — 왕복이 백업을 증명한다.

과녁 넷: 1) 내보낸 것을 빈 저장소에 부으면 **같은 것이 나온다**(왕복) 2) 같은
저장소를 두 번 내보내면 **바이트가 같다**(결정론 — diff가 실제 변화만 말한다)
3) 형태가 어긋난 보관물은 **이름을 대며 거절**된다 4) 비어 있지 않은 저장소에는
붓지 않는다.
"""

from __future__ import annotations

import json
import sqlite3
import logging
from pathlib import Path
from typing import Any, Iterator

import pytest

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
    GENERATION_ID,
    REFLECTION_ID,
)
from lncontext.archive.archive_manifest import MANIFEST_NAME, ArchiveManifest
from lncontext.archive.store_archive import LINES_SUFFIX, StoreArchive
from lncontext.body.citation_role_store import CitationRoleStore
from lncontext.body.edge_store import EdgeStore
from lncontext.body.item_store import ItemStore
from lncontext.body.product_stages import product_process_definition
from lncontext.body.projection import Projection
from lncontext.body.reflection_closure import ReflectionClosure
from lncontext.body.schema import (
    TREE_STATE_TABLE,
    TREE_STATE_WATERMARK_TABLE,
    expected_shape,
    install_schema,
)
from lncontext.body.tree_state_table import TreeStateTable
from lncontext.store.birth import Birth
from lncontext.store.sqlite_database import open_database


@pytest.fixture
def stocked(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    """항목 둘·간선 몇의 저장소 하나 — 파일이라야 두 연결이 같은 것을 본다."""
    opened = open_database(str(tmp_path / "store.sqlite3"))
    install_schema(opened)
    items = ItemStore(opened)
    for number, (gist, body, tag) in enumerate(
        [
            ("첫 요지", "첫 본문이다.", GENERATION_ID),
            ("둘째 요지", "둘째 본문이다 — 줄바꿈\n과 «따옴표»가 있다.", CONCEPT_ID),
        ],
        start=1,
    ):
        items.append_revision(
            birth=Birth(1_000 + number),
            item_no=number,
            verb="add",
            gist=gist,
            body=body,
            body_digest=ItemStore.digest_of(body),
            captured_at=float(number),
            stage_tag=tag,
            actor="시험",
        )
    opened.executescript(
        "INSERT INTO derivation (item_no, born_parent, current_parent)"
        " VALUES (1, 0, 0), (2, 1, 1);\n"
        "INSERT INTO citation (from_no, to_no, target_ordinal, at)"
        " VALUES (2, 1, 1, 3.0);\n"
        "INSERT INTO derivation_migration (child_no, old_parent, new_parent,"
        " cause, ground_from, ground_to, reason, at)"
        " VALUES (2, 0, 1, 'relocation', NULL, NULL, '자리를 잘못 봤다', 4.0);\n"
        "INSERT INTO reservation_event (res_no, kind, at, payload)"
        " VALUES (3, 'opened', 5.0, '{\"질의\": \"한글 payload\"}');\n"
    )
    # 손으로 눕힌 사건이라 파생 상태 표가 뒤져 있다 — 폼이 했을 일을 대신 세운다.
    edges = EdgeStore(opened)
    closure = ReflectionClosure(
        items, edges, CitationRoleStore(opened), product_process_definition()
    )
    TreeStateTable(opened, Projection(items, edges, closure)).rebuild()
    opened.commit()
    yield opened
    opened.close()


def _fresh(path: Path) -> sqlite3.Connection:
    opened = open_database(str(path))
    install_schema(opened)
    return opened


def _dump(connection: sqlite3.Connection) -> dict:
    """**보관되는 표** 전체를 비교 가능한 값으로 — 왕복의 «같은가»가 이것이다.

    파생 상태 표는 보관 대상이 아니라 여기 없다 — 사건에서
    다시 서는 것이므로 왕복의 과녁도 «같은 행»이 아니라 «다시 섰는가»이고,
    그건 아래 전용 시험이 본다.
    """
    out = {}
    for table in sorted(expected_shape()):
        rows = connection.execute(f"SELECT * FROM {table}").fetchall()
        out[table] = sorted(repr(row) for row in rows)
    return out


def test_a_round_trip_loses_nothing(stocked: Any, tmp_path: Path) -> None:
    """★내보내고 빈 저장소에 부으면 같은 것이 나온다 — 이것이 백업의 증명이다."""
    directory = tmp_path / "archive"
    before = _dump(stocked)

    StoreArchive(stocked).export_to(directory)
    restored = _fresh(tmp_path / "restored.sqlite3")
    manifest = StoreArchive(restored).import_from(directory)

    from lncontext.body.store_identity import StoreIdentity

    source_identity = StoreIdentity.read(stocked)
    restored_identity = StoreIdentity.read(restored)
    assert restored_identity.store_id == source_identity.store_id
    assert restored_identity.incarnation != source_identity.incarnation
    after = _dump(restored)
    assert after.pop("store_identity") != before.pop("store_identity")
    assert after == before, "왕복에서 사건과 영수증을 잃지 않는다"
    assert manifest.tables["item_revision"].rows == 3, "루트 + 항목 둘"
    # ★형태가 늘면 보관물이 **저절로** 따라간다(형태의 출처가 하나이므로) —
    # 재배치 사유 칸이 그 자리에 실려 왕복에서 살아 오는 것을 못박는다.
    assert "reason" in manifest.tables["derivation_migration"].columns
    assert restored.execute(
        "SELECT reason FROM derivation_migration"
    ).fetchall() == [("자리를 잘못 봤다",)]
    restored.close()


def test_an_old_changed_verdict_survives_the_round_trip(
    stocked: Any, tmp_path: Path
) -> None:
    """옛 저장의 changed 판은 저장 어휘다 — 백업 왕복이 그대로 붓는다."""
    ItemStore(stocked).append_revision(
        birth=Birth(1_100),
        item_no=3,
        verb="add",
        gist="옛 결론",
        body="방향이 바뀌었다.",
        body_digest=ItemStore.digest_of("방향이 바뀌었다."),
        captured_at=6.0,
        stage_tag=REFLECTION_ID,
        disposition="changed",
        actor="시험",
    )
    stocked.commit()
    directory = tmp_path / "archive"

    StoreArchive(stocked).export_to(directory)
    restored = _fresh(tmp_path / "restored.sqlite3")
    StoreArchive(restored).import_from(directory)

    assert restored.execute(
        "SELECT disposition FROM item_revision WHERE item_no = 3"
    ).fetchall() == [("changed",)]
    restored.close()


def test_the_derived_state_table_is_archived_and_trusted_after_import(
    stocked: Any, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """파생 상태 표도 실리고, 워터마크가 맞으면 되붓기가 다시 세우지 않는다."""
    directory = tmp_path / "archive"
    manifest = StoreArchive(stocked).export_to(directory)
    assert TREE_STATE_TABLE in manifest.tables
    assert TREE_STATE_WATERMARK_TABLE in manifest.tables
    assert (directory / f"{TREE_STATE_TABLE}{LINES_SUFFIX}").exists()

    restored = _fresh(tmp_path / "restored.sqlite3")
    with caplog.at_level(logging.INFO, logger="lncontext"):
        StoreArchive(restored).import_from(directory)
    assert "rebuilding it" not in caplog.text
    assert "전량 재구축" not in caplog.text
    rows = {
        int(row[0]): str(row[1])
        for row in restored.execute(
            f"SELECT item_no, state FROM {TREE_STATE_TABLE}"
        )
    }
    assert set(rows) == {0, 1, 2}
    watermark = restored.execute(
        f"SELECT birth, migration_seq, parallel_seq"
        f" FROM {TREE_STATE_WATERMARK_TABLE}"
    ).fetchone()
    assert watermark == (1_002, 1, 0)
    restored.close()


def test_a_skewed_archived_watermark_is_loud_and_rebuilt_on_import(
    stocked: Any, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """보관물의 워터마크가 사건 열과 어긋나면 되붓기가 오류 로그와 함께 다시 세운다."""
    directory = tmp_path / "archive"
    StoreArchive(stocked).export_to(directory)
    lines = directory / f"{TREE_STATE_WATERMARK_TABLE}{LINES_SUFFIX}"
    record = json.loads(lines.read_text(encoding="utf-8").strip())
    record["birth"] = 1
    lines.write_text(json.dumps(record, sort_keys=True) + "\n", encoding="utf-8")

    restored = _fresh(tmp_path / "restored.sqlite3")
    with caplog.at_level(logging.ERROR, logger="lncontext"):
        StoreArchive(restored).import_from(directory)
    assert "disagrees with" in caplog.text
    watermark = restored.execute(
        f"SELECT birth, migration_seq, parallel_seq"
        f" FROM {TREE_STATE_WATERMARK_TABLE}"
    ).fetchone()
    assert watermark == (1_002, 1, 0)
    restored.close()


def test_exporting_twice_gives_identical_bytes(
    stocked: Any, tmp_path: Path
) -> None:
    """★결정론 — 흔들리면 매 커밋이 통째로 바뀐 것처럼 보여 텍스트의 값이 사라진다."""
    first, second = tmp_path / "a", tmp_path / "b"
    StoreArchive(stocked).export_to(first)
    StoreArchive(stocked).export_to(second)

    for path in sorted(first.iterdir()):
        assert path.read_bytes() == (second / path.name).read_bytes(), path.name
    # 명세에는 시각이 없다 — «언제»는 커밋이 알고, 있으면 결정론이 깨진다.
    assert "at" not in json.loads((first / MANIFEST_NAME).read_text(encoding="utf-8"))


def test_the_export_is_readable_text(stocked: Any, tmp_path: Path) -> None:
    """한 줄이 한 행이고 한글은 한글로 — diff가 사람에게 말해야 한다."""
    directory = tmp_path / "archive"
    StoreArchive(stocked).export_to(directory)

    lines = (directory / "item_revision.jsonl").read_text(
        encoding="utf-8"
    ).splitlines()
    assert len(lines) == 3
    record = json.loads(lines[-1])
    assert record["gist"] == "둘째 요지"
    assert "«따옴표»" in record["body"], "이스케이프하지 않는다"
    assert record["body_digest"] == ItemStore.digest_of(record["body"]).hex()


def test_a_shape_mismatch_is_refused_by_name(
    stocked: Any, tmp_path: Path
) -> None:
    """★형태가 다른 보관물은 이름을 대며 거절 — 어긋난 채 부으면 나중에 터진다."""
    directory = tmp_path / "archive"
    StoreArchive(stocked).export_to(directory)
    manifest = ArchiveManifest.from_json(
        (directory / MANIFEST_NAME).read_text(encoding="utf-8")
    )
    crippled = {
        name: {
            "columns": [c for c in shape.columns if c != "cause"],
            "rows": shape.rows,
        }
        for name, shape in manifest.tables.items()
    }
    (directory / MANIFEST_NAME).write_text(
        json.dumps(crippled, ensure_ascii=False), encoding="utf-8"
    )

    restored = _fresh(tmp_path / "restored.sqlite3")
    with pytest.raises(RuntimeError) as raised:
        StoreArchive(restored).import_from(directory)

    message = str(raised.value)
    assert "derivation_migration" in message
    assert "cause" in message
    restored.close()


def test_a_populated_store_is_not_poured_into(
    stocked: Any, tmp_path: Path
) -> None:
    """비어 있지 않으면 거절 — 무엇을 남기고 덮을지는 조용히 고를 수 없다."""
    directory = tmp_path / "archive"
    StoreArchive(stocked).export_to(directory)

    with pytest.raises(RuntimeError) as raised:
        StoreArchive(stocked).import_from(directory)

    assert "is not empty" in str(raised.value)
    assert "item_revision" in str(raised.value)


def test_the_root_row_alone_still_counts_as_empty(
    stocked: Any, tmp_path: Path
) -> None:
    """설치가 심은 루트 한 줄은 «내용»이 아니다 — 갓 만든 저장소는 비어 있다."""
    directory = tmp_path / "archive"
    StoreArchive(stocked).export_to(directory)
    restored = _fresh(tmp_path / "restored.sqlite3")

    StoreArchive(restored).import_from(directory)  # 거절되지 않는다

    assert restored.execute(
        "SELECT COUNT(*) FROM item_revision"
    ).fetchone()[0] == 3
    restored.close()


# ------------------------------------------------- 복구 병합의 표 둘


def test_a_backup_from_before_the_recovery_tables_pours_with_them_empty(
    stocked: Any, tmp_path: Path
) -> None:
    """옛 보관물에 복구 표가 없는 것은 «복구가 없었다»다 — 차이가 아니라 빈 표다."""
    from lncontext.body.schema import RECOVERY_TABLES

    directory = tmp_path / "archive"
    StoreArchive(stocked).export_to(directory)
    manifest = ArchiveManifest.from_json(
        (directory / MANIFEST_NAME).read_text(encoding="utf-8")
    )
    assert set(RECOVERY_TABLES) <= set(manifest.tables)  # 새 보관물은 싣는다
    older = {
        name: {"columns": list(shape.columns), "rows": shape.rows}
        for name, shape in manifest.tables.items()
        if name not in RECOVERY_TABLES
    }
    (directory / MANIFEST_NAME).write_text(
        json.dumps(older, ensure_ascii=False), encoding="utf-8"
    )
    for name in RECOVERY_TABLES:
        (directory / f"{name}{LINES_SUFFIX}").unlink()

    restored = _fresh(tmp_path / "restored.sqlite3")
    StoreArchive(restored).import_from(directory)

    for name in RECOVERY_TABLES:
        assert restored.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] == 0
    assert _dump(restored)["item_revision"] == _dump(stocked)["item_revision"]
    restored.close()


def test_a_recovery_table_with_different_columns_is_still_refused(
    stocked: Any, tmp_path: Path
) -> None:
    """부재만 너그럽다 — 표가 있는데 칸이 다르면 종전대로 이름을 대며 거절한다."""
    from lncontext.body.schema import RECOVERY_RECEIPT_TABLE

    directory = tmp_path / "archive"
    StoreArchive(stocked).export_to(directory)
    manifest = ArchiveManifest.from_json(
        (directory / MANIFEST_NAME).read_text(encoding="utf-8")
    )
    crippled = {
        name: {
            "columns": [
                c for c in shape.columns
                if not (name == RECOVERY_RECEIPT_TABLE and c == "plan_digest")
            ],
            "rows": shape.rows,
        }
        for name, shape in manifest.tables.items()
    }
    (directory / MANIFEST_NAME).write_text(
        json.dumps(crippled, ensure_ascii=False), encoding="utf-8"
    )

    restored = _fresh(tmp_path / "restored.sqlite3")
    with pytest.raises(RuntimeError) as raised:
        StoreArchive(restored).import_from(directory)
    assert RECOVERY_RECEIPT_TABLE in str(raised.value)
    assert "plan_digest" in str(raised.value)
    restored.close()


# ------------------------------------------------- 판의 호출자 칸


def _with_a_caller(stocked: sqlite3.Connection) -> None:
    ItemStore(stocked).append_revision(
        birth=Birth(1_003), item_no=3, verb="add", gist="셋째 요지",
        body="셋째 본문", body_digest=ItemStore.digest_of("셋째 본문"),
        captured_at=6.0, stage_tag=CONCEPT_ID, actor="아무 이름",
        caller_key="claude:s1/agent:a1",
    )
    stocked.execute(
        "INSERT INTO derivation (item_no, born_parent, current_parent) VALUES (3, 1, 1)"
    )
    stocked.commit()


def test_the_caller_key_survives_the_round_trip_verbatim(
    stocked: Any, tmp_path: Path
) -> None:
    _with_a_caller(stocked)
    directory = tmp_path / "archive"
    StoreArchive(stocked).export_to(directory)
    manifest = ArchiveManifest.from_json(
        (directory / MANIFEST_NAME).read_text(encoding="utf-8")
    )
    assert "caller_key" in manifest.tables["item_revision"].columns

    restored = _fresh(tmp_path / "restored.sqlite3")
    StoreArchive(restored).import_from(directory)

    assert _dump(restored)["item_revision"] == _dump(stocked)["item_revision"]
    poured = ItemStore(restored).head(3)
    assert poured is not None
    assert (poured.actor, poured.caller_key) == ("아무 이름", "claude:s1/agent:a1")
    restored.close()


def test_a_backup_from_before_the_caller_key_pours_with_it_empty(
    stocked: Any, tmp_path: Path
) -> None:
    """옛 보관물의 판은 호출자를 남기지 않았다 — 칸이 없어도 붓고, 칸은 NULL 이다."""
    directory = tmp_path / "archive"
    StoreArchive(stocked).export_to(directory)
    manifest = json.loads((directory / MANIFEST_NAME).read_text(encoding="utf-8"))
    manifest["item_revision"]["columns"] = [
        name for name in manifest["item_revision"]["columns"] if name != "caller_key"
    ]
    (directory / MANIFEST_NAME).write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )
    lines = directory / f"item_revision{LINES_SUFFIX}"
    older = []
    for line in lines.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        record.pop("caller_key")
        older.append(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    lines.write_text("".join(older), encoding="utf-8")

    restored = _fresh(tmp_path / "restored.sqlite3")
    StoreArchive(restored).import_from(directory)

    assert restored.execute(
        "SELECT COUNT(*) FROM item_revision WHERE caller_key IS NOT NULL"
    ).fetchone()[0] == 0
    assert _dump(restored)["item_revision"] == _dump(stocked)["item_revision"]
    restored.close()


def test_a_backup_with_the_old_role_premise_pours_it_as_probe(
    stocked: Any, tmp_path: Path
) -> None:
    """premise 역할을 쓰던 판의 보관물 — 그 행은 probe로 들어오고 행 수는 그대로다.

    그런 보관물을 시험 안에서 만든다: 역할 probe 한 행을 내보낸 뒤 그 줄의 역할을 premise로 바꾼다.
    """
    stocked.execute(
        "INSERT INTO citation_role_event (citation_seq, role, at) VALUES (1, 'probe', 6.0)"
    )
    stocked.commit()
    directory = tmp_path / "archive"
    StoreArchive(stocked).export_to(directory)
    lines = directory / f"citation_role_event{LINES_SUFFIX}"
    old = lines.read_text(encoding="utf-8").replace('"probe"', '"premise"')
    assert '"premise"' in old
    lines.write_text(old, encoding="utf-8")

    restored = _fresh(tmp_path / "restored.sqlite3")
    StoreArchive(restored).import_from(directory)

    rows = restored.execute("SELECT citation_seq, role FROM citation_role_event").fetchall()
    assert [tuple(row) for row in rows] == [(1, "probe")]
    restored.close()
