"""PinpointView 공개 계약 — 삼분 응답과 상태 전부.

과녁 넷:

- **삼분**(현행 ⊥ 삭제됨 ⊥ 존재하지 않음) — 사유를 뭉치지 않는다. 삭제됨에는
  내용을 싣지 않고(현행 창구가 이력 창구를 겸하지 않는다) 다음 문을 준다.
- **대체됨에 후계 필수** — 검색에서 빠진 몸체의 도달 문이라 누락 금지. 그리고
  **물러난 항목의 핀포인트는 정상 응답**이다(거절하면 도달 수단이 사라진다).
- **묶음 상한 초과는 자르지 않고 loud 거절**·중복은 접고 접은 수를 명시.
- **꼴 일치** — recall의 히트 한 벌과 핀포인트의 가벼운 꼴이 *같은
  조립기*에서 나온다. 상태는 그 위에 얹힐 뿐이다.
"""

from __future__ import annotations

from typing import Optional, Tuple

import pytest
from read_stage import ReadStage
from write_stage import CONCEPT, STRUCTURE

from lncontext.body.product_stage_ids import (
    BEHAVIOUR_ID,
)
from lncontext.body.item_companion import ItemCompanion
from lncontext.body.cancel_op import CancelOp
from lncontext.body.cancel_reason import CancelReason
from lncontext.body.expire_sweep_op import ExpireSweepOp
from lncontext.body.item_store import ItemStore
from lncontext.body.pinpoint_entry import ABSENT, DELETED, PRESENT
from lncontext.body.node_index import node_index
from lncontext.body.read_rejection import ReadRejection
from lncontextservice.surface.response_wire import companion_dict
from lncontext.interface_text import (
    ABSENCE_DRAFT_CANCELLED,
    ABSENCE_DRAFT_EXPIRED,
    ABSENCE_DRAFTED,
    ABSENCE_NEVER_ISSUED,
    REFUSAL_FIX_ARGUMENT,
    TOOL_RETRIEVE_NODES,
)


def _light_shape(companion: Optional[ItemCompanion]) -> Tuple[object, ...]:
    """가벼운 꼴의 칸 전량 — 값 객체 하나가 ``__eq__`` 를 안 가져 손으로 편다."""
    assert companion is not None
    return (
        companion.item_no,
        companion.gist,
        companion.text(),
        # 본문 운반의 사실은 인용 값객체의 칸들이 나른다.
        companion.body.state(),
        companion.body.chars_shown(),
        companion.body.chars_total(),
        companion.body.revision_ordinal(),
        companion.body.carrier_no(),
        companion.stage_tag,
        companion.current_parent,
        companion.parent_gist,
        companion.parent_state,
        tuple(
            (cite.target_no, cite.target_ordinal, cite.state, cite.text())
            for cite in companion.citations
        ),
    )


def _supersede(
    stage: ReadStage, parent: int, target: int, knot: int
) -> int:
    successor = stage.write.plant("구조 감마", STRUCTURE, parent)
    stage.write.supersede(target, successor, knot)
    return successor


def _lay_deletion(stage: ReadStage, item_no: int) -> None:
    """삭제 판을 **손으로** 눕힌다 — 쓰기 문이 잠겨 있기 때문이다(보류).

    §6의 근거 요건이 «엄격 잎»과 교집합이 공집합이라 삭제 op으로는 성공 경로를
    지날 수 없다(`test_delete_op.py` 가 그 사실을 관측으로 남겼다). 이 시험이
    보는 것은 **읽기 표면의 계약**(삭제된 번호에 무엇을 답하나)이므로, 저장
    형태가 허용하는 판을 직접 눕혀 그 상태를 만든다.
    """
    items = stage.write.ctx.items()
    head = items.head(item_no)
    assert head is not None
    items.append_revision(
        birth=stage.write.ctx.birth_issuer().issue(),
        item_no=item_no,
        verb="delete",
        gist="",
        body="",
        body_digest=head.body_digest,
        captured_at=stage.write.tick(),
        knot_ref=1,
    )
    stage.indexer.retract(item_no)
    stage.write.ctx.commit()


