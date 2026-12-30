"""TODO 지도의 공개 계약 — «열린 것만» 경로.

과녁 넷: **행이 되는 것은 열린 잎 + 미상뿐**(그루핑으로 열린 조상은 행이 아니라
문맥이다 — 조상을 행으로 세면 사슬 하나가 층마다 한 줄씩 뜬다) · **층 절의
구분·순서는 ProcessDefinition에서 읽는다**(지도가 어휘를 복제하지 않는다) ·
**0건은 침묵이 아니라 경계의 진술** · **예산에 못 담은 것은 loud하게 말한다**
(이 지도에서 조용히 사라지는 것은 기능 손실이 아니라 규율 손실).

다섯째 과녁(2026-08-17): **닫힘이 표현되지 않는 갈래의 잎은 행이 아니다** — 그
갈래엔 반성이 없어 «닫힐 수 있는데 안 닫힘»이 성립하지 않는다. 걸러낸 수는 경계의
진술이 말하고, 걸러낼 것이 없으면 진술의 문면은 예전 그대로다.

여섯째: 기점 밖으로 밀려난 열린 잎은 계수로 경계에 실린다. 그리고
**미상 행은 이 경로에서 생기지 않는다** — 깊이·노드 상한은 행을
자를 뿐 상태를 흐리지 않는다. 이 파일은 **기점 인자가 주어진 판**을 본다 — 기점이
없을 때의 판(최근 쓰기의 경로)은 ``test_todo_map_recent.py`` 가 본다.
"""

from __future__ import annotations

from typing import Tuple

import pytest
from write_stage import (
    BEHAVIOUR,
    CONCEPT,
    STOREHOUSE,
    STRUCTURE,
    WAREHOUSE,
    WriteStage,
    warehouse_stage_definition,
)

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
)
from lncontext.body.number_ranges import unfolded
from lncontext.body.read_rejection import ReadRejection
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.notice import Notice
from lncontext.interface_text import (
    NODE_STATE_ABSENT,
    NOTICE_SECTION_ROWS_DROPPED,
    REFUSAL_FIX_ARGUMENT,
)
from lncontext.body.todo_map import TodoMap
from lncontext.body.todo_report import TodoReport
from lncontext.body.tree_status import UNKNOWN

WIDE = 10_000


