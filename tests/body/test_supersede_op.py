"""SupersedeWithExistingOp 공개 계약 — **유일한 대체 문**.

과녁 여덟:

- **판은 0이고 바뀌는 것은 관계다**(두 글 다 안 바뀐다).
- **대상이 검색 표면에서 철거된다**(같은 트랜잭션 — 둘이 함께 검색되는 창을 안
  만든다).
- **대상의 자식이 후계 아래로 이행한다**(이 문이 그 일을 진다 · 계수가 응답에
  실린다). 자식이 0이면 이행 사건을 지어내지 않는다.
- **CAS가 두 번**(양 끝이 다 이미 선 글이다).
- **형제 조건이 없다** — 다른 부모·다른 층의 항목도 후계가 된다(대체가 자리를
  바꾸는 일이므로 «지금 어디 서 있나»가 조건일 수 없다).
- **후계에 자식이 있으면 거절**(두 해석의 자식이 한 부모 아래 섞인다).
- **후계 번호 > 대상 번호**(번호의 대소가 시간을 대신한다).
- **근거는 처분 층(reflection)의 현행 node이고 후계보다 앞선다**(verdict는 읽지 않는다).
- **문 자신의 조건이 깨진 거절은 ``explanation_text`` 를 싣는다**.

그 위에 하나 더: **다대일이 정상**(한 후계가 잎 여럿을 차례로 물린다 — 막는 것은
그 반대인 «후계 둘»뿐).
"""

from __future__ import annotations

import pytest
from write_stage import (
    BEHAVIOUR,
    CONCEPT,
    IMPLEMENTATION,
    REFLECTION,
    STRUCTURE,
    WriteStage,
)

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
    IMPLEMENTATION_ID,
    INTEGRATION_ID,
)
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.supersede_op import SupersedeWithExistingOp
from lncontext.body.supersede_outcome import SupersedeOutcome
from lncontext.body.refusal import Refusal
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import (
    NODE_STATE_ABSENT,
    NODE_STATE_SUPERSEDED,
    REFUSAL_COMMIT_FIRST,
    REFUSAL_FIX_ARGUMENT,
    VERDICT_CHANGED,
    VERDICT_DONE,
)


def _cas(rejection: WriteRejection) -> Refusal:
    """본문 인자를 가리키는 거절 하나 — CAS는 인자 이름으로 갈린다."""
    return next(
        one
        for one in rejection.refusals()
        if one.values.get("argument_name", "").endswith("_body_text")
    )


def _withdrawn(rejection: WriteRejection, argument: str) -> Refusal:
    """이미 물러난 끝점의 거절 — 어느 인자인가로 두 끝을 가른다."""
    return next(
        one
        for one in rejection.refusals()
        if one.values.get("argument_name") == argument
        and one.values.get("node_state") == NODE_STATE_SUPERSEDED
    )


def _supersede(
    stage: WriteStage,
    target_no: int,
    successor_no: int,
    target_body: str,
    successor_body: str,
    knot_no: int | None,
) -> SupersedeOutcome:
    return SupersedeWithExistingOp(
        target_no=target_no,
        successor_no=successor_no,
        target_current_body=target_body,
        successor_current_body=successor_body,
        knot_no=knot_no,
        corpus=stage.corpus,
        now=stage.tick(),
        actor="시험",
    ).apply(stage.ctx)


def _knot(
    stage: WriteStage,
    prefix: str = "근거길",
    disposition: str | None = VERDICT_DONE,
) -> int:
    """근거가 될 매듭 하나 — 대상·후계와 **다른 가지**에 세운다.

    이 문은 덮음을 요구하지 않으므로(수정과 같다) 근거는 어디에 서 있어도 된다.
    다른 가지에 세우는 것은 대상의 자식 수를 시험이 뜻하지 않게 늘리지 않기
    위해서다 — 대상 아래에 사다리를 놓으면 그 사다리가 이행 대상이 된다.
    """
    elsewhere = stage.plant(f"{prefix} 컨셉", CONCEPT)
    if disposition is None:
        # verdict 없는 reflection — 시험 기록도 근거가 된다.
        rungs = stage.ladder(elsewhere, prefix=prefix)
        return stage.plant(f"{prefix} 기록", REFLECTION, rungs[-1])
    return stage.knot_under(
        elsewhere, disposition=disposition, prefix=prefix
    )