def test_the_present_carries_every_stored_state() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant("구조 베타", STRUCTURE, concept)

    report = stage.pinpoint.build([design], stage.budget())
    entry = report.entries[0]

    assert entry.kind == PRESENT
    assert entry.companion is not None
    state = entry.companion.state
    assert state is not None
    assert (state.born_parent, state.current_parent) == (concept, concept)
    assert state.has_migrated() is False
    assert state.was_revised() is False


def test_the_withdrawn_answers_normally_and_never_drops_its_successor(
) -> None:
    # ★§8: 대체됨은 «검색에서 빠진 몸체의 도달 문»이라 누락 금지.
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant("구조 베타", STRUCTURE, concept)
    knot = stage.knot_under(design)
    successor = _supersede(stage, concept, design, knot)

    entry = stage.pinpoint.build([design], stage.budget()).entries[0]

    assert entry.kind == PRESENT                # 거절이 아니다.
    assert entry.companion is not None
    state = entry.companion.state
    assert state is not None
    assert state.is_withdrawn() is True
    assert state.successor_no == successor
    assert state.supersession_knot == knot      # 근거 매듭도 함께.


def test_the_migrated_child_shows_the_pair_mismatch_and_its_ground() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant("구조 베타", STRUCTURE, concept)
    child = stage.plant("동작 델타", BEHAVIOUR_ID, design)
    # 근거를 품은 가지는 이행되지 않는다 — 근거는 다른 자식 아래에.
    grounded = stage.plant("동작 엡실론", BEHAVIOUR_ID, design)
    knot = stage.knot_under(grounded)
    successor = _supersede(stage, concept, design, knot)

    entry = stage.pinpoint.build([child], stage.budget()).entries[0]
    assert entry.companion is not None
    state = entry.companion.state
    assert state is not None

    assert (state.born_parent, state.current_parent) == (design, successor)
    assert state.has_migrated() is True
    assert state.migration_ground == (successor, design)


def test_the_deleted_carries_no_content_and_points_at_the_history_door(
) -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    _lay_deletion(stage, concept)

    entry = stage.pinpoint.build([concept], stage.budget()).entries[0]

    assert entry.kind == DELETED
    assert entry.companion is None              # 내용을 싣지 않는다.
    # 삭제됨은 ``kind`` 가 이미 답하므로 부재 상태 칸이 서지 않는다.
    assert entry.absence_state == ""
    assert "get_changelog_of_node" in entry.next_tool


def test_the_absent_separates_a_cancelled_hole_from_an_unissued_number(
) -> None:
    stage = ReadStage()
    reserved = stage.write.reserve("취소될 컨셉", CONCEPT)
    CancelOp(
        reservation_no=reserved.reservation_no,
        reason=CancelReason("생각이 바뀜"),
        now=stage.write.tick(),
    ).apply(stage.write.ctx)

    report = stage.pinpoint.build(
        [reserved.reservation_no, 9_999], stage.budget()
    )

    cancelled, unissued = report.entries
    assert cancelled.kind == unissued.kind == ABSENT
    assert cancelled.absence_state == ABSENCE_DRAFT_CANCELLED
    assert unissued.absence_state == ABSENCE_NEVER_ISSUED
    # 사유를 뭉치지 않는다 — 두 구멍은 서로 다른 상태 토큰으로 갈린다.
    assert cancelled.absence_state != unissued.absence_state
    assert cancelled.next_tool == unissued.next_tool == TOOL_RETRIEVE_NODES


def test_an_expired_reservation_is_a_hole_with_its_own_reason() -> None:
    stage = ReadStage()
    reserved = stage.write.reserve("만료될 컨셉", CONCEPT, window=1.0)
    ExpireSweepOp(now=stage.write.now() + 100.0).apply(stage.write.ctx)

    entry = stage.pinpoint.build(
        [reserved.reservation_no], stage.budget()
    ).entries[0]

    assert entry.kind == ABSENT
    assert entry.absence_state == ABSENCE_DRAFT_EXPIRED


