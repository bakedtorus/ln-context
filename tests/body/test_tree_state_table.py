"""파생 상태 표의 공개 계약 — 설계의 검증 넷.

과녁(설계 «검증은 다섯이다»의 앞 넷 — 다섯째 실측은 게이트가 아니라
프로브다):

1. **등가** — 임의의 폼 열을 돌린 뒤 표 전량과 루트 후위 훑기가 노드별로 같다.
   한 노드 계산과 전량 훑기가 같은 술어를 쓰므로 둘이 갈리면 그것이 결함이다.
2. **가시** — 형제 연결이 눕힌 사건이 다른 연결의 **다음 읽기**에 표로 보인다.
3. **낡음의 자백** — 워터마크를 손으로 어긋내면 다음 읽기가 오류 로그와 함께
   재구축해 등가를 회복한다.
4. **상향** — 워터마크 행이 없는 옛 저장소를 열면 설치에서 표가 선다.

★삭제의 몫은 폼이 아니라 표 층위에서 본다: §6의 세 검증이 동시에 만족될 수 없어
삭제 폼이 지금 어떤 항목도 지나지 못하기 때문이다(``test_delete_op.py`` 가 그
공백을 관측으로 못박아 두었다). 표가 지는 것 — «행을 지운다»와 «후계가 사라지면
물러남이 풀린다» — 은 그 공백과 무관하게 지금 참이어야 한다.
"""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Tuple

import pytest
from state_fuzz import StateFuzz
from write_stage import CONCEPT, STRUCTURE, WriteStage

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
)
from lncontext.body.body_assembly import attach_body_context, build_body_context
from lncontext.body.hierarchy_view import HierarchyView
from lncontext.body.item_store import ItemStore
from lncontext.body.schema import (
    ROOT_ITEM_NO,
    TREE_STATE_TABLE,
    TREE_STATE_WATERMARK_TABLE,
)
from lncontext.body.supersede_op import SupersedeWithExistingOp
from lncontext.body.todo_map import TodoMap
from lncontext.body.tree_status import OPEN, SUPERSEDED

WIDE = 10_000
SEEDS = tuple(range(30))
STEPS = 60


# ------------------------------------------------------------------ 1) 등가


@pytest.mark.parametrize("seed", SEEDS)
def test_the_table_equals_a_root_survey_after_any_sequence_of_forms(
    seed: int,
) -> None:
    """★임의의 폼 열 뒤 표 전량 = 루트 후위 훑기(설계 검증)."""
    fuzz = StateFuzz(seed)
    fuzz.run(STEPS)
    assert fuzz.moves, "폼이 하나도 안 돌면 이 시험은 아무것도 안 본다"
    assert fuzz.table_rows() == fuzz.survey_rows(), (
        f"씨앗 {seed}의 폼 열에서 표와 훑기가 갈렸다: {fuzz.moves}"
    )


def test_the_table_equals_the_survey_after_every_single_form() -> None:
    """폼 **하나마다** 대조한다 — 갈리는 순간을 그 자리에서 잡는 눈금."""
    fuzz = StateFuzz(seed=4_242)
    for step in range(STEPS):
        fuzz.run(1)
        assert fuzz.table_rows() == fuzz.survey_rows(), (
            f"{step}번째 폼({fuzz.moves[-1:]})에서 갈렸다"
        )


def test_the_watermark_follows_the_event_columns_after_each_form() -> None:
    """폼이 끝나면 워터마크가 사건 열 셋의 현재 끝과 같다."""
    stage = WriteStage()
    table = stage.ctx.tree_state()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    assert table.is_fresh() is True
    stage.plant("설계", STRUCTURE, concept)
    assert table.watermark() == table.event_end()


# ------------------------------------------------------------------ 2) 가시


def test_a_sibling_connections_commit_is_visible_to_the_next_read(
    tmp_path: Path,
) -> None:
    """형제 연결이 눕힌 사건이 다른 연결의 다음 읽기에 표로 보인다.

    직렬은 파일 잠금이 주고 표는 그 잠금 안에서 갱신되므로,
    읽는 쪽은 «내가 못 본 사건»을 워터마크 대조에서 만나지 않는다 — 이미 반영된
    표를 그대로 읽는다.
    """
    path = str(tmp_path / "store.sqlite3")
    writer = WriteStage(database_path=path)
    concept = writer.plant(CONCEPT_ID, CONCEPT)
    reader = attach_body_context(path)
    try:
        first = TodoMap(reader).build(max_chars=WIDE)
        assert concept in [entry.item_no for entry in first.entries()]

        design = writer.plant("설계", STRUCTURE, concept)
        second = TodoMap(reader).build(max_chars=WIDE)
        numbers = [entry.item_no for entry in second.entries()]
        # 새 잎이 보이고, 그루핑으로 열린 조상은 행에서 빠진다.
        assert design in numbers and concept not in numbers
        assert reader.tree_state().is_fresh() is True
    finally:
        reader.rollback()