def _explanation(refusal: Refusal) -> str:
    """문 자신의 조건 거절이 싣는 설명 — 비지 않은 문장이어야 한다."""
    explanation = refusal.values.get("explanation_text")
    assert isinstance(explanation, str) and explanation.strip(), refusal
    return explanation


def _assert_table_equals_survey(stage: WriteStage) -> None:
    """파생 상태 표 전량 = 루트 후위 훑기 — 이행 뒤에도 같은 오라클로 잰다."""
    survey = stage.ctx.projection().tree_survey(ROOT_ITEM_NO)
    assert {
        state.item_no: (state.state, state.close_no, state.is_open_leaf)
        for state in survey.each()
    } == {
        row.item_no: (row.state, row.close_no, row.is_open_leaf)
        for row in stage.ctx.tree_state().each()
    }


def _body_of(stage: WriteStage, item_no: int) -> str:
    current = stage.ctx.projection().current_of(item_no)
    assert current is not None
    return current.body


# ------------------------------------------------------------ 착지


def test_an_existing_leaf_takes_the_place_and_the_target_withdraws() -> None:
    stage = WriteStage()
    knot = _knot(stage)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    successor = stage.plant("설계 A′", STRUCTURE, concept, body="A′의 본문")
    calls_before = len(stage.corpus.calls)

    outcome = _supersede(
        stage, target, successor, "A의 본문", "A′의 본문", knot
    )

    assert outcome == SupersedeOutcome(
        target_no=target, successor_no=successor, ground_knot_no=knot
    )
    projection = stage.ctx.projection()
    assert projection.is_withdrawn(target) is True
    assert projection.successor_of(target) == successor
    assert projection.is_withdrawn(successor) is False
    edge = stage.ctx.edges().superseded_by(target)
    assert edge is not None
    assert (edge.from_no, edge.attr, edge.ground_knot) == (
        successor,
        "supersedes",
        knot,
    )
    # 검색 표면의 자리만 사라진다 — 몸체는 현행에 공존한다.
    assert stage.corpus.calls[calls_before:] == [("retract", target)]
    assert projection.current_of(target) is not None


def test_neither_body_changes_and_no_revision_is_laid() -> None:
    """★바뀌는 것은 **관계**다 — 판을 세우면 판 열이 내용 변경을 지어낸다."""
    stage = WriteStage()
    knot = _knot(stage)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    successor = stage.plant("설계 A′", STRUCTURE, concept, body="A′의 본문")

    _supersede(stage, target, successor, "A의 본문", "A′의 본문", knot)

    items = stage.ctx.items()
    assert len(items.versions(target)) == 1
    assert len(items.versions(successor)) == 1
    assert _body_of(stage, target) == "A의 본문"
    assert _body_of(stage, successor) == "A′의 본문"


def test_no_child_migrates_because_a_leaf_has_none() -> None:
    # 대상이 잎이면 옮길 자식이 없다 — 응답의 계수는 0이지만 **사건은 안 선다**.
    # 안 한 일과 0건 한 일은 다른 사실이라 이력에 빈 줄을 지어내지 않는다.
    stage = WriteStage()
    knot = _knot(stage)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    successor = stage.plant("설계 A′", STRUCTURE, concept, body="A′의 본문")

    outcome = _supersede(
        stage, target, successor, "A의 본문", "A′의 본문", knot
    )

    edges = stage.ctx.edges()
    assert edges.migrations_of(target) == ()
    assert edges.migrations_of(successor) == ()
    assert edges.migration_total() == 0
    # 0은 빈칸이 아니라 «옮길 자식이 없었다»는 계수다 — 그 계수 하나가 이 사실의
    # 유일한 자리이고, 같은 말을 한 번 더 하는 문장 칸은 없다.
    assert outcome.migrated_children == 0
    assert not hasattr(outcome, "statement")
    assert not hasattr(outcome, "migration_notice")


