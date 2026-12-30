"""계층구조 조회의 공개 계약.

과녁 다섯: **기점의 두 병은 다른 병이다**(부재 ⊥ 삭제 — 조용한 빈 트리 금지) ·
**«전체»는 루트에서 한 칸만 열거한다**(상태가 표에서 오므로 안
볼 가지를 걷지 않는다) · **루트 행은 내지 않는다** · **차례는 층 절 순서 +
절 안 최근순이고 구조는 깊이·부모 열이 나른다** · **깊이·노드 상한은
열거만 자르고 상태를 미상으로 만들지 않는다**.
"""

from __future__ import annotations

import pytest
from write_stage import CONCEPT, GENERATION, REFLECTION, STRUCTURE, WriteStage

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
)
from lncontext.body.hierarchy_view import HierarchyView
from lncontext.body.item_store import ItemStore
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.tree_status import RESOLVED, OPEN, SUPERSEDED, UNKNOWN
from lncontext.body.read_rejection import ReadRejection
from lncontext.interface_text import (
    NODE_STATE_ABSENT,
    NODE_STATE_DELETED,
    REFUSAL_FIX_ARGUMENT,
)


def test_an_absent_origin_and_a_deleted_origin_are_different_illnesses(
) -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT, body="본문")
    view = HierarchyView(stage.ctx)

    with pytest.raises(ReadRejection) as absent:
        view.build(origin=777)
    absent_refusal = absent.value.refusal()
    assert absent_refusal.code == REFUSAL_FIX_ARGUMENT
    assert absent_refusal.values["argument_name"] == "subtree_root_no"
    assert absent_refusal.values["node_state"] == NODE_STATE_ABSENT

    stage.ctx.items().append_revision(
        birth=stage.ctx.birth_issuer().issue(),
        item_no=concept,
        verb="delete",
        gist="",
        body="",
        body_digest=ItemStore.digest_of("본문"),
        captured_at=stage.tick(),
        knot_ref=1,
    )
    with pytest.raises(ReadRejection) as deleted:
        view.build(origin=concept)
    deleted_refusal = deleted.value.refusal()
    assert deleted_refusal.values["node_state"] == NODE_STATE_DELETED
    # 삭제에는 판 서수가 함께 실린다 — 이력을 이어 묻는 좌표다.
    assert deleted_refusal.values["revision_ordinal"] == 2


def test_the_whole_tree_origin_lists_the_roots_without_the_root_row() -> None:
    # «전체» = 루트에서 시작하되 루트 행은 내지 않는다(뿌리 목록만).
    stage = WriteStage()
    # 루트의 자식은 세대뿐이므로 뿌리 목록 = 세대 목록이다.
    first = stage.plant("세대 0.2", GENERATION)
    second = stage.plant("세대 0.3", GENERATION)
    stage.plant("컨셉 하나", CONCEPT, first)

    report = HierarchyView(stage.ctx).build()
    numbers = tuple(row.item_no for row in report.rows())
    assert ROOT_ITEM_NO not in numbers
    assert numbers == (second, first)  # 절 안 최근순.
    assert report.surveyed() > len(numbers)  # 루트도 열거에는 들어 있다.
    # 기점을 안 준 요청이라 경계에 기점 칸이 서지 않는다 — 그 부재가 곧
    # «이 답은 뿌리 목록»이라는 사실이다.
    assert "origin_no" not in report.boundary()


def test_rows_are_ordered_by_the_process_definition_sections() -> None:
    # 층 절의 차례는 ProcessDefinition에서 읽는다(지도가 어휘를 복제하지 않는다).
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    rungs = stage.ladder(concept)
    record = stage.plant("시험 기록", REFLECTION, rungs[-1])

    report = HierarchyView(stage.ctx).build(origin=concept)
    tags = report.section_tags()
    order = stage.ctx.process_definition().chain_order()
    assert tags == tuple(tag for tag in order if tag in tags)
    assert report.rows()[0].item_no == concept  # 기점 자신이 첫 절의 행이다.
    assert record in tuple(row.item_no for row in report.rows_in(REFLECTION))
    assert design in tuple(row.item_no for row in report.rows_in(STRUCTURE))


