"""일의 판단 원장 넷 — 쓰기·읽기 왕복, 검증 거절, 처분의 접기, 상향, 보관 왕복.

무대는 실 sqlite·실 op이다(:mod:`write_stage`). 시험은 op과 원장 창구·상태 표·Projection의
공개 문만 부른다.

- 원장마다 op가 한 트랜잭션으로 눕히고 창구가 그대로 읽는다 · 재호출은 무변경 성공이다.
- 덮임 신고·우선순위·먼저 할 것·처분의 거절이 사유 태그와 고칠 인자를 싣고, 거절은 아무것도
  남기지 않는다 · 먼저 할 것의 순환은 그 길을 ``actual`` 에 싣는다.
- 처분은 그 node를 자기 번호로 닫고 조상 사슬을 되세우며, 그 표는 전량 재구축과 같다 ·
  generation의 처분은 그 generation을 닫지 않는다.
- 원장 표가 없는 옛 저장소는 설치가 올리고(표 넷·워터마크 칸·닫힘 근거 CHECK) 새 규칙으로
  다시 세운다 · 표 없는 연결의 읽기는 빈 답과 표마다 한 번의 오류 줄이다.
- 보관물 왕복이 원장을 그대로 옮기고, 원장 표가 없는 옛 보관물은 빈 원장으로 붓는다.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path
from typing import Dict, Optional, Sequence, Tuple

import pytest
from write_stage import BEHAVIOUR, CONCEPT, GENERATION, REFLECTION, STRUCTURE, WriteStage

from lncontext.body.product_stage_ids import (
    BEHAVIOUR_ID,
    CONCEPT_ID,
    IMPLEMENTATION_ID,
    STRUCTURE_ID,
)
from lncontext.archive.archive_manifest import MANIFEST_NAME
from lncontext.archive.store_archive import LINES_SUFFIX, StoreArchive
from lncontext.body.body_assembly import build_body_context
from lncontext.body.schema import (
    ROOT_ITEM_NO,
    TREE_STATE_TABLE,
    TREE_STATE_WATERMARK_TABLE,
    WORK_DISPOSITION_EVENT_TABLE,
    WORK_LEDGER_TABLES,
    expected_shape,
    install_schema,
)
from lncontext.body.tree_fold import FOLD_RULE_VERSION
from lncontext.body.work_computation import compute_work_state
from lncontext.body.work_ledger_ops import (
    ClaimCoverageOp,
    DeferralOp,
    DisposeNodeOp,
    SetPriorityOp,
    WorkLedgerOutcome,
)
from lncontext.body.work_ledger_store import WorkLedgerRows, WorkLedgerStore
from lncontext.body.work_material import coverable_stage_tags, read_work_material
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import (
    CLOSE_BASIS_CHILDREN,
    CLOSE_BASIS_LEGACY,
    CLOSE_BASIS_TAKEOVER,
    COVERAGE_SCOPE_FULL,
    COVERAGE_SCOPE_PARTIAL,
    DEFERRAL_ADD,
    DEFERRAL_REMOVE,
    PRIORITY_LATER,
    PRIORITY_NOW,
    REASON_COVERED_NOT_PARENT,
    REASON_DEFERRAL_CYCLE,
    REASON_DISPOSED_OTHERWISE,
    REASON_NODE_NOT_CURRENT,
    REASON_NOT_WORK_STAGE,
    REASON_REMAINING_NOT_SIBLING,
    REASON_SCOPE_REMAINING_MISMATCH,
    REFUSAL_FIX_ARGUMENT,
    STATE_OPEN,
    STATE_RESOLVED,
    WORK_DISPOSITION_LEGACY,
    WORK_DISPOSITION_TAKEOVER,
)
from lncontext.store.sqlite_database import open_database

SURFACE = "work_ledger_test"
ABSENT = 999_999


# ------------------------------------------------------------------ 무대


def _claim(stage: WriteStage, claimant: int, scope: str = COVERAGE_SCOPE_FULL,
           remaining: Sequence[int] = ()) -> WorkLedgerOutcome:
    return ClaimCoverageOp(SURFACE, claimant, scope, remaining, stage.tick()).apply(stage.ctx)


def _defer(stage: WriteStage, waiting: int, firsts: Sequence[int],
           action: str = DEFERRAL_ADD) -> WorkLedgerOutcome:
    return DeferralOp(SURFACE, waiting, firsts, action, stage.tick()).apply(stage.ctx)


def _dispose(stage: WriteStage, node: int, tag: str = WORK_DISPOSITION_LEGACY,
             reason: Optional[str] = "옛 세대의 일", successor: Optional[int] = None) -> WorkLedgerOutcome:
    return DisposeNodeOp(SURFACE, node, tag, reason, successor, stage.tick()).apply(stage.ctx)


def _reasons(caught: pytest.ExceptionInfo[WriteRejection]) -> Dict[str, str]:
    """거절마다 (사유 태그 → 고칠 인자) — 사유 없는 거절은 인자 이름 그대로."""
    found: Dict[str, str] = {}
    for one in caught.value.refusals():
        assert one.code == REFUSAL_FIX_ARGUMENT
        found[str(one.values.get("reason_tag", one.values["argument_name"]))] = str(one.values["argument_name"])
    return found


def _ledgers(stage: WriteStage) -> WorkLedgerRows:
    return stage.ctx.work_ledgers().rows()


def _table_equals_survey(stage: WriteStage) -> None:
    table = {
        row.item_no: (row.state, row.close_no, row.is_open_leaf, row.child_knot_count, row.successor_no, row.close_basis)
        for row in stage.ctx.tree_state().each()
    }
    survey = {
        state.item_no: (state.state, state.close_no, state.is_open_leaf, state.child_knot_count,
                        state.successor_no, state.close_basis)
        for state in stage.ctx.projection().tree_survey(ROOT_ITEM_NO).each()
    }
    assert table == survey
    assert stage.ctx.tree_state().is_fresh()


def _concept_with_two_structures(stage: WriteStage) -> Tuple[int, int, int]:
    concept = stage.plant("컨셉", CONCEPT)
    first = stage.plant("구조 하나", STRUCTURE, concept)
    second = stage.plant("구조 둘", STRUCTURE, concept)
    return concept, first, second


# ------------------------------------------------------------------ 왕복


def test_each_ledger_round_trips_through_its_op_and_the_store() -> None:
    stage = WriteStage()
    concept, first, second = _concept_with_two_structures(stage)

    claimed = _claim(stage, first, COVERAGE_SCOPE_PARTIAL, [second])
    priority = SetPriorityOp(SURFACE, second, PRIORITY_NOW, stage.tick()).apply(stage.ctx)
    deferred = _defer(stage, second, [first])
    disposed = _dispose(stage, first)

    assert claimed.changed and claimed.covered_no == concept
    assert priority.changed and deferred.changed and disposed.changed
    rows = _ledgers(stage)
    (claim,) = rows.coverage_claims
    assert (claim.covered_no, claim.claimant_no, claim.scope_tag, claim.remaining_nos) == (
        concept, first, COVERAGE_SCOPE_PARTIAL, (second,))
    assert [(one.node_no, one.priority_tag) for one in rows.priorities] == [(second, PRIORITY_NOW)]
    assert [(one.waiting_no, one.first_no, one.action_tag) for one in rows.deferrals] == [
        (second, first, DEFERRAL_ADD)]
    (disposition,) = rows.dispositions
    assert (disposition.node_no, disposition.disposition_tag, disposition.reason_text) == (
        first, WORK_DISPOSITION_LEGACY, "옛 세대의 일")
    assert stage.ctx.work_ledgers().disposition_of(first) == disposition


def test_repeats_change_nothing() -> None:
    stage = WriteStage()
    _, first, second = _concept_with_two_structures(stage)
    _claim(stage, first)
    assert not _claim(stage, first).changed, "the same claim is already the last one"
    assert _claim(stage, second).changed, "another child's claim is a new last claim"
    _defer(stage, second, [first])
    assert not _defer(stage, second, [first]).changed
    assert not _defer(stage, first, [second], DEFERRAL_REMOVE).changed, "nothing hangs there"
    assert _defer(stage, second, [first], DEFERRAL_REMOVE).changed
    _dispose(stage, first)
    assert not _dispose(stage, first, reason="다른 사유").changed
    assert len(_ledgers(stage).deferrals) == 2 and len(_ledgers(stage).dispositions) == 1


# ------------------------------------------------------------------ 거절


def test_a_claim_is_refused_off_the_work_axis_and_with_a_mismatched_scope() -> None:
    stage = WriteStage()
    concept, first, second = _concept_with_two_structures(stage)
    *_, integration = stage.ladder(first)
    reflection = stage.plant("시험 기록", REFLECTION, integration)
    with pytest.raises(WriteRejection) as off_axis:
        _claim(stage, reflection)
    assert _reasons(off_axis) == {REASON_NOT_WORK_STAGE: "node_no"}
    with pytest.raises(WriteRejection) as empty_partial:
        _claim(stage, first, COVERAGE_SCOPE_PARTIAL, [])
    assert _reasons(empty_partial) == {REASON_SCOPE_REMAINING_MISMATCH: "remaining_sibling_nos"}
    with pytest.raises(WriteRejection) as full_with_rest:
        _claim(stage, first, COVERAGE_SCOPE_FULL, [second])
    assert _reasons(full_with_rest) == {REASON_SCOPE_REMAINING_MISMATCH: "remaining_sibling_nos"}
    with pytest.raises(WriteRejection) as absent:
        _claim(stage, ABSENT)
    assert _reasons(absent) == {REASON_NODE_NOT_CURRENT: "node_no"}
    assert _ledgers(stage) == WorkLedgerRows()


def test_a_remaining_sibling_must_share_the_parent_and_the_stage() -> None:
    stage = WriteStage()
    concept, first, second = _concept_with_two_structures(stage)
    (behaviour,) = stage.ladder(second, (BEHAVIOUR,))
    other = stage.plant("다른 컨셉", CONCEPT)
    cousin = stage.plant("다른 구조", STRUCTURE, other)
    for wrong in (behaviour, cousin, first, ABSENT):
        with pytest.raises(WriteRejection) as caught:
            _claim(stage, first, COVERAGE_SCOPE_PARTIAL, [wrong])
        assert _reasons(caught) == {REASON_REMAINING_NOT_SIBLING: "remaining_sibling_nos"}, wrong
    assert _ledgers(stage).coverage_claims == ()
    # 덮이는 쪽은 언제나 지금 부모라 «부모가 아니다»는 문 인자로는 설 수 없다 — 사유 낱말만 있다.
    assert REASON_COVERED_NOT_PARENT == "covered_not_parent"


def test_a_deferral_that_closes_a_cycle_is_refused_with_its_path() -> None:
    stage = WriteStage()
    _, first, second = _concept_with_two_structures(stage)
    third = stage.plant("구조 셋", STRUCTURE, stage.plant("컨셉 둘", CONCEPT))
    _defer(stage, first, [second])
    _defer(stage, second, [third])
    with pytest.raises(WriteRejection) as caught:
        _defer(stage, third, [first])
    (refusal,) = caught.value.refusals()
    assert refusal.values["reason_tag"] == REASON_DEFERRAL_CYCLE
    assert refusal.values["argument_name"] == "first_nos"
    assert refusal.values["actual"] == [first, second, third]
    with pytest.raises(WriteRejection) as itself:
        _defer(stage, first, [first])
    assert itself.value.refusals()[0].values["actual"] == [first]
    # 한 호출의 first 가운데 하나라도 거절되면 그 호출은 아무것도 남기지 않는다.
    fourth = stage.plant("구조 넷", STRUCTURE, stage.plant("컨셉 셋", CONCEPT))
    with pytest.raises(WriteRejection):
        _defer(stage, third, [fourth, first])
    assert len(_ledgers(stage).deferrals) == 2


def test_a_deferral_through_the_tree_is_refused_with_its_path() -> None:
    stage = WriteStage()
    concept, first, second = _concept_with_two_structures(stage)
    (behaviour,) = stage.ladder(second, (BEHAVIOUR,))
    for waiting, first_no, path in ((concept, first, [first, concept]),
                                    (behaviour, second, [second, behaviour])):
        with pytest.raises(WriteRejection) as caught:
            _defer(stage, waiting, [first_no])
        (refusal,) = caught.value.refusals()
        assert (refusal.values["reason_tag"], refusal.values["actual"]) == (REASON_DEFERRAL_CYCLE, path)
    _defer(stage, first, [behaviour])
    with pytest.raises(WriteRejection) as mixed:
        _defer(stage, second, [first])
    assert mixed.value.refusals()[0].values["actual"] == [first, behaviour, second]
    assert len(_ledgers(stage).deferrals) == 1


def test_priority_and_disposition_refusals() -> None:
    stage = WriteStage()
    _, first, second = _concept_with_two_structures(stage)
    with pytest.raises(WriteRejection) as bad_priority:
        SetPriorityOp(SURFACE, first, "urgent", stage.tick()).apply(stage.ctx)
    assert _reasons(bad_priority) == {"priority_tag": "priority_tag"}
    with pytest.raises(WriteRejection) as no_reason:
        _dispose(stage, first, reason="  ")
    assert _reasons(no_reason) == {"reason_text": "reason_text"}
    with pytest.raises(WriteRejection) as no_successor:
        _dispose(stage, first, WORK_DISPOSITION_TAKEOVER, None, ABSENT)
    assert _reasons(no_successor) == {REASON_NODE_NOT_CURRENT: "successor_no"}
    _dispose(stage, first)
    with pytest.raises(WriteRejection) as otherwise:
        _dispose(stage, first, WORK_DISPOSITION_TAKEOVER, None, second)
    assert _reasons(otherwise) == {REASON_DISPOSED_OTHERWISE: "node_no"}
    assert len(_ledgers(stage).dispositions) == 1 and _ledgers(stage).priorities == ()


# ------------------------------------------------------------------ 처분의 접기


def test_a_disposition_closes_the_node_on_its_own_number_and_refreshes_its_chain() -> None:
    stage = WriteStage()
    concept = stage.plant("컨셉", CONCEPT)
    structure = stage.plant("구조", STRUCTURE, concept)
    behaviour = stage.plant("동작", BEHAVIOUR, structure)

    outcome = _dispose(stage, structure)

    assert outcome.close_basis == CLOSE_BASIS_LEGACY
    row = stage.ctx.tree_state().row_of(structure)
    assert row is not None and (row.state, row.close_no, row.close_basis) == (
        STATE_RESOLVED, structure, CLOSE_BASIS_LEGACY)
    parent = stage.ctx.tree_state().row_of(concept)
    assert parent is not None and (parent.state, parent.close_basis) == (STATE_RESOLVED, CLOSE_BASIS_CHILDREN)
    # 그 아래의 열린 동작은 그 닫힘에 덮인다 — 하나하나 닫지 않는다.
    under = stage.ctx.tree_state().row_of(behaviour)
    assert under is not None and under.state == STATE_OPEN
    _table_equals_survey(stage)
    mark = stage.ctx.tree_state().watermark()
    assert mark is not None and mark.work_disposition_seq == 1 and mark.fold_rule_version == FOLD_RULE_VERSION


def test_a_takeover_closes_a_work_node_and_never_a_generation() -> None:
    stage = WriteStage()
    old_generation = stage.plant("옛 세대", GENERATION)
    old_concept = stage.plant("옛 컨셉", CONCEPT, old_generation)
    new_generation = stage.plant("새 세대", GENERATION)
    new_concept = stage.plant("새 컨셉", CONCEPT, new_generation)

    generation_outcome = _dispose(stage, old_generation, WORK_DISPOSITION_TAKEOVER, None, new_generation)
    work_outcome = _dispose(stage, old_concept, WORK_DISPOSITION_TAKEOVER, None, new_concept)

    assert generation_outcome.close_basis is None
    assert work_outcome.close_basis == CLOSE_BASIS_TAKEOVER
    row = stage.ctx.tree_state().row_of(old_concept)
    assert row is not None and (row.state, row.close_no) == (STATE_RESOLVED, old_concept)
    _table_equals_survey(stage)


def test_a_generation_takes_several_successors_and_a_work_node_only_one() -> None:
    """generation은 후계 여럿이 이어받는다 — 같은 후계의 재호출은 무변경."""
    stage = WriteStage()
    old_generation = stage.plant("옛 세대", GENERATION)
    old_concept = stage.plant("옛 컨셉", CONCEPT, old_generation)
    first = stage.plant("새 세대 하나", GENERATION)
    second = stage.plant("새 세대 둘", GENERATION)
    first_concept = stage.plant("새 컨셉 하나", CONCEPT, first)
    second_concept = stage.plant("새 컨셉 둘", CONCEPT, second)

    assert _dispose(stage, old_generation, WORK_DISPOSITION_TAKEOVER, None, first).changed
    assert _dispose(stage, old_generation, WORK_DISPOSITION_TAKEOVER, None, second).changed
    assert not _dispose(stage, old_generation, WORK_DISPOSITION_TAKEOVER, None, second).changed

    found = stage.ctx.work_ledgers().dispositions_of(old_generation)
    assert [one.successor_no for one in found] == [first, second]
    _dispose(stage, old_concept, WORK_DISPOSITION_TAKEOVER, None, first_concept)
    with pytest.raises(WriteRejection) as caught:
        _dispose(stage, old_concept, WORK_DISPOSITION_TAKEOVER, None, second_concept)
    assert REASON_DISPOSED_OTHERWISE in _reasons(caught)


def test_the_computation_reads_the_stores_material() -> None:
    stage = WriteStage()
    concept, first, second = _concept_with_two_structures(stage)
    _claim(stage, first, COVERAGE_SCOPE_PARTIAL, [second])
    _defer(stage, second, [first])
    SetPriorityOp(SURFACE, second, PRIORITY_LATER, stage.tick()).apply(stage.ctx)
    ctx = stage.ctx
    material = read_work_material(ctx.process_definition(), ctx.items(), ctx.edges(), ctx.tree_state(),
                                  ctx.work_ledgers())
    assert material.coverable_stage_tags == coverable_stage_tags(ctx.process_definition())
    assert material.coverable_stage_tags == (CONCEPT_ID, STRUCTURE_ID, BEHAVIOUR_ID, IMPLEMENTATION_ID)
    state = compute_work_state(material)
    assert state.coverage[concept].remaining_nos == (second,)
    assert state.waiting_nos == {first, second}
    assert state.is_blocked(second) and state.order() == (first,)
    assert state.priority_of(second) == PRIORITY_LATER


# ------------------------------------------------------------------ 상향·표 없는 저장소


def test_a_disposition_table_with_one_per_node_is_rebuilt_keeping_its_rows(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """node_no UNIQUE로 선 처분 표는 (node_no, successor_no) 제약으로 다시 선다."""
    path = str(tmp_path / "store.sqlite3")
    stage = WriteStage(database_path=path)
    old_generation = stage.plant("옛 세대", GENERATION)
    old_concept = stage.plant("옛 컨셉", CONCEPT, old_generation)
    first = stage.plant("새 세대 하나", GENERATION)
    second = stage.plant("새 세대 둘", GENERATION)
    _dispose(stage, old_generation, WORK_DISPOSITION_TAKEOVER, None, first)
    _dispose(stage, old_concept)
    before = _ledgers(stage).dispositions
    stage.ctx.close()
    raw = sqlite3.connect(path)
    try:
        sql = str(raw.execute("SELECT sql FROM sqlite_master WHERE name = ?",
                              (WORK_DISPOSITION_EVENT_TABLE,)).fetchone()[0])
        old = (sql.replace("node_no         INTEGER NOT NULL,", "node_no         INTEGER NOT NULL UNIQUE,")
               .replace("UNIQUE (node_no, successor_no),", "")
               .replace(WORK_DISPOSITION_EVENT_TABLE, "disposition_old", 1))
        raw.execute(old)
        raw.execute(f"INSERT INTO disposition_old SELECT * FROM {WORK_DISPOSITION_EVENT_TABLE}")
        raw.execute(f"DROP TABLE {WORK_DISPOSITION_EVENT_TABLE}")
        raw.execute(f"ALTER TABLE disposition_old RENAME TO {WORK_DISPOSITION_EVENT_TABLE}")
        raw.commit()
    finally:
        raw.close()

    with caplog.at_level(logging.INFO, logger="lncontext.body"):
        reopened = build_body_context(path)
    try:
        assert "taken over by several successors" in caplog.text
        assert reopened.work_ledgers().rows().dispositions == before
        DisposeNodeOp(SURFACE, old_generation, WORK_DISPOSITION_TAKEOVER, None, second,
                      5_000.0).apply(reopened)
        assert [one.successor_no for one in reopened.work_ledgers().dispositions_of(old_generation)] == [
            first, second]
    finally:
        reopened.close()
    again = build_body_context(path)
    again.close()
    assert caplog.text.count("taken over by several successors") == 1, "the rebuild runs once"


def _to_shape_before_the_ledgers(path: str) -> None:
    """원장 이전의 꼴 — 표 넷과 워터마크 칸이 없고, 닫힘 근거 CHECK가 처분 낱말을 모른다."""
    raw = sqlite3.connect(path)
    try:
        for table in WORK_LEDGER_TABLES:
            raw.execute(f"DROP TABLE {table}")
        raw.execute(f"ALTER TABLE {TREE_STATE_WATERMARK_TABLE} DROP COLUMN work_disposition_seq")
        raw.execute(f"UPDATE {TREE_STATE_WATERMARK_TABLE} SET fold_rule_version = 1")
        sql = raw.execute("SELECT sql FROM sqlite_master WHERE name = ?", (TREE_STATE_TABLE,)).fetchone()[0]
        old = str(sql).replace(", 'legacy', 'takeover'", "").replace(TREE_STATE_TABLE, "tree_state_old", 1)
        raw.execute(old)
        raw.execute(f"INSERT INTO tree_state_old SELECT * FROM {TREE_STATE_TABLE}")
        raw.execute(f"DROP TABLE {TREE_STATE_TABLE}")
        raw.execute(f"ALTER TABLE tree_state_old RENAME TO {TREE_STATE_TABLE}")
        raw.commit()
    finally:
        raw.close()


def test_a_store_from_before_the_ledgers_is_upgraded_on_open(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    path = str(tmp_path / "store.sqlite3")
    stage = WriteStage(database_path=path)
    _, first, _ = _concept_with_two_structures(stage)
    stage.ctx.close()
    _to_shape_before_the_ledgers(path)

    with caplog.at_level(logging.INFO, logger="lncontext.body"):
        reopened = build_body_context(path)
    raw = sqlite3.connect(path)
    try:
        assert "added tree_state_watermark.work_disposition_seq" in caplog.text
        assert "close_basis check takes the disposition words" in caplog.text
        assert "fold rule version 1" in caplog.text
        for table, columns in expected_shape().items():
            got = {row[1] for row in raw.execute(f"PRAGMA table_info({table})")}
            assert got == columns, table
        sql = raw.execute("SELECT sql FROM sqlite_master WHERE name = ?", (TREE_STATE_TABLE,)).fetchone()[0]
        assert "'legacy'" in sql and "'takeover'" in sql
        assert raw.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'tree_state_by_open_leaf'").fetchone() is not None
        mark = reopened.tree_state().watermark()
        assert mark is not None and mark.fold_rule_version == FOLD_RULE_VERSION
        assert reopened.tree_state().is_fresh()
        # 올라간 저장소에 처분이 바로 선다.
        DisposeNodeOp(SURFACE, first, WORK_DISPOSITION_LEGACY, "옛 일", None, 5_000.0).apply(reopened)
        row = reopened.tree_state().row_of(first)
        assert row is not None and row.close_basis == CLOSE_BASIS_LEGACY
    finally:
        raw.close()
        reopened.close()


def test_a_connection_without_the_tables_reads_empty_with_one_error_line_per_table(
    caplog: pytest.LogCaptureFixture,
) -> None:
    connection = sqlite3.connect(":memory:")
    store = WorkLedgerStore(connection)
    with caplog.at_level(logging.ERROR, logger="lncontext.body.work_ledger_store"):
        assert store.rows() == WorkLedgerRows()
        assert store.rows() == WorkLedgerRows()
        assert store.disposition_of(1) is None
    absent_lines = [record for record in caplog.records if "is not in this store yet" in record.getMessage()]
    assert len(absent_lines) == len(WORK_LEDGER_TABLES)
    with pytest.raises(sqlite3.OperationalError):
        store.append_priority(1, PRIORITY_NOW, 1.0)


# ------------------------------------------------------------------ 보관


def _ledger_store(tmp_path: Path) -> Tuple[str, WorkLedgerRows]:
    path = str(tmp_path / "source.sqlite3")
    stage = WriteStage(database_path=path)
    _, first, second = _concept_with_two_structures(stage)
    _claim(stage, first, COVERAGE_SCOPE_PARTIAL, [second])
    SetPriorityOp(SURFACE, second, PRIORITY_NOW, stage.tick()).apply(stage.ctx)
    _defer(stage, second, [first])
    _dispose(stage, first)
    rows = _ledgers(stage)
    stage.ctx.close()
    return path, rows


def _restore(tmp_path: Path, directory: Path) -> None:
    restored = open_database(str(tmp_path / "target.sqlite3"))
    try:
        install_schema(restored)
        StoreArchive(restored).import_from(directory)
    finally:
        restored.close()


def test_the_ledgers_round_trip_through_a_backup(tmp_path: Path) -> None:
    path, rows = _ledger_store(tmp_path)
    source = open_database(path)
    StoreArchive(source).export_to(tmp_path / "backup")
    source.close()
    _restore(tmp_path, tmp_path / "backup")
    target = build_body_context(str(tmp_path / "target.sqlite3"))
    try:
        assert target.work_ledgers().rows() == rows
        assert target.tree_state().is_fresh()
    finally:
        target.close()


def test_a_backup_from_before_the_ledgers_pours_as_empty_ledgers(tmp_path: Path) -> None:
    path, _ = _ledger_store(tmp_path)
    source = open_database(path)
    directory = tmp_path / "backup"
    StoreArchive(source).export_to(directory)
    source.close()
    manifest = json.loads((directory / MANIFEST_NAME).read_text("utf-8"))
    for table in WORK_LEDGER_TABLES:
        (directory / f"{table}{LINES_SUFFIX}").unlink()
        del manifest[table]
    dropped = "work_disposition_seq"
    manifest[TREE_STATE_WATERMARK_TABLE]["columns"] = [
        name for name in manifest[TREE_STATE_WATERMARK_TABLE]["columns"] if name != dropped]
    lines = (directory / f"{TREE_STATE_WATERMARK_TABLE}{LINES_SUFFIX}").read_text("utf-8").splitlines()
    records = [json.loads(line) for line in lines]
    for record in records:
        record.pop(dropped, None)
        record["fold_rule_version"] = 1  # 원장 이전의 코드가 찍은 규칙 판.
    (directory / f"{TREE_STATE_WATERMARK_TABLE}{LINES_SUFFIX}").write_text(
        "".join(json.dumps(one, ensure_ascii=False, sort_keys=True) + "\n" for one in records), "utf-8")
    (directory / MANIFEST_NAME).write_text(json.dumps(manifest, ensure_ascii=False), "utf-8")

    _restore(tmp_path, directory)
    target = build_body_context(str(tmp_path / "target.sqlite3"))
    try:
        assert target.work_ledgers().rows() == WorkLedgerRows()
        assert target.tree_state().is_fresh()
        # 옛 규칙 판의 표는 믿지 않고 사건 열에서 다시 섰다 — 처분 사건이 없으니 legacy 닫힘도 없다.
        assert all(row.close_basis != CLOSE_BASIS_LEGACY for row in target.tree_state().each())
    finally:
        target.close()