# ------------------------------------------------------- 자식 이행


def test_the_targets_children_move_under_the_successor() -> None:
    """★이 문이 자식을 데려간다 — 계수가 응답에 실린다."""
    stage = WriteStage()
    knot = _knot(stage)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    first = stage.plant("동작 하나", BEHAVIOUR, target)
    second = stage.plant("동작 둘", BEHAVIOUR, target)
    successor = stage.plant("설계 A′", STRUCTURE, concept, body="A′의 본문")

    outcome = _supersede(
        stage, target, successor, "A의 본문", "A′의 본문", knot
    )

    assert outcome.migrated_children == 2
    edges = stage.ctx.edges()
    assert edges.children_current(target) == ()
    assert edges.children_current(successor) == tuple(
        sorted((first, second))
    )
    for child in (first, second):
        pair = edges.derivation_of(child)
        assert pair is not None
        # 태어난 부모는 불변이다 — 옮긴 것은 현재 부모뿐이다.
        assert (pair.born_parent, pair.current_parent) == (
            target,
            successor,
        )
        assert edges.migrations_of(child)[-1].cause == "supersession"
        # 대체이행에는 재배치 사유 칸이 없다.
        assert edges.migrations_of(child)[-1].reason is None
    _assert_table_equals_survey(stage)


def test_a_successor_that_already_has_children_is_refused() -> None:
    """★두 해석의 자식이 한 부모 아래 섞이는 것을 막는 조건."""
    stage = WriteStage()
    knot = _knot(stage)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    successor = stage.plant("설계 A′", STRUCTURE, concept, body="A′의 본문")
    heir_child = stage.plant("후계의 동작", BEHAVIOUR, successor)

    with pytest.raises(WriteRejection) as caught:
        _supersede(stage, target, successor, "A의 본문", "A′의 본문", knot)

    refusal = next(
        one
        for one in caught.value.refusals()
        if one.code == REFUSAL_COMMIT_FIRST
    )
    assert refusal.values["argument_name"] == "leaf_no"
    assert heir_child in refusal.values["child_nos"]
    assert refusal.values["requirements"]["stage_name"] == STRUCTURE
    explanation = _explanation(refusal)
    assert f"leaf_no {successor}" in explanation
    assert str(heir_child) in explanation
    assert f"node_no {target}" in explanation
    assert stage.ctx.edges().superseded_by(target) is None
    assert ("retract", target) not in stage.corpus.calls


# --------------------------------------------------------- 시간의 조건


def test_a_successor_older_than_the_target_is_refused() -> None:
    """★번호의 대소가 시간을 대신한다 — 앞선 것은 못 물린다."""
    stage = WriteStage()
    knot = _knot(stage)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    older = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    newer = stage.plant("설계 A′", STRUCTURE, concept, body="A′의 본문")

    with pytest.raises(WriteRejection) as caught:
        # 뒤에 온 것을 앞선 것으로 물리려 한다 — 거꾸로 부른 자리다.
        _supersede(stage, newer, older, "A′의 본문", "A의 본문", knot)

    refusal = next(
        one
        for one in caught.value.refusals()
        if one.values.get("argument_name") == "leaf_no"
        and "expected" in one.values
    )
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert refusal.values["expected"] == {"min": newer + 1}
    assert refusal.values["actual"] == older
    explanation = _explanation(refusal)
    assert f"leaf_no {older}" in explanation
    assert f"node_no {newer}" in explanation
    assert stage.ctx.edges().superseded_by(newer) is None


# ------------------------------------------------------------ CAS


