"""트리 상태 계산의 공개 계약 — 후위 1패스.

과녁 다섯: **그루핑은 존재 한정·닫힘은 전칭**(형제 하나가 열려 있으면 조상은
열린다) · **이행 직후의 후계는 열린 전선이다**(옛 매듭에 안 덮인다) ·
**물러난 자식은 유효가지에서 빠진다**(조상을 잘못 열지도 닫지도 않는다) ·
**기록은 닫지 않는다**(처분 없는 반성 계열) · **잘림은 닫힘 판정만
오염시킨다**(규칙 셋).

무대는 실 2스텝이다(``write_stage``) — 손으로 조립한 트리는 시스템이 실제로 만들
수 있는 트리가 아니라, 술어가 그 위에서 참이어도 아무것도 증명하지 못한다.
"""

from __future__ import annotations

import pytest
from write_stage import (
    BEHAVIOUR,
    CONCEPT,
    REFLECTION,
    STRUCTURE,
    WriteStage,
)

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
)
from lncontext.body.tree_status import (
    ANOMALY_NEW_DERIVATION_UNDER_SUPERSEDED,
    RESOLVED,
    OPEN,
    TRUNCATED_BY_BUDGET,
    TRUNCATED_BY_DEPTH,
    UNKNOWN,
    SUPERSEDED,
)


def _state(stage: WriteStage, origin: int, item_no: int) -> str:
    node = stage.ctx.projection().tree_survey(origin).of(item_no)
    assert node is not None, f"훑은 범위에 {item_no}이 없다"
    return node.state


def test_one_open_sibling_keeps_the_ancestor_open_and_all_closed_closes_it(
) -> None:
    # 그루핑 — 열림은 증거 하나로 확정(존재 한정) ⊥ 닫힘은 전 가지를 요구(전칭).
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    first = stage.plant("가지 하나", STRUCTURE, concept)
    second = stage.plant("가지 둘", STRUCTURE, concept)
    stage.knot_under(first, prefix="첫째")

    assert _state(stage, concept, first) == RESOLVED
    assert _state(stage, concept, second) == OPEN
    assert _state(stage, concept, concept) == OPEN  # 형제 하나가 열려 있다.

    stage.knot_under(second, prefix="둘째")
    survey = stage.ctx.projection().tree_survey(concept)
    node = survey.of(concept)
    assert node is not None
    assert node.state == RESOLVED  # 전 가지가 닫혔다.
    assert node.close_no is not None and node.close_no > concept
    assert node.is_open_leaf is False


def test_the_successor_of_a_migration_is_an_open_leaf_not_a_closed_one(
) -> None:
    # ★— 갓 태어난 후계가 옛 매듭에 즉시 덮이면 전선에서 사라진다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    child = stage.plant("동작", BEHAVIOUR, design)
    knot = stage.knot_under(child)

    successor = stage.plant("후계 설계", STRUCTURE, concept)
    stage.supersede(design, successor, knot)

    survey = stage.ctx.projection().tree_survey(concept)
    node = survey.of(successor)
    assert node is not None
    # 물려받은 닫힘은 내 닫힘이 아니다 — 나선의 새 전선.
    assert node.state == OPEN
    assert node.is_open_leaf is True
    assert node.close_no is None
    # 이행돼 온 자식은 실제로 닫혀 있다(그 닫힘이 후계로 번지지 않았을 뿐).
    assert _state(stage, concept, child) == RESOLVED


def test_a_withdrawn_child_leaves_the_effective_branches_and_carries_its_heir(
) -> None:
    # 물러남은 자기 증거 — 자식을 안 보고 판정되고, 후계 번호를 동반한다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    knot = stage.knot_under(design)

    successor = stage.plant("후계 설계", STRUCTURE, concept)
    stage.supersede(design, successor, knot)

    survey = stage.ctx.projection().tree_survey(concept)
    withdrawn = survey.of(design)
    assert withdrawn is not None
    assert withdrawn.state == SUPERSEDED
    assert withdrawn.successor_no == successor
    assert withdrawn.is_open_leaf is False
    # 조상은 물러난 가지가 아니라 살아 있는 형제로 판정된다.
    root_state = survey.of(concept)
    assert root_state is not None
    assert root_state.state == OPEN


def test_the_withdrawn_branch_neither_opens_nor_closes_its_ancestor() -> None:
    # ★변별 시험: 물러난 자식이 유효가지에 남아 있으면 조상이 열린 채로 굳는다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    knot = stage.knot_under(design)
    successor = stage.plant("후계 설계", STRUCTURE, concept)
    stage.supersede(design, successor, knot)
    stage.knot_under(successor, prefix="후계")

    survey = stage.ctx.projection().tree_survey(concept)
    assert _state(stage, concept, design) == SUPERSEDED
    assert _state(stage, concept, successor) == RESOLVED
    top = survey.of(concept)
    assert top is not None
    # 유효가지 = {후계}뿐이라 닫힌다 — 물러난 가지가 남아 있었다면 열렸을 것이다.
    assert top.state == RESOLVED


