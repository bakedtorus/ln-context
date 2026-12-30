"""반성 결론 인수의 저장 형태 — 덧붙이는 상향과 옛 코드와의 공존.

상향은 덧붙이기만 한다: 새 표 ``citation_role_event`` · 상태 표의 ``close_basis``
(NULL 허용) · 워터마크의 ``citation_role_seq``·``fold_rule_version``(기본값 0). 이
파일이 재는 것:

- 칸이 없는 옛 저장소를 새 코드가 열면 칸이 붙고 표가 새 규칙으로 다시 선다.
- 옛 코드가 쓰는 SQL(칸을 명시한 읽기·쓰기·워터마크 찍기)이 상향된 저장소에서
  그대로 돈다 — 그리고 옛 코드가 워터마크를 다시 찍으면 규칙 판이 0으로 돌아가
  새 코드가 그 표를 믿지 않고 다시 세운다(읽기에서도, 다음 쓰기에서도).
- 상향 전 저장소에 새 코드가 «따라붙으면»(설치 없는 연결) 역할 사건 표가 없어도
  죽지 않고 훑기로 답한다.
- 보관 왕복이 역할 사건을 나르고, 그 표가 없는 옛 보관물은 빈 표로 받아 다시
  세운다.

옛 코드의 SQL은 그 코드가 실제로 치는 문장을 그대로 옮겨 적었다 — 옛 코드를 이
트리에 들일 수 없으므로(재빌드 대상이 아니다) 그 문장이 계약이다.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path
from typing import Tuple

import pytest
from write_stage import CONCEPT, REFLECTION, STRUCTURE, WriteStage

from lncontext.archive.archive_manifest import MANIFEST_NAME
from lncontext.archive.store_archive import LINES_SUFFIX, StoreArchive
from lncontext.body.body_assembly import attach_body_context, build_body_context
from lncontext.body.register_request import RegisterRequest
from lncontext.body.schema import (
    CITATION_ROLE_EVENT_TABLE,
    TREE_STATE_TABLE,
    TREE_STATE_WATERMARK_TABLE,
    expected_shape,
    install_schema,
)
from lncontext.body.todo_map import TodoMap
from lncontext.body.tree_fold import FOLD_RULE_VERSION
from lncontext.body.tree_state_gate import TreeStateGate
from lncontext.interface_text import CLOSE_BASIS_FOLLOWUP, STATE_RESOLVED
from lncontext.store.sqlite_database import open_database

# 옛 코드가 실제로 치는 문장들(이 기능 이전의 TreeStateTable).
_OLD_STAMP = (
    f"INSERT OR REPLACE INTO {TREE_STATE_WATERMARK_TABLE}"
    " (only_row, birth, migration_seq, parallel_seq) VALUES (1, ?, ?, ?)"
)
_OLD_EVENT_END = (
    "SELECT (SELECT COALESCE(MAX(birth), 0) FROM item_revision),"
    " (SELECT COALESCE(MAX(seq), 0) FROM derivation_migration),"
    " (SELECT COALESCE(MAX(seq), 0) FROM parallel)"
)
_OLD_WATERMARK = (
    "SELECT birth, migration_seq, parallel_seq"
    f" FROM {TREE_STATE_WATERMARK_TABLE} WHERE only_row = 1"
)
_OLD_ROWS = (
    "SELECT item_no, state, close_no, is_open_leaf, child_knot_count,"
    f" successor_no FROM {TREE_STATE_TABLE} ORDER BY item_no"
)
_OLD_WRITE_ROW = (
    f"INSERT OR REPLACE INTO {TREE_STATE_TABLE} (item_no, state, close_no,"
    " is_open_leaf, child_knot_count, successor_no) VALUES (?, ?, ?, ?, ?, ?)"
)


def _taken_over(path: str) -> Tuple[WriteStage, int, int]:
    """파일 저장소 하나 — 결론이 이어받힌 reflection과 그 후속."""
    stage = WriteStage(database_path=path)
    concept = stage.plant("컨셉", CONCEPT)
    *_, integration = stage.ladder(concept)
    reflection = stage.plant("시험 기록", REFLECTION, integration)
    elsewhere = stage.plant("다른 컨셉", CONCEPT)
    reserved = stage.reserve("후속 설계", STRUCTURE, elsewhere)
    followup = stage.register(
        RegisterRequest(
            reservation_no=reserved.reservation_no,
            derivation_ref=elsewhere,
            gist="후속 설계",
            body="후속 설계의 본문",
            stage_tag=STRUCTURE,
            citations=(reflection,),
            followed_up_reflections=(reflection,),
        )
    ).item_no
    return stage, reflection, followup


def _to_old_shape(path: str) -> None:
    """이 기능 이전의 형태로 되돌린다 — 새 표와 새 칸 셋을 걷는다."""
    raw = sqlite3.connect(path)
    try:
        raw.executescript(
            f"DROP TABLE {CITATION_ROLE_EVENT_TABLE};"
            f" ALTER TABLE {TREE_STATE_TABLE} DROP COLUMN close_basis;"
            f" ALTER TABLE {TREE_STATE_WATERMARK_TABLE}"
            " DROP COLUMN citation_role_seq;"
            f" ALTER TABLE {TREE_STATE_WATERMARK_TABLE}"
            " DROP COLUMN fold_rule_version;"
        )
        raw.commit()
    finally:
        raw.close()


def _closure(stage_path: str, reflection: int) -> Tuple[str, object]:
    reopened = build_body_context(stage_path)
    try:
        row = TreeStateGate(reopened).reading("시험").row_of(reflection)
        assert row is not None
        return row.state, row.close_basis
    finally:
        reopened.close()


# ------------------------------------------------------------------ 형태


def test_the_shape_carries_the_role_table_and_the_three_new_columns() -> None:
    shape = expected_shape()
    assert shape[CITATION_ROLE_EVENT_TABLE] == {
        "seq", "citation_seq", "role", "at",
    }
    assert "close_basis" in shape[TREE_STATE_TABLE]
    assert {"citation_role_seq", "fold_rule_version"} <= shape[
        TREE_STATE_WATERMARK_TABLE
    ]


def test_an_old_shaped_store_is_upgraded_additively_and_rebuilt(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = str(tmp_path / "store.sqlite3")
    stage = WriteStage(database_path=path)
    concept = stage.plant("컨셉", CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    stage.ctx.close()
    _to_old_shape(path)
    raw = sqlite3.connect(path)
    before = raw.execute(_OLD_ROWS).fetchall()
    raw.close()

    with caplog.at_level(logging.INFO, logger="lncontext.body"):
        reopened = build_body_context(path)
    try:
        assert "added the reflection follow-up columns" in caplog.text
        assert "fold rule version 0" in caplog.text
        mark = reopened.tree_state().watermark()
        assert mark is not None and mark.fold_rule_version == FOLD_RULE_VERSION
        assert reopened.tree_state().is_fresh() is True
        # 행은 옮겨지지 않았다 — 같은 상태가 새 칸과 함께 다시 섰다.
        rows = {row.item_no: row for row in reopened.tree_state().each()}
        assert [
            (
                row.item_no,
                row.state,
                row.close_no,
                int(row.is_open_leaf),
                row.child_knot_count,
                row.successor_no,
            )
            for row in rows.values()
        ] == [tuple(one) for one in before]
        assert rows[design].close_basis is None
    finally:
        reopened.close()


def test_old_code_statements_still_run_on_an_upgraded_store(tmp_path: Path) -> None:
    """옛 코드는 칸을 명시해 읽고 쓴다 — 새 칸이 있어도 그 문장은 그대로 돈다."""
    path = str(tmp_path / "store.sqlite3")
    stage, reflection, _ = _taken_over(path)
    stage.ctx.close()

    raw = sqlite3.connect(path)
    try:
        assert raw.execute(_OLD_WATERMARK).fetchone() == raw.execute(
            _OLD_EVENT_END
        ).fetchone()
        rows = {row[0]: row for row in raw.execute(_OLD_ROWS).fetchall()}
        assert rows[reflection][1] == STATE_RESOLVED
    finally:
        raw.close()


def test_a_watermark_stamped_by_old_code_makes_new_readers_rebuild(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """옛 코드가 사슬을 옛 규칙으로 고쳐 쓰고 워터마크를 찍은 자리.

    옛 규칙은 결론 인수를 모르므로 그 reflection을 open으로 되돌려 쓴다. 옛
    워터마크 문장은 새 두 칸을 모르니 그 칸이 기본값 0으로 돌아가고, 새 코드의
    다음 읽기가 «옛 규칙의 표»를 보고 다시 세운다.
    """
    path = str(tmp_path / "store.sqlite3")
    stage, reflection, _ = _taken_over(path)
    stage.ctx.close()

    raw = sqlite3.connect(path)
    try:
        raw.execute(_OLD_WRITE_ROW, (reflection, "open", None, 1, 0, None))
        raw.execute(_OLD_STAMP, raw.execute(_OLD_EVENT_END).fetchone())
        raw.commit()
        assert raw.execute(
            f"SELECT citation_role_seq, fold_rule_version FROM"
            f" {TREE_STATE_WATERMARK_TABLE}"
        ).fetchone() == (0, 0)
    finally:
        raw.close()

    attached = attach_body_context(path)
    try:
        with caplog.at_level(logging.ERROR, logger="lncontext.body"):
            row = TreeStateGate(attached).reading("시험").row_of(reflection)
        assert "the table lags the events" in caplog.text
        assert row is not None
        assert (row.state, row.close_basis) == (
            STATE_RESOLVED, CLOSE_BASIS_FOLLOWUP,
        )
    finally:
        attached.close()


def test_a_new_write_after_an_old_stamp_rebuilds_instead_of_refreshing_chains(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """옛 규칙의 표 위에 사슬 몇 개만 고치고 최신 표식을 찍으면 낡은 행이 세탁된다."""
    path = str(tmp_path / "store.sqlite3")
    stage, reflection, _ = _taken_over(path)
    stage.ctx.close()
    raw = sqlite3.connect(path)
    try:
        raw.execute(_OLD_WRITE_ROW, (reflection, "open", None, 1, 0, None))
        raw.execute(_OLD_STAMP, raw.execute(_OLD_EVENT_END).fetchone())
        raw.commit()
    finally:
        raw.close()

    writer = WriteStage(database_path=path)
    # 재설치가 이미 규칙 판을 보고 다시 세웠다 — 같은 병을 쓰기 쪽에서 재려면
    # 설치 뒤에 옛 찍기를 한 번 더 재현한다.
    raw = sqlite3.connect(path)
    try:
        raw.execute(_OLD_WRITE_ROW, (reflection, "open", None, 1, 0, None))
        raw.execute(_OLD_STAMP, raw.execute(_OLD_EVENT_END).fetchone())
        raw.commit()
    finally:
        raw.close()
    with caplog.at_level(logging.ERROR, logger="lncontext.body"):
        writer.plant("새 컨셉", CONCEPT)
    assert "rebuilding in full instead of refreshing chains" in caplog.text
    row = writer.ctx.tree_state().row_of(reflection)
    assert row is not None and row.close_basis == CLOSE_BASIS_FOLLOWUP
    assert writer.ctx.tree_state().is_fresh() is True
    writer.ctx.close()


def test_attaching_to_a_store_from_before_the_upgrade_answers_by_survey(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """설치 없는 연결(훅)이 상향 전 저장소에 붙어도 죽지 않는다 — 역할 사건 표가
    없으면 역할 사건도 없으므로 그 답은 지어낸 것이 아니다."""
    path = str(tmp_path / "store.sqlite3")
    stage = WriteStage(database_path=path)
    concept = stage.plant("컨셉", CONCEPT)
    *_, integration = stage.ladder(concept)
    reflection = stage.plant("시험 기록", REFLECTION, integration)
    stage.ctx.close()
    _to_old_shape(path)

    attached = attach_body_context(path)
    try:
        with caplog.at_level(logging.ERROR, logger="lncontext.body"):
            report = TodoMap(attached).build(4000)
        assert "not in the schema yet" in caplog.text
        assert reflection in [entry.item_no for entry in report.entries()]
    finally:
        attached.close()


def test_installing_on_an_upgraded_store_is_idempotent(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = str(tmp_path / "store.sqlite3")
    stage, reflection, _ = _taken_over(path)
    stage.ctx.close()
    with caplog.at_level(logging.INFO, logger="lncontext.body"):
        state = _closure(path, reflection)
    assert "added the reflection follow-up columns" not in caplog.text
    assert "in full" not in caplog.text
    assert state == (STATE_RESOLVED, CLOSE_BASIS_FOLLOWUP)


# ------------------------------------------------------------------ 보관


def test_a_backup_round_trip_carries_the_role_events(tmp_path: Path) -> None:
    path = str(tmp_path / "store.sqlite3")
    stage, reflection, followup = _taken_over(path)
    stage.ctx.close()
    source = open_database(path)
    directory = tmp_path / "backup"
    manifest = StoreArchive(source).export_to(directory)
    source.close()
    assert manifest.tables[CITATION_ROLE_EVENT_TABLE].rows == 1

    restored_path = str(tmp_path / "restored.sqlite3")
    restored = open_database(restored_path)
    install_schema(restored)
    StoreArchive(restored).import_from(directory)
    restored.close()

    reopened = build_body_context(restored_path)
    try:
        assert reopened.projection().followup_nos_of(reflection) == (followup,)
        row = reopened.tree_state().row_of(reflection)
        assert row is not None and row.close_basis == CLOSE_BASIS_FOLLOWUP
        assert reopened.tree_state().is_fresh() is True
    finally:
        reopened.close()


def test_a_backup_from_before_the_role_table_pours_and_is_rebuilt(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """옛 보관물 — 역할 사건 표가 없고 파생 표 둘에 새 칸이 없다."""
    path = str(tmp_path / "store.sqlite3")
    stage = WriteStage(database_path=path)
    concept = stage.plant("컨셉", CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    stage.ctx.close()
    source = open_database(path)
    directory = tmp_path / "backup"
    StoreArchive(source).export_to(directory)
    source.close()
    # 옛 보관물로 깎는다 — 표 하나와 칸 셋이 없던 시절의 꼴.
    (directory / f"{CITATION_ROLE_EVENT_TABLE}{LINES_SUFFIX}").unlink()
    raw_manifest = json.loads((directory / MANIFEST_NAME).read_text("utf-8"))
    del raw_manifest[CITATION_ROLE_EVENT_TABLE]
    for table, dropped in (
        (TREE_STATE_TABLE, {"close_basis"}),
        (TREE_STATE_WATERMARK_TABLE, {"citation_role_seq", "fold_rule_version"}),
    ):
        raw_manifest[table]["columns"] = [
            name for name in raw_manifest[table]["columns"] if name not in dropped
        ]
        lines = (directory / f"{table}{LINES_SUFFIX}").read_text("utf-8")
        rewritten = []
        for line in lines.splitlines():
            record = json.loads(line)
            for name in dropped:
                record.pop(name, None)
            rewritten.append(json.dumps(record, ensure_ascii=False, sort_keys=True))
        (directory / f"{table}{LINES_SUFFIX}").write_text(
            "".join(one + "\n" for one in rewritten), "utf-8"
        )
    (directory / MANIFEST_NAME).write_text(
        json.dumps(raw_manifest, ensure_ascii=False, indent=2) + "\n", "utf-8"
    )

    restored_path = str(tmp_path / "restored.sqlite3")
    restored = open_database(restored_path)
    install_schema(restored)
    with caplog.at_level(logging.INFO, logger="lncontext.archive"):
        StoreArchive(restored).import_from(directory)
    restored.close()
    assert "predates the tables" in caplog.text

    reopened = build_body_context(restored_path)
    try:
        assert reopened.tree_state().is_fresh() is True
        row = reopened.tree_state().row_of(design)
        assert row is not None and row.state == "open"
        assert reopened.citation_roles().latest_seq() == 0
    finally:
        reopened.close()