def test_both_ends_must_be_read_and_the_refusal_says_which_one() -> None:
    """★CAS가 두 번이라 거절이 **인자 이름**을 실어야 어느 본문을 다시 읽을지 안다."""
    stage = WriteStage()
    knot = _knot(stage)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    successor = stage.plant("설계 A′", STRUCTURE, concept, body="A′의 본문")

    with pytest.raises(WriteRejection) as caught:
        _supersede(stage, target, successor, "지어낸 것", "A′의 본문", knot)
    refusal = _cas(caught.value)
    assert refusal.values["argument_name"] == "target_expected_body_text"
    assert refusal.values["expected"] == "A의 본문"
    assert refusal.values["matched_revision_ordinal"] is None

    with pytest.raises(WriteRejection) as caught:
        _supersede(stage, target, successor, "A의 본문", "지어낸 것", knot)
    refusal = _cas(caught.value)
    assert refusal.values["argument_name"] == "successor_expected_body_text"
    assert refusal.values["expected"] == "A′의 본문"


# ------------------------------------------------------- 두 끝의 적격


def test_naming_yourself_as_your_own_successor_is_refused() -> None:
    stage = WriteStage()
    knot = _knot(stage)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")

    with pytest.raises(WriteRejection) as caught:
        _supersede(stage, target, target, "A의 본문", "A의 본문", knot)

    # 자기가 자기 후계인 자리는 «후계가 대상보다 나중»에 든다.
    refusal = caught.value.refusals()[0]
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert refusal.values["argument_name"] == "leaf_no"
    assert refusal.values["expected"] == {"min": target + 1}


def test_an_absent_successor_is_refused_toward_the_two_step_door() -> None:
    stage = WriteStage()
    knot = _knot(stage)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")

    with pytest.raises(WriteRejection) as caught:
        _supersede(stage, target, 9_999, "A의 본문", "없는 본문", knot)

    refusal = caught.value.refusals()[0]
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert refusal.values["argument_name"] == "leaf_no"
    assert refusal.values["node_state"] == NODE_STATE_ABSENT


def test_an_absent_target_is_refused() -> None:
    stage = WriteStage()
    knot = _knot(stage)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    successor = stage.plant("설계 A′", STRUCTURE, concept, body="A′의 본문")

    with pytest.raises(WriteRejection) as caught:
        _supersede(stage, 9_999, successor, "없는 본문", "A′의 본문", knot)

    refusal = caught.value.refusals()[0]
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert refusal.values["argument_name"] == "node_no"
    assert refusal.values["node_state"] == NODE_STATE_ABSENT


def test_a_successor_under_another_parent_is_accepted() -> None:
    """★형제 조건은 대체에 걸지 않는다.

    대체가 하는 일이 «자리를 바꾸는 것»이라, 후계가 지금 어디에 서 있는가는
    조건이 될 수 없다 — 걸어 두면 다른 가지에서 자란 정본이 물리기 전에 먼저
    대상 옆으로 이사해야 한다.
    """
    stage = WriteStage()
    knot = _knot(stage)
    here = stage.plant("컨셉 가", CONCEPT)
    there = stage.plant("컨셉 나", CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, here, body="A의 본문")
    elsewhere = stage.plant("설계 B", STRUCTURE, there, body="B의 본문")

    outcome = _supersede(
        stage, target, elsewhere, "A의 본문", "B의 본문", knot
    )

    assert outcome.successor_no == elsewhere
    projection = stage.ctx.projection()
    assert projection.successor_of(target) == elsewhere
    # 후계는 제자리에 그대로 있다 — 옮겨 간 것은 대상의 자식뿐이다.
    assert projection.current_parent_of(elsewhere) == there
    _assert_table_equals_survey(stage)


