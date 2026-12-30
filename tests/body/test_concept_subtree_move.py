"""다층 컨셉의 수용 시험 — 등록과 컨셉 이동 (그 보완).

과녁:

- 컨셉 아래에 컨셉이 등록되고, 구조 아래 구조는 여전히 거절된다.
- 컨셉은 안쪽 매듭과 무관하게 subtree째 다른 컨셉이나 세대 아래로 옮겨진다 —
  같은 세대 안이든 다른 세대로든, 세대 자신 아래로 다시 빼내는 것까지.
- 거절(대상이 컨셉이 아님·물러남, 새 부모가 컨셉도 세대도 아님·자신·후손,
  이미 그 자리, 본문 불일치)은 상태를 하나도 바꾸지 않는다.
- 이동 뒤 옛·새 조상의 파생 상태는 전량 재계산과 같고, 옮겨 온 오래된 닫힘은
  그보다 나중에 선 새 부모를 닫지 않는다.
- 이행 사건은 백업 왕복에서 그대로 살아 온다.
- 컨셉 아래 층의 이동 문(매듭이 있으면 거절)은 그대로다.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import pytest
from write_stage import (
    BEHAVIOUR,
    CONCEPT,
    GENERATION,
    REFLECTION,
    STRUCTURE,
    WriteStage,
)

from lncontext.body.product_stage_ids import (
    PROJECT_ID,
)
from lncontext.archive.store_archive import StoreArchive
from lncontext.body.concept_move_op import ConceptMoveOp
from lncontext.body.migration_event import CAUSE_RELOCATION
from lncontext.body.relocate_op import RelocateOp
from lncontext.body.relocate_outcome import RelocateOutcome
from lncontext.body.schema import ROOT_ITEM_NO, install_schema
from lncontext.body.todo_map import TodoMap
from lncontext.body.tree_status import OPEN, RESOLVED
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import (
    EXPECTED_OUTSIDE_SUBTREE,
    NODE_STATE_SUPERSEDED,
    REASON_SUBTREE_HAS_VERDICT,
    REFUSAL_FIX_ARGUMENT,
    REFUSAL_NOT_RECOVERABLE,
)
from lncontext.store.sqlite_database import open_database

REASON = "이 컨셉은 저 방향의 일부다"

StateRow = Tuple[str, Optional[int], bool, int, Optional[int], Optional[str]]


def _move(
    stage: WriteStage,
    concept: int,
    new_parent: int,
    body: Optional[str] = None,
    reason: str = REASON,
) -> RelocateOutcome:
    return ConceptMoveOp(
        concept_no=concept,
        current_body=body if body is not None else stage.body_of(concept),
        new_parent_ref=new_parent,
        reason=reason,
        now=stage.tick(),
        actor="시험",
    ).apply(stage.ctx)


def _table(stage: WriteStage) -> Dict[int, StateRow]:
    """파생 상태 표 전량 — 증분 갱신의 결과."""
    return {
        row.item_no: (
            row.state,
            row.close_no,
            row.is_open_leaf,
            row.child_knot_count,
            row.successor_no,
            row.close_basis,
        )
        for row in stage.ctx.tree_state().each()
    }


def _survey(stage: WriteStage) -> Dict[int, StateRow]:
    """루트 후위 훑기 전량 — 같은 칸의 전량 재계산."""
    return {
        state.item_no: (
            state.state,
            state.close_no,
            state.is_open_leaf,
            state.child_knot_count,
            state.successor_no,
            state.close_basis,
        )
        for state in stage.ctx.projection().tree_survey(ROOT_ITEM_NO).each()
    }


def _snapshot(stage: WriteStage) -> Tuple[Any, ...]:
    """거절이 무변경인지 대조할 재료 — 자리·이행 사건·판 수·파생 상태."""
    numbers = sorted(_table(stage))
    edges = stage.ctx.edges()
    return (
        tuple(
            (number, edges.derivation_of(number))
            for number in numbers
            if number != ROOT_ITEM_NO
        ),
        tuple((number, edges.migrations_of(number)) for number in numbers),
        tuple(
            (number, len(stage.ctx.items().versions(number)))
            for number in numbers
            if number != ROOT_ITEM_NO
        ),
        tuple(sorted(_table(stage).items())),
    )


def _refused(
    stage: WriteStage,
    concept: int,
    new_parent: int,
    body: Optional[str] = None,
) -> Tuple[Dict[str, Any], ...]:
    """거절을 받아 값들을 돌려준다 — 상태가 그대로인지도 여기서 대조한다."""
    before = _snapshot(stage)
    with pytest.raises(WriteRejection) as caught:
        _move(stage, concept, new_parent, body=body)
    assert _snapshot(stage) == before, "거절은 무변경이다"
    assert set(caught.value.codes()) == {REFUSAL_FIX_ARGUMENT}
    return tuple(dict(one.values) for one in caught.value.refusals())


def _closed_concept(stage: WriteStage, gist: str) -> Tuple[int, int]:
    """매듭으로 닫힌 컨셉 하나와 그 매듭 — 사다리를 실제로 채워 세운다."""
    concept = stage.plant(gist, CONCEPT)
    knot = stage.knot_under(concept, disposition="done")
    return concept, knot


# ------------------------------------------------------------------ 등록


def test_a_concept_registers_under_a_concept() -> None:
    stage = WriteStage()
    upper = stage.plant("상위 컨셉", CONCEPT)

    lower = stage.plant("상위를 나누는 컨셉", CONCEPT, upper)

    projection = stage.ctx.projection()
    assert projection.current_parent_of(lower) == upper
    assert projection.stage_tag_of(lower) == CONCEPT
    # 그 아래 사다리는 그대로 이어진다(구조 → … → 반성).
    knot = stage.knot_under(lower)
    assert projection.stage_tag_of(knot) == REFLECTION


def test_a_structure_under_a_structure_is_still_refused() -> None:
    stage = WriteStage()
    design = stage.plant("설계", STRUCTURE, stage.plant("컨셉", CONCEPT))

    with pytest.raises(WriteRejection) as caught:
        stage.reserve("설계의 조각", STRUCTURE, design)

    refusal = next(
        one for one in caught.value.refusals()
        if "parent_stage_tag" in one.values
    )
    assert refusal.values["parent_stage_tag"] == STRUCTURE
    assert refusal.values["expected"] == [BEHAVIOUR]


# ------------------------------------------------------------------ 이동


def test_a_concept_carrying_verdicts_moves_with_its_whole_subtree() -> None:
    stage = WriteStage()
    upper = stage.plant("새 상위 컨셉", CONCEPT)
    concept, knot = _closed_concept(stage, "평평하게 쌓였던 컨셉")
    descendants = stage.ctx.projection().descendants(concept)
    versions = {
        number: len(stage.ctx.items().versions(number))
        for number in (concept, *descendants)
    }
    index_calls = len(stage.corpus.calls)

    outcome = _move(stage, concept, upper)

    assert (outcome.item_no, outcome.old_parent, outcome.new_parent) == (
        concept,
        stage.generation(),
        upper,
    )
    assert outcome.moved_subtree == len(descendants)
    edges = stage.ctx.edges()
    assert edges.ancestors_current(knot)[-4:] == (
        concept,
        upper,
        stage.generation(),
        ROOT_ITEM_NO,
    )
    pair = edges.derivation_of(concept)
    assert pair is not None
    assert pair.born_parent == stage.generation(), "생성 부모는 불변"
    # 이행 사건 하나 — 재배치 원인 · 사유를 싣는다. 딸린 것들에는 사건이 없다.
    (event,) = edges.migrations_of(concept)
    assert event.cause == CAUSE_RELOCATION
    assert event.reason == REASON
    assert (event.old_parent, event.new_parent) == (stage.generation(), upper)
    for number in descendants:
        assert edges.migrations_of(number) == ()
    # 판도 색인도 그대로다.
    for number, count in versions.items():
        assert len(stage.ctx.items().versions(number)) == count
    assert len(stage.corpus.calls) == index_calls
    assert _table(stage) == _survey(stage)


def test_a_nested_concept_moves_back_under_its_generation() -> None:
    stage = WriteStage()
    upper = stage.plant("상위 컨셉", CONCEPT)
    lower = stage.plant("하위 컨셉", CONCEPT, upper)

    outcome = _move(stage, lower, stage.generation())

    assert outcome.new_parent == stage.generation()
    assert stage.ctx.projection().current_parent_of(lower) == (
        stage.generation()
    )
    assert _table(stage) == _survey(stage)


def test_a_cross_generation_move_rebuilds_both_generations() -> None:
    stage = WriteStage()
    old_generation = stage.plant("옛 세대", GENERATION)
    new_generation = stage.plant("새 세대", GENERATION)
    concept = stage.plant("옮겨 갈 컨셉", CONCEPT, old_generation)
    stage.knot_under(concept, disposition="done")
    stays_open = stage.plant("새 세대의 열린 컨셉", CONCEPT, new_generation)
    table = _table(stage)
    assert table[old_generation][0] == RESOLVED
    assert table[new_generation][0] == OPEN

    _move(stage, concept, stays_open)

    table = _table(stage)
    # 옛 세대는 자식이 없어져 열린 잎이 되고, 새 세대는 열린 채 다시 선다.
    assert table[old_generation][0] == OPEN
    assert table[old_generation][2] is True
    assert table[new_generation][0] == OPEN
    assert table == _survey(stage)


def test_a_concept_moves_under_another_generation_itself() -> None:
    stage = WriteStage()
    old_generation = stage.plant("옛 세대", GENERATION)
    new_generation = stage.plant("새 세대", GENERATION)
    concept = stage.plant("옮겨 갈 컨셉", CONCEPT, old_generation)

    _move(stage, concept, new_generation)

    assert stage.ctx.projection().current_parent_of(concept) == new_generation
    assert _table(stage) == _survey(stage)


def test_an_old_closure_does_not_close_a_newer_parent() -> None:
    """옮겨 온 닫힌 가지의 증거가 새 부모보다 작으면 새 부모는 닫히지 않는다."""
    stage = WriteStage()
    concept, knot = _closed_concept(stage, "오래전에 닫힌 컨셉")
    newer = stage.plant("나중에 선 상위 컨셉", CONCEPT)
    assert knot < newer

    _move(stage, concept, newer)

    table = _table(stage)
    assert table[concept][0] == RESOLVED
    assert table[newer][0] == OPEN
    assert table == _survey(stage)


def test_a_closure_newer_than_the_parent_does_close_it() -> None:
    """대조군 — 증거가 새 부모보다 나중이면 접기 규칙 그대로 닫힌다."""
    stage = WriteStage()
    older = stage.plant("먼저 선 상위 컨셉", CONCEPT)
    concept, knot = _closed_concept(stage, "나중에 닫힌 컨셉")
    assert knot > older

    _move(stage, concept, older)

    table = _table(stage)
    assert table[older][0] == RESOLVED
    assert table[older][1] == knot
    assert table == _survey(stage)


def test_after_moves_the_table_equals_a_full_recompute() -> None:
    """여러 번 옮겨도 증분 결과가 전량 재구축과 같다 — 재구축 자체와도 대조한다."""
    stage = WriteStage()
    first = stage.plant("첫 상위", CONCEPT)
    second = stage.plant("둘째 상위", CONCEPT)
    closed, _ = _closed_concept(stage, "닫힌 컨셉")
    open_one = stage.plant("열린 컨셉", CONCEPT)
    stage.plant("열린 설계", STRUCTURE, open_one)

    _move(stage, closed, first)
    _move(stage, open_one, closed)
    _move(stage, first, second)
    _move(stage, closed, stage.generation())

    incremental = _table(stage)
    assert incremental == _survey(stage)
    stage.ctx.tree_state().rebuild()
    assert _table(stage) == incremental


# ------------------------------------------------------------------ 거절


def test_the_concept_itself_or_its_descendant_as_new_parent_is_refused() -> None:
    stage = WriteStage()
    concept = stage.plant("컨셉", CONCEPT)
    nested = stage.plant("안쪽 컨셉", CONCEPT, concept)

    for target in (concept, nested):
        (values,) = _refused(stage, concept, target)
        assert values["argument_name"] == "new_parent_no"
        assert values["expected"] == EXPECTED_OUTSIDE_SUBTREE
        assert values["actual"] == target


def test_a_non_concept_target_is_refused() -> None:
    stage = WriteStage()
    upper = stage.plant("상위 컨셉", CONCEPT)
    design = stage.plant("설계", STRUCTURE, stage.plant("컨셉", CONCEPT))

    (values,) = _refused(stage, design, upper)

    assert values["argument_name"] == "concept_no"
    assert values["expected"] == [CONCEPT]
    assert values["actual"] == STRUCTURE


def test_a_superseded_concept_is_refused() -> None:
    stage = WriteStage()
    upper = stage.plant("상위 컨셉", CONCEPT)
    old = stage.plant("옛 컨셉", CONCEPT)
    knot = stage.knot_under(stage.plant("근거 컨셉", CONCEPT))
    successor = stage.plant("새 컨셉", CONCEPT)
    stage.supersede(old, successor, knot)

    (values,) = _refused(stage, old, upper)

    assert values["argument_name"] == "concept_no"
    assert values["node_state"] == NODE_STATE_SUPERSEDED
    assert values["expected"] == successor


def test_a_parent_that_is_neither_concept_nor_generation_is_refused() -> None:
    stage = WriteStage()
    concept = stage.plant("옮길 컨셉", CONCEPT)
    design = stage.plant("설계", STRUCTURE, stage.plant("다른 컨셉", CONCEPT))

    for parent, tag in ((design, STRUCTURE), (ROOT_ITEM_NO, PROJECT_ID)):
        (values,) = _refused(stage, concept, parent)
        assert values["argument_name"] == "new_parent_no"
        assert values["parent_stage_tag"] == tag
        assert values["actual"] == tag
        assert values["expected"] == [GENERATION, CONCEPT]


def test_a_move_to_where_it_already_hangs_is_refused() -> None:
    stage = WriteStage()
    upper = stage.plant("상위 컨셉", CONCEPT)
    lower = stage.plant("하위 컨셉", CONCEPT, upper)

    (values,) = _refused(stage, lower, upper)

    assert values["argument_name"] == "new_parent_no"
    assert values["parent_no"] == upper
    # 고칠 값을 싣는다 — 지금 부모가 아닌 concept이나 세대.
    assert values["expected"] == f"a concept or generation other than {upper}"


def test_a_body_mismatch_is_refused() -> None:
    stage = WriteStage()
    upper = stage.plant("상위 컨셉", CONCEPT)
    concept = stage.plant("컨셉", CONCEPT, body="읽은 본문")

    (values,) = _refused(stage, concept, upper, body="지어낸 본문")

    assert values["argument_name"] == "expected_body_text"
    assert values["expected"] == "읽은 본문"


def test_a_blank_reason_never_reaches_the_store() -> None:
    stage = WriteStage()
    upper = stage.plant("상위 컨셉", CONCEPT)
    concept = stage.plant("컨셉", CONCEPT)
    before = _snapshot(stage)

    with pytest.raises(ValueError, match="no reason"):
        _move(stage, concept, upper, reason="   ")

    assert _snapshot(stage) == before


def test_the_subtree_move_door_still_refuses_a_verdict_bearing_concept() -> None:
    """컨셉 아래 층의 규칙은 그대로다 — 기존 문은 매듭 있는 subtree를 안 옮긴다."""
    stage = WriteStage()
    upper = stage.plant("상위 컨셉", CONCEPT)
    concept, knot = _closed_concept(stage, "닫힌 컨셉")

    with pytest.raises(WriteRejection) as caught:
        RelocateOp(
            item_no=concept,
            current_body=stage.body_of(concept),
            new_parent_ref=upper,
            now=stage.tick(),
            reason=REASON,
        ).apply(stage.ctx)

    refusal = caught.value.refusals()[0]
    assert refusal.code == REFUSAL_NOT_RECOVERABLE
    assert refusal.values["reason_tag"] == REASON_SUBTREE_HAS_VERDICT
    assert knot in refusal.values["verdict_node_nos"]


# ------------------------------------------------------------------ 지도·보관


def test_the_map_context_carries_every_concept_level_top_down() -> None:
    stage = WriteStage()
    upper = stage.plant("상위 컨셉", CONCEPT)
    middle = stage.plant("가운데 컨셉", CONCEPT, upper)
    lower = stage.plant("아래 컨셉", CONCEPT, middle)
    leaf = stage.plant("열린 설계", STRUCTURE, lower)

    report = TodoMap(stage.ctx).build(max_chars=10_000)

    entry = next(e for e in report.entries() if e.item_no == leaf)
    assert entry.ancestor_gists == (
        "기본 세대",
        "상위 컨셉",
        "가운데 컨셉",
        "아래 컨셉",
    )
    numbers = {e.item_no for e in report.entries()}
    assert not numbers & {upper, middle, lower}, "그루핑 조상은 행이 아니다"


def test_a_concept_move_survives_a_backup_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "store.sqlite3"
    stage = WriteStage(str(path))
    upper = stage.plant("상위 컨셉", CONCEPT)
    concept, _ = _closed_concept(stage, "옮길 컨셉")
    _move(stage, concept, upper)
    states = _table(stage)

    source = open_database(str(path))
    StoreArchive(source).export_to(tmp_path / "archive")
    source.close()
    restored: sqlite3.Connection = open_database(
        str(tmp_path / "restored.sqlite3")
    )
    install_schema(restored)
    StoreArchive(restored).import_from(tmp_path / "archive")

    rows = restored.execute(
        "SELECT child_no, old_parent, new_parent, cause, reason"
        " FROM derivation_migration"
    ).fetchall()
    assert rows == [
        (concept, stage.generation(), upper, CAUSE_RELOCATION, REASON)
    ]
    assert restored.execute(
        "SELECT born_parent, current_parent FROM derivation WHERE item_no = ?",
        (concept,),
    ).fetchone() == (stage.generation(), upper)
    restored_states = {
        int(row[0]): str(row[1])
        for row in restored.execute("SELECT item_no, state FROM tree_state")
    }
    assert restored_states == {
        number: row[0] for number, row in states.items()
    }
    restored.close()