def test_only_open_leaves_are_rows_and_grouping_ancestors_are_context(
) -> None:
    stage = WriteStage()
    concept = stage.plant("컨셉 가", CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    leaf = stage.plant("동작", BEHAVIOUR, design)
    lone = stage.plant("컨셉 나", CONCEPT)

    report = TodoMap(stage.ctx).build(max_chars=WIDE, origin=stage.generation())
    numbers = tuple(entry.item_no for entry in report.entries())
    assert leaf in numbers and lone in numbers
    # 그루핑으로 열린 조상은 행이 아니다.
    assert concept not in numbers and design not in numbers

    entry = next(e for e in report.entries() if e.item_no == leaf)
    # 조상 사슬은 세대부터 실린다(컨셉의 파생 부모).
    assert entry.ancestor_gists == ("기본 세대", "컨셉 가", "설계")
    assert "context: 기본 세대 › 컨셉 가 › 설계" in entry.line()


def test_sections_follow_the_process_definition_chain_order() -> None:
    stage = WriteStage()
    concept = stage.plant("컨셉 가", CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    stage.plant("동작", BEHAVIOUR, design)
    stage.plant("컨셉 나", CONCEPT)

    report = TodoMap(stage.ctx).build(max_chars=WIDE, origin=stage.generation())
    order = stage.ctx.process_definition().chain_order()
    seen = [
        tag
        for tag in order
        if any(entry.stage_tag == tag for entry in report.entries())
    ]
    assert seen == [CONCEPT, BEHAVIOUR]
    assert report.blocks()[0].startswith("■ concept")
    assert report.blocks()[1].startswith("■ behaviour")
    # 절 안은 최근순(번호 내림차순) — 구조는 문맥이 나른다.
    concept_lines = report.blocks()[0].splitlines()[1:]
    assert concept_lines[0].startswith("[")


def test_a_closed_chain_leaves_the_map_empty_but_never_silent() -> None:
    # 열린 잎 0건은 침묵이 아니라 경계의 진술이다(마지막).
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    stage.knot_under(concept)

    report = TodoMap(stage.ctx).build(max_chars=WIDE, origin=ROOT_ITEM_NO)
    assert report.is_empty() is True
    assert report.text() == ""
    statement = report.boundary_statement()
    assert "open leaves: 0" in statement
    # 닫힌 세대는 기본 기점이 아니므로 기점은 루트로 내려온다.
    assert "origin: the project root" in statement
    assert "open-leaf rows of the derived state table (0)" in statement
    # 응답이 싣는 칸도 같은 사실을 값으로 답한다.
    boundary = report.boundary()
    assert boundary["open_leaf_count"] == 0
    assert boundary["derived_state_table_repaired_flag"] is True


def test_a_depth_limit_drops_deep_rows_without_making_them_unknown() -> None:
    """깊이 상한은 **행을 자를 뿐** 상태를 흐리지 않는다.

    옛 경로에서는 이 자리가 «미상»을 만들었다 — 상태를 훑기가 세는 동안 못 본
    가지가 닫힘 판정을 오염시켰기 때문이다. 상태가 표에서 오는 지금은 잘림이
    계산에 없고(:data:`~lncontext.body.tree_status.UNKNOWN` 이 표에 앉을 수
    없다), 넘친 것은 조용히 사라지는 대신 경계의 진술이 계수로 말한다.
    """
    stage = WriteStage()
    concept = stage.plant("컨셉 가", CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    deep = stage.plant("동작", BEHAVIOUR, design)
    near = stage.plant("컨셉 나", CONCEPT)

    report = TodoMap(stage.ctx).build(max_chars=WIDE, origin=stage.generation(), max_depth=1)
    numbers = tuple(entry.item_no for entry in report.entries())
    # 기본 기점(열린 세대)에서 한 칸 — 그 아래 열린 잎만 행이다.
    assert numbers == (near,)
    assert deep not in numbers
    assert report.unknown_entries() == ()
    assert not any(entry.state == UNKNOWN for entry in report.entries())
    assert "beyond the depth limit: 1" in report.boundary_statement()
    assert report.boundary()["extras"]["beyond_depth_max"] == 1


def test_a_migrated_leaf_says_its_context_changed() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    leaf = stage.plant("동작", BEHAVIOUR, design)

    entry = next(
        e
        for e in TodoMap(stage.ctx).build(max_chars=WIDE, origin=stage.generation()).entries()
        if e.item_no == leaf
    )
    assert entry.has_migrated is False
    assert "migrated" not in entry.line()


def test_a_narrow_budget_keeps_the_top_section_and_says_what_it_dropped(
) -> None:
    # 절마다 fitting + 최상위 하나만 headed — 통째로 비면 거짓말이 된다.
    stage = WriteStage()
    concept = stage.plant("컨셉 가", CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    stage.plant("동작", BEHAVIOUR, design)
    for index in range(3):
        stage.plant(f"컨셉 {index}", CONCEPT)

    report = TodoMap(stage.ctx).build(max_chars=30, origin=stage.generation())
    assert report.blocks()  # 최상위 절은 살아 있다(headed의 보장 줄).
    assert report.was_truncated() is True
    # 못 담은 것은 종류 하나와 그 종류가 나르는 값들로 말한다.
    assert all(
        notice.kind == NOTICE_SECTION_ROWS_DROPPED
        for notice in report.notices()
    )
    assert any(
        notice.value("dropped_count") > 0 for notice in report.notices()
    )
    # 담긴 것과 있는 것은 다르다 — 행 전량은 언제나 물을 수 있다.
    assert len(report.entries()) > len(report.blocks()[0].splitlines()) - 1


def _named(notice: Notice) -> Tuple[int, ...]:
    """고지가 든 접힌 번호 범위를 푼다 — 짓는 규칙과 읽는 규칙을 한 벌로 건다."""
    return unfolded(notice.value("dropped_nos"))


def _missed(report: TodoReport, tag: str) -> Tuple[int, ...]:
    """*tag* 절에서 블록에 안 실린 행들의 번호 — 구현과 무관한 오라클.

    블록 문면에 그 행의 줄이 있는가로만 판정한다(계수 산술을 다시 쓰지 않는다).
    """
    carried = {line for block in report.blocks() for line in block.splitlines()}
    return tuple(
        entry.item_no
        for entry in report.entries()
        if entry.stage_tag == tag and entry.line() not in carried
    )


def test_a_partially_dropped_section_names_the_numbers_it_left_out() -> None:
    """계수뿐인 고지는 «무엇을 다시 물어야 하나»를 못 준다 — 번호를 동반한다."""
    stage = WriteStage()
    for index in range(8):
        stage.plant(f"컨셉 {index}", CONCEPT)

    full = TodoMap(stage.ctx).build(max_chars=WIDE, origin=stage.generation()).blocks()[0].splitlines()
    # 절 머리 + 앞 셋만 들어가는 몫(선두는 길이만·뒤따르는 줄은 길이+1).
    budget = len(full[0]) + sum(len(line) + 1 for line in full[1:4])

    report = TodoMap(stage.ctx).build(max_chars=budget, origin=stage.generation())
    dropped = _missed(report, CONCEPT)
    assert len(dropped) == 5
    notice = next(
        n for n in report.notices() if n.value("stage_tag") == CONCEPT
    )
    assert notice.value("dropped_count") == 5
    assert set(_named(notice)) == set(dropped)


def test_a_wholly_dropped_section_names_every_number_it_could_not_carry(
) -> None:
    """통째로 잘린 절도 계수가 아니라 번호로 말한다 — 두 갈래가 같은 규격이다."""
    stage = WriteStage()
    concept = stage.plant("컨셉 가", CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    leaf = stage.plant("동작", BEHAVIOUR, design)
    for index in range(3):
        stage.plant(f"컨셉 {index}", CONCEPT)

    report = TodoMap(stage.ctx).build(max_chars=30, origin=stage.generation())
    # 통째로 잘린 갈래는 «남은 자리가 몇 자였나»를 함께 든다 — 두 갈래를 가르는
    # 것은 문면의 낱말이 아니라 그 칸의 유무다.
    notice = next(
        n for n in report.notices() if n.value("remaining_chars") is not None
    )
    assert notice.value("stage_tag") == BEHAVIOUR
    assert notice.value("dropped_count") == 1
    assert _named(notice) == (leaf,)
    # 같은 판의 다른 갈래(부분 잘림)도 제 번호를 싣는다.
    partial = next(
        n for n in report.notices() if n.value("remaining_chars") is None
    )
    assert set(_named(partial)) == set(_missed(report, CONCEPT))


def test_leaves_that_cannot_reach_reflection_are_not_rows() -> None:
    """창고 갈래의 잎은 미결이 아니다 — 닫힘이 표현되지 않는 자리라서."""
    stage = WriteStage(initial_definition=warehouse_stage_definition())
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    leaf = stage.plant("동작", BEHAVIOUR, design)
    shelf = stage.plant("배경 가", WAREHOUSE)
    nested = stage.plant("배경 나", WAREHOUSE, shelf)

    report = TodoMap(stage.ctx).build(max_chars=WIDE, origin=stage.generation())
    numbers = tuple(entry.item_no for entry in report.entries())
    # 작업 갈래의 열린 잎은 그대로 행이다.
    assert leaf in numbers
    # 창고 갈래는 잎도(nested) 그루핑 조상도(shelf) 행이 아니다.
    assert nested not in numbers and shelf not in numbers
    assert not any(entry.stage_tag == WAREHOUSE for entry in report.entries())
    assert not any(
        block.startswith(f"■ {WAREHOUSE}") for block in report.blocks()
    )
    # 걸러낸 것은 조용히 사라지지 않는다 — 진술도 경계의 칸도 그 수를 말한다.
    assert (
        "so they are not rows: 1" in report.boundary_statement()
    )
    assert report.boundary()["extras"]["on_other_chains"] == 1


def test_the_default_storehouse_leaves_are_not_rows_either() -> None:
    """기본 표의 창고 갈래도 같은 부품이 거른다 — 주입 도메인만의 일이 아니다.

    지도에 새 분기를 두지 않았다는 것의 눈금이다: 걸러 내는 근거는 태그 이름이
    아니라 «처분 층에 닿는가»이고, 그 계산이 기본 표에서도 그대로 답한다.
    """
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    leaf = stage.plant("설계", STRUCTURE, concept)
    shelf = stage.plant("떠오른 것", STOREHOUSE)
    nested = stage.plant("가지친 것", STOREHOUSE, shelf)

    report = TodoMap(stage.ctx).build(max_chars=WIDE, origin=stage.generation())
    numbers = tuple(entry.item_no for entry in report.entries())
    assert leaf in numbers
    assert shelf not in numbers and nested not in numbers
    assert not any(entry.stage_tag == STOREHOUSE for entry in report.entries())
    assert (
        "so they are not rows: 1" in report.boundary_statement()
    )
    assert report.boundary()["extras"]["on_other_chains"] == 1


def test_the_basic_chain_boundary_statement_is_unchanged() -> None:
    # 걸러낼 갈래가 없으면 진술의 문면은 예전 그대로다(없는 갈래를 매번
    # 해명하면 경계의 진술이 잡음이 된다).
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    stage.plant("설계", STRUCTURE, concept)

    report = TodoMap(stage.ctx).build(max_chars=WIDE, origin=stage.generation())
    statement = report.boundary_statement()
    assert "closing is not expressed" not in statement
    assert statement.endswith("travels along as context.")
    # 0인 사유는 칸을 안 세운다 — 없는 갈래를 매번 해명하지 않는다.
    assert "extras" not in report.boundary()


def test_a_budget_below_one_is_a_loud_error_not_an_empty_map() -> None:
    stage = WriteStage()
    stage.plant(CONCEPT_ID, CONCEPT)
    with pytest.raises(ValueError, match="max_chars has to be 1 or more"):
        TodoMap(stage.ctx).build(max_chars=0)


# ----------------------------------------------------- 기점


def test_an_explicit_origin_narrows_the_map_to_that_subtree() -> None:
    """기점을 주면 그 아래만 — 계층구조와 **같은 인자**다."""
    stage = WriteStage()
    here = stage.plant("컨셉 가", CONCEPT)
    mine = stage.plant("설계", STRUCTURE, here)
    elsewhere = stage.plant("컨셉 나", CONCEPT)

    report = TodoMap(stage.ctx).build(max_chars=WIDE, origin=here)
    numbers = tuple(entry.item_no for entry in report.entries())
    assert numbers == (mine,)
    assert elsewhere not in numbers
    assert (
        "open leaves outside the origin: 1"
        in report.boundary_statement()
    )
    assert report.boundary()["extras"]["outside_origin"] == 1
    assert report.boundary()["origin_no"] == here
    # 기점 인자가 주어진 판은 재료가 그 기점이다.
    assert report.boundary()["map_basis"] == "given_origin"
    assert "routes_not_shown" not in report.boundary()
    # 조상 문맥은 기점까지만 오른다 — 기점 위는 이 판의 밖이다.
    assert report.entries()[0].ancestor_gists == ("컨셉 가",)


def test_an_absent_origin_is_refused_not_answered_as_zero() -> None:
    """없는 기점의 «0건»은 «다 끝냈다»와 구별되지 않는다."""
    stage = WriteStage()
    stage.plant(CONCEPT_ID, CONCEPT)
    with pytest.raises(ReadRejection) as caught:
        TodoMap(stage.ctx).build(max_chars=WIDE, origin=4_242)
    refusal = caught.value.refusal()
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert refusal.values["argument_name"] == "subtree_root_no"
    assert refusal.values["node_state"] == NODE_STATE_ABSENT


def test_a_node_budget_caps_the_rows_and_says_how_many_it_left(
) -> None:
    """노드 상한은 고른 행의 수에만 걸리고 넘친 수를 경계에 싣는다."""
    stage = WriteStage()
    for index in range(5):
        stage.plant(f"컨셉 {index}", CONCEPT)

    report = TodoMap(stage.ctx).build(max_chars=WIDE, origin=stage.generation(), node_budget=2)
    assert len(report.entries()) == 2
    assert (
        "rows dropped at the node limit: 3"
        in report.boundary_statement()
    )
    assert report.boundary()["extras"]["dropped_at_node_max"] == 3
    # 상태는 흐려지지 않는다 — 잘린 것은 행의 수뿐이다.
    assert report.unknown_entries() == ()