def test_a_successor_in_another_layer_is_accepted_too() -> None:
    """다른 층의 항목도 후계가 된다 — 자식이 없고 나중이고 대상 subtree 밖이면 된다."""
    stage = WriteStage()
    knot = _knot(stage)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    behaviour = stage.plant("동작", BEHAVIOUR, target, body="동작의 본문")
    under_behaviour = stage.plant("동작의 구현", IMPLEMENTATION, behaviour)
    elsewhere = stage.plant("설계 B", STRUCTURE, concept)
    other_behaviour = stage.plant("B의 동작", BEHAVIOUR, elsewhere)
    deeper = stage.plant(
        IMPLEMENTATION_ID, IMPLEMENTATION, other_behaviour, body="구현의 본문"
    )

    outcome = _supersede(
        stage, behaviour, deeper, "동작의 본문", "구현의 본문", knot
    )

    assert outcome.successor_no == deeper
    assert outcome.migrated_children == 1
    projection = stage.ctx.projection()
    assert projection.successor_of(behaviour) == deeper
    assert projection.current_parent_of(deeper) == other_behaviour
    assert projection.current_parent_of(under_behaviour) == deeper
    _assert_table_equals_survey(stage)


def test_a_successor_inside_the_targets_subtree_is_refused() -> None:
    """★후계가 대상의 자손이면 이행이 순환을 세운다 — 아무것도 쓰지 않고 거절."""
    stage = WriteStage()
    knot = _knot(stage)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    behaviour = stage.plant("동작", BEHAVIOUR, target, body="동작의 본문")
    deeper = stage.plant(
        IMPLEMENTATION_ID, IMPLEMENTATION, behaviour, body="구현의 본문"
    )
    calls_before = tuple(stage.corpus.calls)

    with pytest.raises(WriteRejection) as caught:
        _supersede(
            stage, behaviour, deeper, "동작의 본문", "구현의 본문", knot
        )

    refusals = caught.value.refusals()
    assert [one.code for one in refusals] == [REFUSAL_COMMIT_FIRST]
    explanation = _explanation(refusals[0])
    assert f"leaf_no {deeper}" in explanation
    assert f"node_no {behaviour}" in explanation
    assert refusals[0].values == {
        "argument_name": "leaf_no",
        "node_no": deeper,
        "requirements": {"stage_name": BEHAVIOUR, "parent_no": target},
        "explanation_text": explanation,
    }
    projection = stage.ctx.projection()
    assert stage.ctx.edges().superseded_by(behaviour) is None
    assert projection.current_parent_of(deeper) == behaviour
    assert projection.current_parent_of(behaviour) == target
    assert tuple(stage.corpus.calls) == calls_before
    _assert_table_equals_survey(stage)


# ------------------------------------------------------- 이미 물러남


def test_a_target_that_already_withdrew_cannot_take_a_second_successor(
) -> None:
    """★후계 둘은 저장이 «어느 것이 그 자리인가»를 못 답하게 만든다."""
    stage = WriteStage()
    knot = _knot(stage)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    first = stage.plant("설계 A′", STRUCTURE, concept, body="A′의 본문")
    second = stage.plant("설계 A″", STRUCTURE, concept, body="A″의 본문")
    _supersede(stage, target, first, "A의 본문", "A′의 본문", knot)

    with pytest.raises(WriteRejection) as caught:
        _supersede(stage, target, second, "A의 본문", "A″의 본문", knot)

    refusal = _withdrawn(caught.value, "node_no")
    assert refusal.values["expected"] == first
    assert stage.ctx.edges().superseded_by(target) is not None
    assert stage.ctx.edges().superseded_by(target).from_no == first


def test_a_withdrawn_item_cannot_be_put_in_the_canonical_seat() -> None:
    stage = WriteStage()
    knot = _knot(stage)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    retired = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    standing = stage.plant("설계 A′", STRUCTURE, concept, body="A′의 본문")
    other = stage.plant("설계 B", STRUCTURE, concept, body="B의 본문")
    _supersede(stage, retired, standing, "A의 본문", "A′의 본문", knot)

    with pytest.raises(WriteRejection) as caught:
        _supersede(stage, other, retired, "B의 본문", "A의 본문", knot)

    refusal = _withdrawn(caught.value, "leaf_no")
    assert refusal.values["expected"] == standing


# ------------------------------------------------------------ 다대일


