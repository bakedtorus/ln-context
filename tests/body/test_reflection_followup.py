"""반성 결론 인수의 수용 시험 — 본체 층.

사용자의 결정: verdict 없는 reflection의 결론을 후속 작업이 이어받는
연결이 서면 그 reflection은 닫히고, 열린 일은 후속에 남는다. 반성의 종결은 후속의
완료가 아니다. 이 파일이 수용 목록의 본체 쪽 과녁을 잰다:

- verdict 없는 reflection은 혼자서 open이고, 형제의 verdict만으로 닫히지 않는다.
- 일반 인용은 아무것도 안 바꾼다.
- 명시 인수 뒤 reflection은 resolved(근거 followup)이고 후속은 open이다.
- 같은 조상 아래의 후속은 그 조상을 열어 둔다 · 여러 독립 미결은 부모를 안 닫는다.
- 재호출은 멱등이고, 거절과 중단은 아무것도 안 남긴다.
- 판이 어긋나거나 후속이 대체·층 이동하면 다시 계산되고, 후계는 인수를 상속하지
  않는다.
- 재배치한 새 부모는 거짓 종결을 얻지 않는다.
- 증분(표)·전량(훑기)·쓰기 검증(재배치 거절)이 같은 술어를 쓴다.
- 재시작 뒤에도 같은 답이다.

무대는 실 sqlite·실 op이다(:mod:`write_stage`). 시험은 op과 표·Projection의 공개
문만 부른다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Optional, Tuple

import pytest
from write_stage import (
    BEHAVIOUR,
    CONCEPT,
    IMPLEMENTATION,
    INTEGRATION,
    REFLECTION,
    STOREHOUSE,
    STRUCTURE,
    WriteStage,
)

from lncontext.body.body_assembly import build_body_context
from lncontext.body.followup_mark_op import (
    FollowupMarkOutcome,
    MarkCitationAsReflectionFollowupOp,
)
from lncontext.body.register_request import RegisterRequest
from lncontext.body.relocate_op import RelocateOp
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.tree_state_gate import TreeStateGate
from lncontext.body.tree_state_table import TreeStateTable
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import (
    CLOSE_BASIS_CHILDREN,
    CLOSE_BASIS_FOLLOWUP,
    CLOSE_BASIS_VERDICT,
    REASON_CITATION_ABSENT,
    REASON_DERIVATION_CYCLE,
    REASON_FOLLOWUP_NOT_NEWER,
    REASON_FOLLOWUP_STAGE_NOT_ELIGIBLE,
    REASON_REFLECTION_NOT_CURRENT,
    REASON_SUBTREE_HAS_VERDICT,
    REASON_TARGET_ORDINAL_MISMATCH,
    REFUSAL_FIX_ARGUMENT,
    REFUSAL_NOT_RECOVERABLE,
    REFUSAL_USE_OTHER_TOOL,
    STATE_OPEN,
    STATE_RESOLVED,
    STATE_SUPERSEDED,
)

Row = Tuple[str, Optional[int], bool, Optional[str]]


# ------------------------------------------------------------------ 무대


def _ladder_to_integration(stage: WriteStage, prefix: str) -> Tuple[int, ...]:
    """컨셉 하나와 그 아래 사다리 — (컨셉, 구조, 동작, 구현, 통합)."""
    concept = stage.plant(f"{prefix} 컨셉", CONCEPT)
    rungs = stage.ladder(concept, prefix=prefix)
    assert len(rungs) == 4
    return (concept, *rungs)


def _reflection(stage: WriteStage, parent: int, gist: str = "시험 기록") -> int:
    """verdict 없는 reflection 하나 — 시험의 결론을 적은 기록."""
    return stage.plant(gist, REFLECTION, parent)


def _followup(
    stage: WriteStage,
    reflection: int,
    parent: int,
    stage_tag: str = STRUCTURE,
    take_over: bool = True,
    disposition: Optional[str] = None,
    gist: str = "후속 설계",
) -> int:
    """*reflection* 을 인용하는 후속 하나 — *take_over* 면 확정과 함께 결론을 이어받는다."""
    reserved = stage.reserve(gist, stage_tag, parent)
    return stage.register(
        RegisterRequest(
            reservation_no=reserved.reservation_no,
            derivation_ref=parent,
            gist=gist,
            body=f"{gist}의 본문",
            stage_tag=stage_tag,
            citations=(reflection,),
            followed_up_reflections=(reflection,) if take_over else (),
            disposition=disposition,
            actor="시험",
        )
    ).item_no


def _mark(
    stage: WriteStage,
    reflection: int,
    followup: int,
    reflection_body: Optional[str] = None,
) -> FollowupMarkOutcome:
    return MarkCitationAsReflectionFollowupOp(
        reflection_no=reflection,
        followup_no=followup,
        reflection_current_body=(
            stage.body_of(reflection)
            if reflection_body is None
            else reflection_body
        ),
        followup_current_body=stage.body_of(followup),
        now=stage.tick(),
        actor="시험",
    ).apply(stage.ctx)


def _row(stage: WriteStage, item_no: int) -> Row:
    row = stage.ctx.tree_state().row_of(item_no)
    assert row is not None, item_no
    return (row.state, row.close_no, row.is_open_leaf, row.close_basis)


def _table_equals_survey(stage: WriteStage) -> None:
    """증분으로 선 표 = 루트 후위 훑기(설계의 등가를 근거 칸까지)."""
    table: Dict[int, Tuple[object, ...]] = {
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
    survey = {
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
    assert table == survey
    assert stage.ctx.tree_state().is_fresh()


def _role_event_count(stage: WriteStage) -> int:
    return stage.ctx.citation_roles().latest_seq()


# ------------------------------------------------------- 혼자서는 open


def test_a_reflection_without_a_verdict_is_an_open_leaf_on_its_own() -> None:
    stage = WriteStage()
    *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)

    assert _row(stage, reflection) == (STATE_OPEN, None, True, None)
    assert stage.ctx.projection().close_basis_of(reflection) is None
    _table_equals_survey(stage)


def test_a_sibling_verdict_alone_does_not_close_it() -> None:
    """형제의 done은 그 형제의 결론이다 — 옆 reflection의 결론을 대신하지 않는다."""
    stage = WriteStage()
    concept, *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)
    verdict = stage.plant("끝", REFLECTION, integration, disposition="done")

    assert _row(stage, verdict) == (STATE_RESOLVED, verdict, False, CLOSE_BASIS_VERDICT)
    assert _row(stage, reflection) == (STATE_OPEN, None, True, None)
    assert _row(stage, integration)[0] == STATE_OPEN
    assert _row(stage, concept)[0] == STATE_OPEN
    _table_equals_survey(stage)


def test_a_plain_citation_changes_nothing() -> None:
    stage = WriteStage()
    concept, *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)

    followup = _followup(stage, reflection, concept, take_over=False)

    assert _row(stage, reflection) == (STATE_OPEN, None, True, None)
    assert stage.ctx.projection().followup_nos_of(reflection) == ()
    assert _role_event_count(stage) == 0
    assert _row(stage, followup)[0] == STATE_OPEN
    _table_equals_survey(stage)


# ------------------------------------------------------- 명시 인수

def test_an_explicit_takeover_resolves_the_reflection_and_leaves_the_followup_open() -> None:
    stage = WriteStage()
    _, structure, behaviour, implementation, integration = (
        _ladder_to_integration(stage, "가")
    )
    reflection = _reflection(stage, integration)
    elsewhere, *_ = _ladder_to_integration(stage, "나")

    followup = _followup(stage, reflection, elsewhere)

    # 반성은 닫혔고 근거는 후속 인수다 — 닫힘의 좌표는 반성 자신의 번호다.
    assert _row(stage, reflection) == (
        STATE_RESOLVED, reflection, False, CLOSE_BASIS_FOLLOWUP,
    )
    assert stage.ctx.projection().followup_nos_of(reflection) == (followup,)
    # 후속은 제 자리에서 열린 일로 남는다 — 반성의 종결은 후속의 완료가 아니다.
    assert _row(stage, followup) == (STATE_OPEN, None, True, None)
    # 반성이 유일한 가지였던 사슬은 그 증거로 닫힌다(자식 집계).
    for rung in (integration, implementation, behaviour, structure):
        assert _row(stage, rung) == (
            STATE_RESOLVED, reflection, False, CLOSE_BASIS_CHILDREN,
        )
    # 매듭이 아니다 — 자식 매듭 수에 안 든다.
    integration_row = stage.ctx.tree_state().row_of(integration)
    assert integration_row is not None and integration_row.child_knot_count == 0
    _table_equals_survey(stage)


def test_a_followup_under_the_same_ancestor_keeps_that_ancestor_open() -> None:
    stage = WriteStage()
    concept, structure, *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)

    # 후속 설계가 같은 컨셉 아래 형제 구조로 선다.
    followup = _followup(stage, reflection, concept)

    assert _row(stage, reflection)[3] == CLOSE_BASIS_FOLLOWUP
    assert _row(stage, structure)[0] == STATE_RESOLVED
    assert _row(stage, followup) == (STATE_OPEN, None, True, None)
    # 그 컨셉은 열린 후속 때문에 열려 있다.
    assert _row(stage, concept) == (STATE_OPEN, None, False, None)
    _table_equals_survey(stage)


def test_several_independent_open_items_under_one_parent_do_not_close_it() -> None:
    stage = WriteStage()
    concept, *_, integration = _ladder_to_integration(stage, "가")
    first = _reflection(stage, integration, "첫 기록")
    second = _reflection(stage, integration, "둘째 기록")
    elsewhere, *_ = _ladder_to_integration(stage, "나")

    _followup(stage, first, elsewhere)

    assert _row(stage, first)[3] == CLOSE_BASIS_FOLLOWUP
    assert _row(stage, second) == (STATE_OPEN, None, True, None)
    assert _row(stage, integration)[0] == STATE_OPEN
    _table_equals_survey(stage)


def test_a_reflection_carrying_a_verdict_can_be_a_followup_and_one_without_cannot() -> None:
    stage = WriteStage()
    *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)
    *_, other_integration = _ladder_to_integration(stage, "나")

    with pytest.raises(WriteRejection) as caught:
        _followup(stage, reflection, other_integration, stage_tag=REFLECTION)
    (fault,) = caught.value.refusals()
    assert fault.code == REFUSAL_FIX_ARGUMENT
    assert fault.values["reason_tag"] == REASON_FOLLOWUP_STAGE_NOT_ELIGIBLE
    assert fault.values["actual"] == REFLECTION

    verdict = _followup(
        stage, reflection, other_integration,
        stage_tag=REFLECTION, disposition="done",
    )

    assert stage.ctx.projection().followup_nos_of(reflection) == (verdict,)
    assert _row(stage, reflection)[3] == CLOSE_BASIS_FOLLOWUP
    _table_equals_survey(stage)


# ------------------------------------------------------- 사후 표시

def test_marking_an_existing_citation_closes_it_and_a_repeat_writes_nothing() -> None:
    stage = WriteStage()
    *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)
    elsewhere, *_ = _ladder_to_integration(stage, "나")
    followup = _followup(stage, reflection, elsewhere, take_over=False)

    first = _mark(stage, reflection, followup)

    assert first == FollowupMarkOutcome(
        reflection_no=reflection,
        followup_no=followup,
        already_marked=False,
        close_basis=CLOSE_BASIS_FOLLOWUP,
        followup_nos=(followup,),
    )
    assert _role_event_count(stage) == 1
    mark = stage.ctx.tree_state().watermark()
    assert mark is not None and mark.citation_role_seq == 1
    _table_equals_survey(stage)

    again = _mark(stage, reflection, followup)

    assert again.already_marked is True
    assert again.close_basis == CLOSE_BASIS_FOLLOWUP
    assert _role_event_count(stage) == 1
    assert stage.ctx.tree_state().watermark() == mark


def test_the_mark_does_not_change_either_body_or_any_verdict() -> None:
    stage = WriteStage()
    *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)
    elsewhere, *_ = _ladder_to_integration(stage, "나")
    followup = _followup(stage, reflection, elsewhere, take_over=False)
    before = {
        number: stage.ctx.items().versions(number)
        for number in (reflection, followup)
    }
    citations = stage.ctx.edges().citations_from(followup)

    _mark(stage, reflection, followup)

    for number, versions in before.items():
        assert stage.ctx.items().versions(number) == versions
    assert stage.ctx.edges().citations_from(followup) == citations
    assert stage.ctx.projection().disposition_of(reflection) is None


def test_a_refused_mark_leaves_the_store_unchanged() -> None:
    stage = WriteStage()
    concept, *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)
    elsewhere, *_ = _ladder_to_integration(stage, "나")
    citing = _followup(stage, reflection, elsewhere, take_over=False)
    silent = stage.plant("인용 안 한 구조", STRUCTURE, elsewhere)
    mark = stage.ctx.tree_state().watermark()

    # 읽지 않은 본문 — CAS. 닫음 node 는 본문 대신 축과 함께 읽는 문으로 보낸다.
    with pytest.raises(WriteRejection) as stale:
        _mark(stage, reflection, citing, reflection_body="지어낸 본문")
    unread = stale.value.refusals()[0]
    assert (unread.case, unread.code) == ("closing_body_unread", REFUSAL_USE_OTHER_TOOL)
    assert unread.values["tool"] == "get_nodes" and unread.values["arguments"] == {"node_nos": [reflection]}
    # 인용이 없다 — 새 후속 기록으로 이어라.
    with pytest.raises(WriteRejection) as uncited:
        _mark(stage, reflection, silent)
    (fault,) = uncited.value.refusals()
    assert fault.code == REFUSAL_USE_OTHER_TOOL
    assert fault.values["reason_tag"] == REASON_CITATION_ABSENT
    assert fault.values["tool"] == "create_draft"
    # 대상이 reflection이 아니다.
    with pytest.raises(WriteRejection) as not_reflection:
        _mark(stage, concept, citing)
    assert (
        not_reflection.value.refusals()[0].values["reason_tag"]
        == REASON_REFLECTION_NOT_CURRENT
    )

    assert _role_event_count(stage) == 0
    assert stage.ctx.tree_state().watermark() == mark
    assert _row(stage, reflection) == (STATE_OPEN, None, True, None)


def test_an_older_followup_number_is_refused() -> None:
    stage = WriteStage()
    *_, integration = _ladder_to_integration(stage, "가")
    elsewhere, *_ = _ladder_to_integration(stage, "나")
    # 초안을 먼저 연다 — 그 번호가 뒤에 선 reflection보다 작다.
    reserved = stage.reserve("먼저 연 후속", STRUCTURE, elsewhere)
    reflection = _reflection(stage, integration)

    with pytest.raises(WriteRejection) as caught:
        stage.register(
            RegisterRequest(
                reservation_no=reserved.reservation_no,
                derivation_ref=elsewhere,
                gist="먼저 연 후속",
                body="먼저 연 후속의 본문",
                stage_tag=STRUCTURE,
                citations=(reflection,),
                followed_up_reflections=(reflection,),
            )
        )

    (fault,) = caught.value.refusals()
    assert fault.values["reason_tag"] == REASON_FOLLOWUP_NOT_NEWER
    assert fault.values["expected"] == {"min": reflection + 1}
    assert _role_event_count(stage) == 0
    assert stage.ctx.projection().current_of(reserved.reservation_no) is None


def test_a_takeover_without_the_citation_is_refused_on_commit() -> None:
    stage = WriteStage()
    *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)
    elsewhere, *_ = _ladder_to_integration(stage, "나")
    reserved = stage.reserve("후속", STRUCTURE, elsewhere)

    with pytest.raises(WriteRejection) as caught:
        stage.register(
            RegisterRequest(
                reservation_no=reserved.reservation_no,
                derivation_ref=elsewhere,
                gist="후속",
                body="후속의 본문",
                stage_tag=STRUCTURE,
                followed_up_reflections=(reflection,),
            )
        )

    (fault,) = caught.value.refusals()
    assert fault.code == REFUSAL_FIX_ARGUMENT
    assert fault.values["argument_name"] == "followed_up_reflection_nos"
    assert fault.values["reason_tag"] == REASON_CITATION_ABSENT
    assert stage.ctx.projection().current_of(reserved.reservation_no) is None


def test_a_storehouse_node_cannot_take_over_a_conclusion() -> None:
    stage = WriteStage()
    *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)
    shelf = stage.plant("자료 선반", STOREHOUSE)
    note = _followup(
        stage, reflection, shelf, stage_tag=STOREHOUSE, take_over=False
    )

    with pytest.raises(WriteRejection) as caught:
        _mark(stage, reflection, note)

    reasons = {one.values.get("reason_tag") for one in caught.value.refusals()}
    assert reasons == {REASON_FOLLOWUP_STAGE_NOT_ELIGIBLE}


def test_an_interrupted_mark_leaves_nothing_behind(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """역할 사건을 눕힌 뒤 표 갱신에서 멎으면 사건까지 되돌아간다(중단 원자성)."""
    stage = WriteStage()
    *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)
    elsewhere, *_ = _ladder_to_integration(stage, "나")
    followup = _followup(stage, reflection, elsewhere, take_over=False)
    mark = stage.ctx.tree_state().watermark()

    def broken(self: TreeStateTable, affected: object) -> None:
        raise RuntimeError("표 갱신 도중에 멎었다")

    monkeypatch.setattr(TreeStateTable, "refresh_chains", broken)
    with pytest.raises(RuntimeError):
        _mark(stage, reflection, followup)
    monkeypatch.undo()

    assert _role_event_count(stage) == 0
    assert stage.ctx.tree_state().watermark() == mark
    assert _row(stage, reflection) == (STATE_OPEN, None, True, None)
    # 다시 부르면 그대로 선다.
    assert _mark(stage, reflection, followup).already_marked is False


def test_a_followup_that_is_an_ancestor_of_the_reflection_is_a_cycle() -> None:
    stage = WriteStage()
    *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)
    _, _, _, implementation, _ = _ladder_to_integration(stage, "나")
    # 더 새 번호의 통합이 반성을 인용하고, 반성이 그 아래로 옮겨진다.
    later = _followup(
        stage, reflection, implementation, stage_tag=INTEGRATION, take_over=False
    )
    RelocateOp(
        item_no=reflection,
        current_body=stage.body_of(reflection),
        new_parent_ref=later,
        now=stage.tick(),
        reason="그 통합의 결과였다",
    ).apply(stage.ctx)

    with pytest.raises(WriteRejection) as caught:
        _mark(stage, reflection, later)

    reasons = {one.values.get("reason_tag") for one in caught.value.refusals()}
    assert reasons == {REASON_DERIVATION_CYCLE, REASON_FOLLOWUP_STAGE_NOT_ELIGIBLE}


# ------------------------------------------------------- 다시 계산

def test_superseding_the_followup_reopens_the_reflection_and_the_successor_inherits_nothing() -> None:
    stage = WriteStage()
    *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)
    elsewhere, *_ = _ladder_to_integration(stage, "나")
    followup = _followup(stage, reflection, elsewhere)
    ground_concept, *_ = _ladder_to_integration(stage, "다")
    ground = stage.knot_under(ground_concept)
    # 후계는 근거 reflection 뒤에 쓰인다.
    successor = stage.plant("고친 후속", STRUCTURE, elsewhere)

    stage.supersede(followup, successor, ground)

    assert _row(stage, followup)[0] == STATE_SUPERSEDED
    assert _row(stage, reflection) == (STATE_OPEN, None, True, None)
    assert stage.ctx.projection().followup_nos_of(reflection) == ()
    # 사건은 지워지지 않는다 — 한때의 인수는 이력에 남는다.
    assert stage.ctx.projection().reflections_followed_up_by(followup) == (
        reflection,
    )
    _table_equals_survey(stage)


def test_another_current_takeover_keeps_it_closed_when_one_is_superseded() -> None:
    stage = WriteStage()
    *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)
    elsewhere, *_ = _ladder_to_integration(stage, "나")
    first = _followup(stage, reflection, elsewhere, gist="첫 후속")
    second = _followup(stage, reflection, elsewhere, gist="둘째 후속")
    ground_concept, *_ = _ladder_to_integration(stage, "다")
    ground = stage.knot_under(ground_concept)
    successor = stage.plant("고친 첫 후속", STRUCTURE, elsewhere)

    stage.supersede(first, successor, ground)

    assert _row(stage, reflection)[3] == CLOSE_BASIS_FOLLOWUP
    assert stage.ctx.projection().followup_nos_of(reflection) == (second,)
    _table_equals_survey(stage)


def test_moving_the_followup_off_the_work_axis_reopens_the_reflection() -> None:
    stage = WriteStage()
    *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)
    elsewhere, *_ = _ladder_to_integration(stage, "나")
    followup = _followup(stage, reflection, elsewhere)
    shelf = stage.plant("자료 선반", STOREHOUSE)

    RelocateOp(
        item_no=followup,
        current_body=stage.body_of(followup),
        new_parent_ref=shelf,
        now=stage.tick(),
        reason="설계가 아니라 자료였다",
        new_stage_tag=STOREHOUSE,
    ).apply(stage.ctx)

    assert _row(stage, reflection) == (STATE_OPEN, None, True, None)
    _table_equals_survey(stage)


def test_a_revision_move_on_the_reflection_reopens_it_and_refuses_a_new_mark() -> None:
    """인용이 새긴 판이 지금 판이 아니면 결론 인수가 아니다.

    0.3 표면에 내용 개정 문은 없지만 판 열은 판을 더 받을 수 있다(복구 병합이
    옮겨 온 이력 등). 그 자리를 판 열의 공개 문으로 세우고, 표를 읽는 게이트가
    사건 끝을 보고 다시 세운 답을 잰다.
    """
    stage = WriteStage()
    *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)
    elsewhere, *_ = _ladder_to_integration(stage, "나")
    taken = _followup(stage, reflection, elsewhere, gist="이어받은 후속")
    citing = _followup(
        stage, reflection, elsewhere, take_over=False, gist="인용만 한 후속"
    )
    head = stage.ctx.items().head(reflection)
    assert head is not None
    stage.ctx.items().append_revision(
        birth=stage.ctx.birth_issuer().issue(),
        item_no=reflection,
        verb="modify",
        gist=head.gist,
        body="고쳐 쓴 결론",
        body_digest=stage.ctx.items().digest_of("고쳐 쓴 결론"),
        captured_at=stage.tick(),
        actor="시험",
    )
    stage.ctx.commit()

    reading = TreeStateGate(stage.ctx).reading("시험")
    row = reading.row_of(reflection)
    assert row is not None
    assert (row.state, row.close_basis) == (STATE_OPEN, None)
    assert stage.ctx.projection().followup_nos_of(reflection) == ()
    assert stage.ctx.projection().reflections_followed_up_by(taken) == (
        reflection,
    )
    _table_equals_survey(stage)

    with pytest.raises(WriteRejection) as caught:
        _mark(stage, reflection, citing)
    (fault,) = caught.value.refusals()
    assert fault.code == REFUSAL_USE_OTHER_TOOL
    assert fault.values["reason_tag"] == REASON_TARGET_ORDINAL_MISMATCH
    assert fault.values["expected"]["revision_ordinal"] == 2


def test_a_reflection_moved_under_a_newer_parent_does_not_close_that_parent() -> None:
    """닫힘의 좌표는 반성 자신의 번호다 — 후속의 큰 번호를 옮겨 오지 않는다."""
    stage = WriteStage()
    *_, old_integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, old_integration)
    *_, newer_integration = _ladder_to_integration(stage, "나")
    assert newer_integration > reflection
    RelocateOp(
        item_no=reflection,
        current_body=stage.body_of(reflection),
        new_parent_ref=newer_integration,
        now=stage.tick(),
        reason="그 통합의 시험이었다",
    ).apply(stage.ctx)
    elsewhere, *_ = _ladder_to_integration(stage, "다")

    followup = _followup(stage, reflection, elsewhere)

    assert followup > newer_integration
    assert _row(stage, reflection) == (
        STATE_RESOLVED, reflection, False, CLOSE_BASIS_FOLLOWUP,
    )
    # 유일한 가지가 닫혔지만 그 증거가 부모보다 옛 번호라 부모는 닫히지 않는다 —
    # 물려받은 닫힘은 내 닫힘이 아니라서 그 부모가 새 전선(열린 잎)이 된다.
    assert _row(stage, newer_integration) == (STATE_OPEN, None, True, None)
    _table_equals_survey(stage)


# ------------------------------------------------------- 쓰기 검증과 한 술어

def test_a_reflection_whose_conclusion_was_taken_over_cannot_be_moved() -> None:
    stage = WriteStage()
    concept, *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)
    elsewhere, *_, other_integration = _ladder_to_integration(stage, "나")
    _followup(stage, reflection, elsewhere)

    for node, parent in ((reflection, other_integration), (concept, ROOT_ITEM_NO)):
        with pytest.raises(WriteRejection) as caught:
            RelocateOp(
                item_no=node,
                current_body=stage.body_of(node),
                new_parent_ref=parent if parent else stage.generation(),
                now=stage.tick(),
                reason="닫힌 역사를 옮겨 본다",
            ).apply(stage.ctx)
        refusals = [
            one
            for one in caught.value.refusals()
            if one.code == REFUSAL_NOT_RECOVERABLE
        ]
        assert refusals, caught.value.refusals()
        assert refusals[0].values["reason_tag"] == REASON_SUBTREE_HAS_VERDICT
        assert refusals[0].values["followup_closed_nos"] == [reflection]
        assert "verdict_node_nos" not in refusals[0].values


def test_the_shared_predicate_answers_the_same_in_every_seat() -> None:
    """Projection·표·훑기가 같은 근거를 말한다 — verdict ⊥ followup ⊥ 없음."""
    stage = WriteStage()
    *_, integration = _ladder_to_integration(stage, "가")
    plain = _reflection(stage, integration, "그냥 기록")
    taken = _reflection(stage, integration, "이어받힌 기록")
    verdict = stage.plant("끝", REFLECTION, integration, disposition="done")
    elsewhere, *_ = _ladder_to_integration(stage, "나")
    _followup(stage, taken, elsewhere)
    projection = stage.ctx.projection()
    survey = {
        state.item_no: state
        for state in projection.tree_survey(ROOT_ITEM_NO).each()
    }

    for node, expected in (
        (plain, None),
        (taken, CLOSE_BASIS_FOLLOWUP),
        (verdict, CLOSE_BASIS_VERDICT),
    ):
        assert projection.close_basis_of(node) == expected
        assert survey[node].close_basis == expected
        assert _row(stage, node)[3] == expected
    assert projection.is_knot(taken) is False
    assert projection.is_knot(verdict) is True


# ------------------------------------------------------- 재시작

def test_a_restart_reads_the_same_closure(tmp_path: Path) -> None:
    path = str(tmp_path / "store.sqlite3")
    stage = WriteStage(path)
    *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)
    elsewhere, *_ = _ladder_to_integration(stage, "나")
    followup = _followup(stage, reflection, elsewhere)
    stage.ctx.close()

    reopened = build_body_context(path)
    try:
        reading = TreeStateGate(reopened).reading("재시작")
        assert reading.is_fallback() is False
        row = reading.row_of(reflection)
        assert row is not None
        assert (row.state, row.close_basis) == (STATE_RESOLVED, CLOSE_BASIS_FOLLOWUP)
        assert reopened.projection().followup_nos_of(reflection) == (followup,)
    finally:
        reopened.close()


@pytest.mark.parametrize("tag", [IMPLEMENTATION, INTEGRATION])
@pytest.mark.parametrize("mark", [False, True])
def test_build_and_proof_can_cite_but_never_take_over(tag: str, mark: bool) -> None:
    stage = WriteStage(database_path=":memory:")
    origin, *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)
    _, _, behaviour, implementation, _ = _ladder_to_integration(stage, "나")
    parent = behaviour if tag == IMPLEMENTATION else implementation
    citing = _followup(stage, reflection, parent, tag, take_over=False)
    before = stage.ctx.tree_state().watermark()
    with pytest.raises(WriteRejection) as rejection:
        if mark:
            _mark(stage, reflection, citing)
        else:
            _followup(stage, reflection, parent, tag)
    (fault,) = rejection.value.refusals()
    assert fault.values["reason_tag"] == REASON_FOLLOWUP_STAGE_NOT_ELIGIBLE
    assert fault.values["expected"]["stage_tags"] == [CONCEPT, STRUCTURE, BEHAVIOUR]
    assert stage.ctx.tree_state().watermark() == before
    assert _role_event_count(stage) == 0
    assert _row(stage, reflection) == (STATE_OPEN, None, True, None)
    assert _row(stage, origin)[0] == STATE_OPEN
    _table_equals_survey(stage)


@pytest.mark.parametrize("tag", [CONCEPT, STRUCTURE, BEHAVIOUR])
@pytest.mark.parametrize("mark", [False, True])
def test_design_stages_can_still_take_over(tag: str, mark: bool) -> None:
    stage = WriteStage(database_path=":memory:")
    *_, integration = _ladder_to_integration(stage, "가")
    reflection = _reflection(stage, integration)
    concept, structure, *_ = _ladder_to_integration(stage, "나")
    parent = structure if tag == BEHAVIOUR else concept
    citing = _followup(stage, reflection, parent, tag, take_over=not mark)
    if mark:
        _mark(stage, reflection, citing)
    assert stage.ctx.projection().followup_nos_of(reflection) == (citing,)
    assert _row(stage, reflection)[3] == CLOSE_BASIS_FOLLOWUP
    assert _role_event_count(stage) == 1
    _table_equals_survey(stage)