# --------------------------------------------------------------- 3) 낡음


def _corrupt(path: str) -> None:
    """워터마크를 손으로 어긋내고 행 하나를 거짓으로 만든다 — 낡음의 재현."""
    raw = sqlite3.connect(path)
    try:
        raw.execute(
            f"UPDATE {TREE_STATE_WATERMARK_TABLE} SET birth = birth - 1"
        )
        raw.execute(
            f"UPDATE {TREE_STATE_TABLE} SET is_open_leaf = 0"
            " WHERE is_open_leaf = 1"
        )
        raw.commit()
    finally:
        raw.close()


def test_a_hand_skewed_watermark_is_loud_and_rebuilds_on_the_next_read(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """★워터마크가 어긋나면 오류 로그 + 전량 재구축으로 등가가 회복된다."""
    path = str(tmp_path / "store.sqlite3")
    stage = WriteStage(database_path=path)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    _corrupt(path)
    assert stage.ctx.tree_state().is_fresh() is False

    with caplog.at_level(logging.ERROR, logger="lncontext.body"):
        report = TodoMap(stage.ctx).build(max_chars=WIDE)

    assert "the table lags the events" in caplog.text
    assert [entry.item_no for entry in report.entries()] == [design]
    assert stage.ctx.tree_state().is_fresh() is True
    survey = stage.ctx.projection().tree_survey(ROOT_ITEM_NO)
    assert {
        state.item_no: state.is_open_leaf for state in survey.each()
    } == {
        row.item_no: row.is_open_leaf
        for row in stage.ctx.tree_state().each()
    }


def test_a_missing_row_under_a_current_node_is_loud_and_rebuilt(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """행 결손은 조용한 «자식 없음»이 아니라 오류 + 그 자리 재구축이다."""
    path = str(tmp_path / "store.sqlite3")
    stage = WriteStage(database_path=path)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    raw = sqlite3.connect(path)
    try:  # 워터마크는 그대로 둔다 — 대조를 지나 «행만 없는» 자리를 만든다.
        raw.execute(
            f"DELETE FROM {TREE_STATE_TABLE} WHERE item_no = ?", (design,)
        )
        raw.commit()
    finally:
        raw.close()

    with caplog.at_level(logging.ERROR, logger="lncontext.body"):
        report = HierarchyView(stage.ctx).build(origin=concept)

    assert "no row in the derived state table" in caplog.text
    row = report.row_of(design)
    assert row is not None and row.state == OPEN
    assert stage.ctx.tree_state().row_of(design) is not None


# --------------------------------------------------------------- 4) 상향


def test_a_store_without_the_two_tables_gets_them_at_install(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """★표가 없는 옛 저장소를 열면 설치 트랜잭션 안에서 전량이 선다."""
    path = str(tmp_path / "store.sqlite3")
    stage = WriteStage(database_path=path)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    stage.plant("설계", STRUCTURE, concept)
    before = {
        row.item_no: row.state for row in stage.ctx.tree_state().each()
    }
    stage.ctx.rollback()

    raw = sqlite3.connect(path)
    try:
        raw.executescript(
            f"DROP TABLE {TREE_STATE_TABLE};"
            f" DROP TABLE {TREE_STATE_WATERMARK_TABLE};"
        )
        raw.commit()
    finally:
        raw.close()

    with caplog.at_level(logging.INFO, logger="lncontext.body"):
        reopened = build_body_context(path)
    assert "no watermark row" in caplog.text
    assert {
        row.item_no: row.state for row in reopened.tree_state().each()
    } == before
    assert reopened.tree_state().is_fresh() is True
    reopened.rollback()


def test_attaching_before_the_upgrade_answers_by_survey_and_is_loud(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """★상향 전 저장소에 «따라붙는 연결»이 붙으면 그 한 판은 훑기로 답한다.

    훅은 설치를 안 하는 연결로 붙는다(DDL은 첫 연결의 몫). 표가 아예 없는 자리에서
    지도가 죽으면 세션 주입이 통째로 비고, 조용히 빈 답을 내면 «열린 일이 없다»가
    된다 — 셋째 길(오류 로그 + 훑기 한 판)이 그 사이에 선다.
    """
    path = str(tmp_path / "store.sqlite3")
    stage = WriteStage(database_path=path)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    stage.plant("설계", STRUCTURE, concept)
    expected = TodoMap(stage.ctx).build(4000)
    stage.ctx.rollback()

    raw = sqlite3.connect(path)
    try:
        raw.executescript(
            f"DROP TABLE {TREE_STATE_TABLE};"
            f" DROP TABLE {TREE_STATE_WATERMARK_TABLE};"
        )
        raw.commit()
    finally:
        raw.close()

    attached = attach_body_context(path)
    try:
        with caplog.at_level(logging.ERROR, logger="lncontext.body"):
            report = TodoMap(attached).build(4000)
        assert "not in the schema yet" in caplog.text
        assert [e.item_no for e in report.entries()] == [
            e.item_no for e in expected.entries()
        ]
        assert (
            "answered by walking the tree instead"
            in report.boundary_statement()
        )
    finally:
        attached.rollback()


def test_installing_twice_does_not_rebuild_the_table(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """설치는 멱등이다 — 이미 선 표를 다시 세우지 않는다(값이 아니라 일)."""
    path = str(tmp_path / "store.sqlite3")
    stage = WriteStage(database_path=path)
    stage.plant(CONCEPT_ID, CONCEPT)
    stage.ctx.rollback()
    with caplog.at_level(logging.INFO, logger="lncontext.body"):
        reopened = build_body_context(path)
    assert "in full" not in caplog.text
    reopened.rollback()


# ------------------------------------------------------- 삭제의 몫(표 층위)


def _assert_equals_survey(stage: WriteStage) -> None:
    """표 전량 = 루트 후위 훑기 — 삭제 뒤에도 같은 오라클로 잰다."""
    survey = stage.ctx.projection().tree_survey(ROOT_ITEM_NO)
    assert {
        state.item_no: (state.state, state.close_no, state.is_open_leaf)
        for state in survey.each()
    } == {
        row.item_no: (row.state, row.close_no, row.is_open_leaf)
        for row in stage.ctx.tree_state().each()
    }


def _hand_delete(stage: WriteStage, item_no: int) -> None:
    """삭제 판 하나를 손으로 눕힌다 — 삭제 폼이 지날 수 없는 자리의 대역.

    §6의 세 검증(CAS·매듭 덮음·엄격 잎)이 동시에 만족될 수 없어 op으로는 이
    상태를 만들 수 없다. 표가 지는 몫은 그 공백과 무관하게 참이어야 하므로,
    사건만 손으로 눕히고 표의 갱신을 표 자신의 문으로 부른다.
    """
    head = stage.ctx.items().head(item_no)
    assert head is not None
    stage.ctx.items().append_revision(
        birth=stage.ctx.birth_issuer().issue(),
        item_no=item_no,
        verb="delete",
        gist="",
        body="",
        body_digest=ItemStore.digest_of(head.body),
        captured_at=stage.tick(),
        knot_ref=1,
    )


def test_a_deleted_item_loses_its_row_and_its_parent_is_recomputed() -> None:
    """삭제된 항목은 행을 갖지 않고 부모가 그 자리에서 다시 선다."""
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    table = stage.ctx.tree_state()
    assert table.row_of(concept) is not None
    concept_row = table.row_of(concept)
    assert concept_row is not None and concept_row.is_open_leaf is False

    _hand_delete(stage, design)
    table.forget(design)
    table.refresh_chains([concept])

    assert table.row_of(design) is None
    restored = table.row_of(concept)
    assert restored is not None and restored.is_open_leaf is True
    _assert_equals_survey(stage)


def test_deleting_a_successor_releases_the_withdrawal_it_held() -> None:
    """후계가 사라지면 그 대상의 물러남이 풀린다 — 물러남은 계산이다.

    후계를 **잎**으로 세우는 것이 이 무대의 조건이다: 삭제는 엄격 잎에만 서므로
    자식을 데려간 후계를 지우는 열은 애초에 존재할 수 없다. 리프 한정
    대체(의 잎 갈래)가 정확히 그 모양을 만든다.
    """
    stage = WriteStage()
    elsewhere = stage.plant("근거 컨셉", CONCEPT)
    knot = stage.knot_under(elsewhere, prefix="근거길")
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    successor = stage.plant("설계 B", STRUCTURE, concept, body="B의 본문")
    SupersedeWithExistingOp(
        target_no=target,
        successor_no=successor,
        target_current_body="A의 본문",
        successor_current_body="B의 본문",
        knot_no=knot,
        corpus=stage.corpus,
        now=stage.tick(),
    ).apply(stage.ctx)
    table = stage.ctx.tree_state()
    withdrawn = table.row_of(target)
    assert withdrawn is not None and withdrawn.state == SUPERSEDED

    _hand_delete(stage, successor)
    table.forget(successor)
    affected: Tuple[int, ...] = (
        *stage.ctx.edges().superseded_targets_of(successor),
        concept,
    )
    assert target in affected
    table.refresh_chains(affected)

    released = table.row_of(target)
    assert released is not None and released.state == OPEN
    assert table.row_of(successor) is None
    _assert_equals_survey(stage)