def test_one_successor_and_one_knot_may_retire_several_leaves_in_turn(
) -> None:
    """★다대일은 정상 사용이다 — «흩어진 자리들을 한 정본이 대신한다»의 실물.

    후계 재사용을 막는 조항을 두면 그 사실을 표현할 길이 없어져, 부르는 쪽이
    같은 글을 잎마다 한 번씩 새로 쓰게 된다(코퍼스가 자기 자신과 중복된다).
    """
    stage = WriteStage()
    knot = _knot(stage)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    first = stage.plant("흩어진 가", STRUCTURE, concept, body="가의 본문")
    second = stage.plant("흩어진 나", STRUCTURE, concept, body="나의 본문")
    third = stage.plant("흩어진 다", STRUCTURE, concept, body="다의 본문")
    successor = stage.plant("한 정본", STRUCTURE, concept, body="정본의 본문")

    for target, body in (
        (first, "가의 본문"),
        (second, "나의 본문"),
        (third, "다의 본문"),
    ):
        outcome = _supersede(
            stage, target, successor, body, "정본의 본문", knot
        )
        assert outcome.successor_no == successor

    projection = stage.ctx.projection()
    for target in (first, second, third):
        assert projection.successor_of(target) == successor
    assert projection.is_withdrawn(successor) is False
    assert stage.corpus.calls[-3:] == [
        ("retract", first),
        ("retract", second),
        ("retract", third),
    ]


# ------------------------------------------------------------ 근거


@pytest.mark.parametrize(
    "disposition",
    [None, VERDICT_DONE, VERDICT_CHANGED],
    ids=["no_verdict", "done", "old_stored_changed"],
)
def test_any_reflection_grounds_a_work_axis_supersession(
    disposition: str | None,
) -> None:
    """★근거의 verdict는 읽지 않는다 — 없음·done·옛 changed 모두 근거다."""
    stage = WriteStage()
    reason = _knot(stage, disposition=disposition)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    successor = stage.plant("설계 A′", STRUCTURE, concept, body="A′의 본문")
    assert stage.ctx.projection().disposition_of(reason) == disposition

    outcome = _supersede(
        stage, target, successor, "A의 본문", "A′의 본문", reason
    )

    assert outcome.ground_knot_no == reason
    assert stage.ctx.projection().successor_of(target) == successor


def test_a_reason_that_is_not_a_reflection_is_refused_with_its_explanation(
) -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    successor = stage.plant("설계 A′", STRUCTURE, concept, body="A′의 본문")

    with pytest.raises(WriteRejection) as caught:
        _supersede(stage, target, successor, "A의 본문", "A′의 본문", concept)

    (refusal,) = caught.value.refusals()
    assert refusal.code == REFUSAL_COMMIT_FIRST
    assert refusal.values["argument_name"] == "reason_no"
    assert refusal.values["reason_no"] == concept
    assert refusal.values["requirements"] == {
        "stage_name": REFLECTION,
        "alternative": {"stage_name": INTEGRATION_ID, "descendant_of_no": target},
    }
    assert "actual_verdict_tag" not in refusal.values
    explanation = _explanation(refusal)
    assert f"reason_no {concept}" in explanation
    assert f"node_no {target}" in explanation
    assert "reflection" in explanation
    assert REFLECTION not in explanation  # the explanation names the stage; the value carries the id
    assert stage.ctx.edges().superseded_by(target) is None


def test_a_successor_written_before_its_reason_is_refused_with_its_explanation(
) -> None:
    """★후계는 근거 reflection이 요구한 것을 담으므로 그 뒤에 쓰인다."""
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    successor = stage.plant("설계 A′", STRUCTURE, concept, body="A′의 본문")
    reason = _knot(stage)

    with pytest.raises(WriteRejection) as caught:
        _supersede(stage, target, successor, "A의 본문", "A′의 본문", reason)

    (refusal,) = caught.value.refusals()
    assert refusal.code == REFUSAL_COMMIT_FIRST
    assert refusal.values["argument_name"] == "leaf_no"
    assert refusal.values["node_no"] == successor
    assert refusal.values["reason_no"] == reason
    assert refusal.values["requirements"] == {
        "stage_name": STRUCTURE,
        "parent_no": concept,
    }
    explanation = _explanation(refusal)
    assert f"leaf_no {successor}" in explanation
    assert f"reflection {reason}" in explanation
    assert stage.ctx.edges().superseded_by(target) is None