def test_a_record_does_not_close_and_stands_as_an_open_leaf() -> None:
    # 기록(반성 계열·처분 없음)은 닫지 않는다 — 매듭만 닫는다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    rungs = stage.ladder(concept)
    record = stage.plant("시험 기록", REFLECTION, rungs[-1])

    survey = stage.ctx.projection().tree_survey(concept)
    node = survey.of(record)
    assert node is not None
    assert node.state == OPEN
    assert node.is_open_leaf is True
    # 기록을 단 부모도, 그 위 조상도 열린 채다.
    assert _state(stage, concept, rungs[-1]) == OPEN
    assert _state(stage, concept, concept) == OPEN


def test_two_knots_under_one_parent_are_counted_as_review_material() -> None:
    # «자식 매듭 2 이상인 부모»는 계층구조 계산의 부산물로 조회된다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    rungs = stage.ladder(concept)
    stage.plant("결론 하나", REFLECTION, rungs[-1], disposition="done")
    stage.plant("결론 둘", REFLECTION, rungs[-1], disposition="changed")

    node = stage.ctx.projection().tree_survey(concept).of(rungs[-1])
    assert node is not None
    assert node.child_knot_count == 2
    assert node.state == RESOLVED  # 매듭이 둘이어도 닫힘은 한 번 닫힌다.


def test_an_open_sibling_beats_truncation_but_all_closed_plus_a_cut_is_unknown(
) -> None:
    # 잘림 규칙 셋 — 열림은 잘림에 지지 않고, 닫힘만 오염된다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    closed = stage.plant("닫힌 가지", STRUCTURE, concept)
    open_leaf = stage.plant("열린 가지", STRUCTURE, concept)
    stage.knot_under(closed)

    shallow = stage.ctx.projection().tree_survey(concept, max_depth=1)
    cut = shallow.of(closed)
    assert cut is not None
    assert cut.state == UNKNOWN               # 3) 잘림 경계 노드 자신 = 미상.
    assert cut.truncated_by == TRUNCATED_BY_DEPTH
    assert cut.dropped_children > 0
    leaf = shallow.of(open_leaf)
    assert leaf is not None
    assert leaf.state == OPEN                 # 자식이 없으면 잘림이 아니다.
    assert leaf.was_truncated() is False
    top = shallow.of(concept)
    assert top is not None
    assert top.state == OPEN                  # 1) 열림은 잘림에 지지 않는다.


def test_all_closed_with_a_cut_branch_is_unknown_not_optimistically_closed(
) -> None:
    # 2) 전부 닫힘 + 잘린 가지 = 미상(낙관 닫힘도 임의 열림도 금지).
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    only = stage.plant("하나뿐인 가지", STRUCTURE, concept)
    stage.knot_under(only)

    assert _state(stage, concept, concept) == RESOLVED  # 전수로는 닫힘이다.

    shallow = stage.ctx.projection().tree_survey(concept, max_depth=1)
    top = shallow.of(concept)
    assert top is not None
    assert top.state == UNKNOWN
    assert top.close_no is None


def test_a_node_budget_cuts_loudly_and_says_where_and_how_many() -> None:
    # 예산 잘림도 같은 규칙을 따르고 «어디서·얼마나»를 남긴다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    for index in range(4):
        stage.plant(f"가지 {index}", STRUCTURE, concept)

    survey = stage.ctx.projection().tree_survey(concept, node_budget=3)
    assert survey.count() == 3
    top = survey.of(concept)
    assert top is not None
    assert top.truncated_by == TRUNCATED_BY_BUDGET
    assert top.dropped_children == 2
    assert top.state == OPEN  # 보이는 가지에 열린 것이 있다 — 잘림에 안 진다.


def test_the_survey_refuses_an_absent_or_deleted_origin_loudly() -> None:
    # 조용한 빈 트리 금지 — 표면이 사유를 구별해 말할 수 있게 여기서 터진다.
    stage = WriteStage()
    with pytest.raises(ValueError, match="no revision series"):
        stage.ctx.projection().tree_survey(999)


def test_a_new_derivation_under_a_withdrawn_node_is_marked_loudly() -> None:
    # — 이행이 자식 전부를 옮기므로, 남아 있는 현재-자식은 이행 «후»의 것이다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    knot = stage.knot_under(design)
    successor = stage.plant("후계 설계", STRUCTURE, concept)
    stage.supersede(design, successor, knot)
    late = stage.plant("뒤늦은 파생", BEHAVIOUR, design)

    survey = stage.ctx.projection().tree_survey(concept)
    node = survey.of(design)
    assert node is not None
    assert node.state == SUPERSEDED
    assert ANOMALY_NEW_DERIVATION_UNDER_SUPERSEDED in node.anomalies
    assert (design, ANOMALY_NEW_DERIVATION_UNDER_SUPERSEDED) in survey.anomalies()
    assert survey.of(late) is not None  # 표시는 하되 훑기는 한다.