def test_a_row_carries_the_state_the_open_leaf_flag_and_the_heir() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    knot = stage.knot_under(design)
    successor = stage.plant("후계 설계", STRUCTURE, concept)
    stage.supersede(design, successor, knot)

    report = HierarchyView(stage.ctx).build(origin=concept)
    withdrawn = report.row_of(design)
    assert withdrawn is not None
    assert withdrawn.state == SUPERSEDED
    assert withdrawn.successor_no == successor
    assert withdrawn.gist == "설계"
    assert withdrawn.stage_tag == STRUCTURE
    assert withdrawn.current_parent == concept
    assert withdrawn.depth == 1

    heir = report.row_of(successor)
    assert heir is not None
    assert heir.state == OPEN and heir.is_open_leaf is True

    # 근거(매듭)를 품은 가지는 물러난 node 아래 남는다 —
    # 후계로 간 것은 없고, 남은 가지의 행은 이행 표식 없이 제자리에 선다.
    assert stage.ctx.edges().children_current(successor) == ()
    (kept,) = stage.ctx.edges().children_current(design)
    kept_row = report.row_of(kept)
    assert kept_row is not None
    assert kept_row.current_parent == design
    assert kept_row.has_migrated is False


def test_a_filter_narrows_the_rows_but_never_the_boundary() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    closed = stage.plant("닫힌 가지", STRUCTURE, concept)
    stage.knot_under(closed)
    open_branch = stage.plant("열린 가지", STRUCTURE, concept)

    report = HierarchyView(stage.ctx).build(origin=concept, states=(OPEN,))
    numbers = tuple(row.item_no for row in report.rows())
    assert open_branch in numbers
    assert closed not in numbers
    assert all(row.state == OPEN for row in report.rows())
    # 걸린 필터는 경계가 그대로 든다 — 좁혀진 것은 행이지 경계가 아니다.
    assert report.boundary()["state_filter"] == [OPEN]
    assert report.boundary()["row_count"] == len(numbers)
    assert report.surveyed() > len(numbers)


def test_zero_rows_is_a_boundary_not_silence() -> None:
    # 0건은 거절이 아니라 «무엇이 0인가·어디까지 봤나»를 실은 정상 응답.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    stage.knot_under(concept)

    report = HierarchyView(stage.ctx).build(origin=concept, states=(SUPERSEDED,))
    assert report.is_empty() is True
    boundary = report.boundary()
    assert boundary["row_count"] == 0
    assert boundary["surveyed_count"] >= 1
    assert report.surveyed() >= 1


def test_a_parent_with_two_knots_is_flagged_for_review() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    rungs = stage.ladder(concept)
    stage.plant("결론 하나", REFLECTION, rungs[-1], disposition="done")
    stage.plant("결론 둘", REFLECTION, rungs[-1], disposition="changed")

    report = HierarchyView(stage.ctx).build(origin=concept)
    parent = report.row_of(rungs[-1])
    assert parent is not None
    assert parent.child_knot_count == 2
    assert parent.needs_review() is True
    assert parent.state == RESOLVED


def test_the_whole_tree_query_enumerates_only_the_root_and_one_rank() -> None:
    """«전체»는 루트에서 **한 칸만** 열거한다 — 저장소 크기와 무관하다.

    옛 경로는 행을 한 칸만 내면서 상태 계산은 전수로 돌았다. 상태가 표에서 오는
    지금은 볼 필요가 없는 가지를 걷지 않는다 — 훑은 노드 수가 그 증거다.
    """
    stage = WriteStage()
    first = stage.plant("세대 0.2", GENERATION)
    second = stage.plant("세대 0.3", GENERATION)
    deep = stage.plant("컨셉 하나", CONCEPT, first)
    stage.plant("설계 하나", STRUCTURE, deep)

    report = HierarchyView(stage.ctx).build()
    assert tuple(row.item_no for row in report.rows()) == (second, first)
    # 루트 + 세대 둘 = 3. 그 아래 사슬은 열거되지 않았다.
    assert report.surveyed() == 3
    # 못 본 가지는 숨기지 않는다 — 잘림 표식과 경계의 진술이 함께 말한다.
    cut = report.row_of(first)
    assert cut is not None and cut.truncated_by is not None
    assert report.boundary()["truncated_nos"] == [first]
    # 잘림이 상태를 미상으로 만들지 않는다.
    assert cut.state == OPEN


def test_a_node_budget_cuts_the_enumeration_but_never_the_state() -> None:
    """노드 상한은 폭주 방지 밸브로 남되 상태를 흐리지 않는다."""
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    closed = stage.plant("닫힌 가지", STRUCTURE, concept)
    stage.knot_under(closed)

    report = HierarchyView(stage.ctx).build(origin=concept, node_budget=2)
    assert report.surveyed() == 2
    row = report.row_of(concept)
    assert row is not None
    # 닫힌 가지를 못 봤어도 기점의 상태는 표가 준 그대로다(미상 없음).
    assert row.state == RESOLVED
    # 잘림이 상태를 미상으로 만들지 않는다 — 어느 행에도 미상이 없고, 답은
    # 여전히 파생 상태 표가 준 **계산된 상태**다.
    assert all(other.state != UNKNOWN for other in report.rows())
    assert report.boundary()["derived_state_table_repaired_flag"] is True