def test_a_withdrawn_reason_is_refused_as_superseded_without_explanation(
) -> None:
    """물러난 근거는 공용 물러남 거절 그대로다 — 지금 그 자리의 번호가 실린다."""
    stage = WriteStage()
    first_reason = _knot(stage, prefix="첫근거길")
    second_reason = _knot(stage, prefix="둘째근거길")
    integration = stage.ctx.projection().current_parent_of(first_reason)
    assert integration is not None
    heir_reason = stage.plant("고친 근거", REFLECTION, integration)
    stage.supersede(first_reason, heir_reason, second_reason)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    successor = stage.plant("설계 A′", STRUCTURE, concept, body="A′의 본문")

    with pytest.raises(WriteRejection) as caught:
        _supersede(
            stage, target, successor, "A의 본문", "A′의 본문", first_reason
        )

    (refusal,) = caught.value.refusals()
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert refusal.values["argument_name"] == "reason_no"
    assert refusal.values["node_state"] == NODE_STATE_SUPERSEDED
    assert refusal.values["expected"] == heir_reason
    assert "explanation_text" not in refusal.values


def test_shared_refusals_carry_no_explanation() -> None:
    """본문 대조·부재는 공용 거절이다 — 설명 칸은 문 자신의 조건에만 선다."""
    stage = WriteStage()
    knot = _knot(stage)
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    successor = stage.plant("설계 A′", STRUCTURE, concept, body="A′의 본문")

    with pytest.raises(WriteRejection) as caught:
        _supersede(stage, target, successor, "엉뚱", "엉뚱", knot)
    assert caught.value.refusals()
    for refusal in caught.value.refusals():
        assert "explanation_text" not in refusal.values

    with pytest.raises(WriteRejection) as caught:
        _supersede(stage, target, 9_999, "A의 본문", "없음", knot)
    (absent,) = caught.value.refusals()
    assert absent.values["node_state"] == NODE_STATE_ABSENT
    assert "explanation_text" not in absent.values

    with pytest.raises(WriteRejection) as caught:
        _supersede(stage, target, successor, "A의 본문", "A′의 본문", 9_999)
    (absent_reason,) = caught.value.refusals()
    assert absent_reason.values["argument_name"] == "reason_no"
    assert "explanation_text" not in absent_reason.values


# ------------------------------------------------------------ 원자성


def test_a_rejected_supersession_lays_absolutely_nothing() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    successor = stage.plant("설계 A′", STRUCTURE, concept, body="A′의 본문")
    calls_before = tuple(stage.corpus.calls)

    with pytest.raises(WriteRejection):
        # 위반 셋을 한 번에 — 두 CAS와 근거 자격(전수 수집).
        _supersede(stage, target, successor, "엉뚱", "엉뚱", concept)

    edges = stage.ctx.edges()
    assert edges.superseded_by(target) is None
    assert edges.complements_of(target) == ()
    assert tuple(stage.corpus.calls) == calls_before
    assert len(stage.ctx.items().versions(target)) == 1


def test_the_whole_violation_set_comes_back_at_once() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("설계 A", STRUCTURE, concept, body="A의 본문")
    successor = stage.plant("설계 A′", STRUCTURE, concept, body="A′의 본문")

    with pytest.raises(WriteRejection) as caught:
        _supersede(stage, target, successor, "엉뚱", "엉뚱", concept)

    refusals = caught.value.refusals()
    bodies = [
        one.values["argument_name"]
        for one in refusals
        if one.values.get("argument_name", "").endswith("_body_text")
    ]
    assert bodies == [
        "target_expected_body_text",
        "successor_expected_body_text",
    ], "양 끝이 각자 말한다"
    assert REFUSAL_COMMIT_FIRST in caught.value.codes()