def test_an_open_reservation_says_a_draft_stands_and_no_more() -> None:
    """잠정: 열린 예약은 «초안이 서 있다»까지만 말하고 내용은 안 드러낸다.

    번호는 여전히 **항목이 아니고**(``absent``) 그 자리에 실리는 것은 상태 토큰
    하나뿐이다 — 요지도 본문도 층 태그도 이 답에 없다.
    """
    stage = ReadStage()
    reserved = stage.write.reserve("열린 컨셉", CONCEPT)

    entry = stage.pinpoint.build(
        [reserved.reservation_no], stage.budget()
    ).entries[0]

    assert entry.kind == ABSENT
    assert entry.absence_state == ABSENCE_DRAFTED
    assert entry.companion is None      # 예약의 내용은 노출되지 않는다.


def test_duplicates_are_folded_and_the_fold_is_stated() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)

    report = stage.pinpoint.build(
        [concept, concept, concept], stage.budget()
    )

    assert report.numbers() == (concept,)
    assert report.asked == 3
    assert report.folded == 2
    assert report.entries[0].was_folded() is True


def test_a_bundle_over_the_cap_is_rejected_not_truncated() -> None:
    stage = ReadStage(bundle_cap=2)
    concept = stage.plant("컨셉 알파", CONCEPT)
    other = stage.plant("컨셉 오메가", CONCEPT)

    with pytest.raises(ReadRejection) as raised:
        stage.pinpoint.build([concept, other, 9_999], stage.budget())

    refusal = raised.value.refusal()
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert refusal.values["argument_name"] == "node_nos"
    assert refusal.values["expected"] == {"max_items": 2}
    assert refusal.values["actual"] == 3


def test_the_recall_hit_and_the_pinpoint_light_form_are_the_same_assembly(
) -> None:
    # ★§1·§13.2: 한 배역 두 꼴 — 상태는 가벼운 꼴 **위에** 얹힌다. 꼴이 갈리면
    #   같은 항목이 창구에 따라 다르게 보이기 시작한다.
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)

    recalled = stage.recall.build(
        "알파 본문", stage.budget(), card_total=0
    ).hits[0]
    pinned = stage.pinpoint.build([concept], stage.budget()).entries[0]
    assert pinned.companion is not None

    assert pinned.companion.state is not None   # 핀포인트만 상태를 얹는다.
    assert recalled.state is None
    assert _light_shape(recalled) == _light_shape(pinned.companion)


def test_the_pinpoint_never_touches_the_index() -> None:
    # §8: 검색 비용 0 — 색인이 비어도 강등 없이 같은 답을 준다.
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    before = stage.pinpoint.build([concept], stage.budget())
    stage.strip_index()
    stage.embedder.fails = True

    after = stage.pinpoint.build([concept], stage.budget())

    assert _light_shape(before.entries[0].companion) == _light_shape(
        after.entries[0].companion
    )
    assert after.entries[0].companion is not None
    assert after.entries[0].companion.state is not None


def test_the_body_digest_of_a_deleted_revision_is_inherited() -> None:
    # 삭제 판은 직전 현행의 digest를 승계한다 — 읽기가 그 사실에 기댄다.
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    before = stage.write.ctx.items().head(concept)
    assert before is not None
    _lay_deletion(stage, concept)

    after = stage.write.ctx.items().head(concept)
    assert after is not None
    assert after.body_digest == before.body_digest
    assert after.body_digest != ItemStore.digest_of("")


def test_a_deleted_neighbour_is_still_listed_by_number() -> None:
    """이웃 번호는 간선의 사실이라 삭제된 이웃도 번호로 남는다.

    삭제는 쓰기 문이 잠겨 있어 표면으로 못 세운다(``_lay_deletion`` 의 도크) —
    그래서 이 자리가 핀포인트 창구와 wire 렌더를 함께 본다.
    """
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant("구조 베타", STRUCTURE, concept)
    _lay_deletion(stage, design)

    report = stage.pinpoint.build([concept, design], stage.budget())
    present, deleted = report.entries
    assert deleted.kind == DELETED
    assert present.companion is not None and present.companion.state is not None
    assert present.companion.state.neighbours.child_nos == (design,)
    wire = companion_dict(present.companion)["node_state"]
    # 번호는 node index로 그려진다 — 상태 글자는 파생 상태 표가 답한 값이다.
    state = present.companion.state.neighbour_states.get(design)
    assert wire["child_nos"] == [node_index(design, state)]
