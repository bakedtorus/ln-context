"""RegisterOp 공개 계약 — 추가 2스텝의 둘째 스텝.

과녁 다섯: **히트 응답이 그대로 간선으로 눕는다**(링크 짓는 노동이 따로 없다) ·
**이 문은 아무것도 물리지 않는다**(대체 인자가 걷혀 이행도 철거도
여기 없다) · **응답은 임의지만 본 것에만 선다**(R10) · **거절은 저장 사건을 0으로
남긴다**(R11 하나만 예외이고 그 예외의 이유도 여기서 증명한다) · **«예약본 그대로
확정»은 내용의 재송신만 생략한다**(관계 선언은 그대로 눕고, 예약이 닫혔으면 상태
하나만 말한다).

여섯째가 설계로 붙는다: **명시 병립 지정은 대면 밖의 형제에도 닿는다** — 제시
집합의 제한(R10)은 응답의 것이고 지목은 답이 아니지만, 병립의 성립 조건(R21)은
두 길이 같은 문을 지난다.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from write_stage import (
    BEHAVIOUR,
    CONCEPT,
    REFLECTION,
    STRUCTURE,
    WriteStage,
)

from lncontext.body.write_thresholds import REGISTRATION_DRIFT_THRESHOLD
from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
)
from lncontext.body.cancel_op import CancelOp
from lncontext.body.cancel_reason import CancelReason
from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.hit_response import COMPLEMENT, RELATED, UNRELATED
from lncontext.body.register_request import RegisterRequest
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.refusal import Refusal
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import (
    DRAFT_STATE_COMMITTED,
    DRAFT_STATE_DISCARDED,
    NODE_STATE_ABSENT,
    REFUSAL_RETRY_SAME,
    REFUSAL_START_OVER,
    REFUSAL_USE_OTHER_TOOL,
)


def _complement(rejection: WriteRejection) -> Refusal:
    """병립 대상을 가리키는 거절 하나 — 인자 이름으로 고른다."""
    return next(
        one
        for one in rejection.refusals()
        if one.values.get("argument_name") == "sibling_complement_nos"
    )


def _request(
    stage: WriteStage,
    reservation_no: int,
    gist: str,
    stage_tag: str,
    parent: int,
    **extra: object,
) -> RegisterRequest:
    return RegisterRequest(
        reservation_no=reservation_no,
        gist=gist,
        body=f"{gist}의 본문",
        stage_tag=stage_tag,
        derivation_ref=parent,
        **extra,  # type: ignore[arg-type]
    )


# ── 시나리오 A·D — 단계 내 세분(형제 + 보완) ────────────────────────────────


def test_intra_stage_refinement_is_sibling_plus_complement() -> None:
    # ★단계 내 세분: 부모 한 칸 위 + 보완 응답(시나리오 A-3·D).
    stage = WriteStage()
    concept = stage.plant("컨셉 A", CONCEPT)
    design = stage.plant("설계 S", STRUCTURE, concept)

    stage.will_meet(design)
    reserved = stage.reserve("설계 S1", STRUCTURE, concept)
    assert design in reserved.presented_numbers()   # 닮아서 걸려 왔다.

    outcome = stage.register(
        _request(
            stage,
            reserved.reservation_no,
            "설계 S1",
            STRUCTURE,
            concept,
            hit_responses={design: COMPLEMENT},
        )
    )

    assert outcome.complements_laid == (design,)
    assert outcome.stage_tag == STRUCTURE           # 태그는 계산이 아니라 에코.
    edges = stage.ctx.edges().complements_of(outcome.item_no)
    assert [(e.from_no, e.to_no, e.attr) for e in edges] == [
        (outcome.item_no, design, "complements")
    ]
    # 매듭 불요 — 아무것도 닫지 않았다(시나리오 D).
    assert stage.ctx.projection().is_knot(outcome.item_no) is False


def test_a_sibling_that_never_surfaced_can_be_named_as_a_complement() -> None:
    # ★대면에 안 뜬 형제에도 병립이 눕는다 — 제시 집합 제한은 응답의 것.
    stage = WriteStage()
    concept = stage.plant("컨셉 A", CONCEPT)
    unseen = stage.plant("설계 S", STRUCTURE, concept)

    reserved = stage.reserve("설계 S1", STRUCTURE, concept)
    assert unseen not in reserved.presented_numbers()   # 검색이 못 골랐다.

    outcome = stage.register(
        _request(
            stage,
            reserved.reservation_no,
            "설계 S1",
            STRUCTURE,
            concept,
            complements=(unseen,),
        )
    )

    assert outcome.complements_laid == (unseen,)
    edges = stage.ctx.edges().complements_of(outcome.item_no)
    assert [(e.from_no, e.to_no, e.attr) for e in edges] == [
        (outcome.item_no, unseen, "complements")
    ]


def test_a_named_complement_and_the_same_answer_fold_into_one_edge() -> None:
    # 명시 지정 ∪ «보완» 응답 = 중복 접힌 병립 간선 하나(인용과 같은 결).
    stage = WriteStage()
    concept = stage.plant("컨셉 A", CONCEPT)
    design = stage.plant("설계 S", STRUCTURE, concept)

    stage.will_meet(design)
    reserved = stage.reserve("설계 S1", STRUCTURE, concept)
    outcome = stage.register(
        _request(
            stage,
            reserved.reservation_no,
            "설계 S1",
            STRUCTURE,
            concept,
            complements=(design,),
            hit_responses={design: COMPLEMENT},
        )
    )

    assert outcome.complements_laid == (design,)
    assert len(stage.ctx.edges().complements_of(outcome.item_no)) == 1


def test_a_named_complement_in_another_place_is_refused_with_the_condition(
) -> None:
    # R21은 «어느 조건이 깨졌는가»를 구별해 말한다 — 지목한 길도 같은 문이다.
    stage = WriteStage()
    concept = stage.plant("컨셉 A", CONCEPT)
    other_concept = stage.plant("컨셉 B", CONCEPT)
    elsewhere = stage.plant("남의 설계", STRUCTURE, other_concept)

    reserved = stage.reserve("설계 S1", STRUCTURE, concept)

    with pytest.raises(WriteRejection) as caught:
        stage.register(
            _request(
                stage,
                reserved.reservation_no,
                "설계 S1",
                STRUCTURE,
                concept,
                complements=(elsewhere,),
            )
        )

    refusal = _complement(caught.value)
    assert refusal.values["node_no"] == elsewhere
    assert refusal.values["expected"]["parent_no"] == other_concept
    assert refusal.values["actual"]["parent_no"] == concept
    assert stage.ctx.edges().complements_of(reserved.reservation_no) == ()


def test_a_named_complement_of_a_number_that_is_not_there_is_refused() -> None:
    # 지목은 답이 아니라 지목이므로 R10을 안 지난다 — 그래도 실재는 R21이 문다.
    stage = WriteStage()
    concept = stage.plant("컨셉 A", CONCEPT)
    reserved = stage.reserve("설계 S1", STRUCTURE, concept)

    with pytest.raises(WriteRejection) as caught:
        stage.register(
            _request(
                stage,
                reserved.reservation_no,
                "설계 S1",
                STRUCTURE,
                concept,
                complements=(404,),
            )
        )

    refusal = _complement(caught.value)
    assert refusal.values["node_no"] == 404
    assert refusal.values["node_state"] == NODE_STATE_ABSENT
    assert [one.values["argument_name"] for one in caught.value.refusals()] == [
        "sibling_complement_nos"
    ], "지목은 답이 아니라 지목이라 제시 집합 검사를 안 지난다"


def test_an_explicit_citation_lays_one_citation_edge_stamped_with_the_target_revision() -> None:
    # 명시 인용 하나가 citation 표에 그때-판 서수로 한 행 눕는다; related 답은 related_link에 따로 눕는다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    first = stage.plant("설계 하나", STRUCTURE, concept)

    stage.will_meet(first)
    reserved = stage.reserve("설계 둘", STRUCTURE, concept)
    outcome = stage.register(
        _request(
            stage,
            reserved.reservation_no,
            "설계 둘",
            STRUCTURE,
            concept,
            citations=(first,),
            hit_responses={first: RELATED},
        )
    )

    assert outcome.citations_laid == (first,)
    edges = stage.ctx.edges().citations_from(outcome.item_no)
    assert len(edges) == 1
    assert edges[0].to_no == first
    assert edges[0].target_ordinal == 1      # 그때-판 = 대상의 현행 판 서수.


def test_unrelated_answer_lays_no_edge_but_stays_in_the_ledger() -> None:
    # 무관 = 무간선(사건에만 남는 감사 재료)(마지막).
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    sibling = stage.plant("설계 하나", STRUCTURE, concept)

    stage.will_meet(sibling)
    reserved = stage.reserve("설계 둘", STRUCTURE, concept)
    outcome = stage.register(
        _request(
            stage,
            reserved.reservation_no,
            "설계 둘",
            STRUCTURE,
            concept,
            hit_responses={sibling: UNRELATED},
        )
    )

    assert outcome.citations_laid == ()
    assert outcome.complements_laid == ()
    assert stage.ctx.edges().citations_from(outcome.item_no) == ()
    assert stage.ctx.reservations().answered_numbers(
        outcome.item_no
    ) == frozenset({sibling})


# ── 이 문은 아무것도 물리지 않는다 ────────────────────────────


def test_registration_never_supersedes_and_never_migrates() -> None:
    """★대체 인자가 걷혔다 — 등록은 새 항목 하나를 세울 뿐이다.

    옛 계약에서는 이 자리에서 구 노드가 철거되고 그 자식이 새 항목 아래로
    옮겨졌다. 지금 그 일은 대체 문의 것이고, 등록의 흔적은 편입 하나여야
    한다 — 이행 칸도 비어 있다. 확정이 물리는 길은 같은 세션이 방금 쓴 자식 없는
    node와 초안이 밝힌 대체뿐이고, 그 인자가 없으면 물린
    것도 옮긴 것도 없다.
    """
    stage = WriteStage()
    concept = stage.plant("컨셉 A", CONCEPT)
    design = stage.plant("설계 B", STRUCTURE, concept)
    stage.plant("동작 C", BEHAVIOUR, design)
    stage.corpus.calls.clear()

    reserved = stage.reserve("설계 B′", STRUCTURE, concept)
    outcome = stage.register(
        RegisterRequest(
            reservation_no=reserved.reservation_no,
            gist="설계 B′",
            body="설계 B′의 본문",
            stage_tag=STRUCTURE,
            derivation_ref=concept,
        )
    )

    assert stage.corpus.calls == [("admit", outcome.item_no)]
    assert stage.ctx.edges().migration_total() == 0
    assert stage.ctx.projection().is_withdrawn(design) is False
    assert outcome.migrated_children is None
    assert outcome.superseded_no is None
    assert outcome.citation_count() == 0
    assert outcome.complement_count() == 0


def test_a_complement_target_in_another_family_breaks_r21() -> None:
    # R21 — 병립의 형제 조건은 **보완 간선의 것**으로 남는다.
    stage = WriteStage()
    first_concept = stage.plant("컨셉 하나", CONCEPT)
    other_concept = stage.plant("컨셉 둘", CONCEPT)
    stranger = stage.plant("남의 설계", STRUCTURE, other_concept)

    reserved = stage.reserve("내 설계", STRUCTURE, first_concept)
    with pytest.raises(WriteRejection) as caught:
        stage.register(
            RegisterRequest(
                reservation_no=reserved.reservation_no,
                gist="내 설계",
                body="본문",
                stage_tag=STRUCTURE,
                derivation_ref=first_concept,
                complements=(stranger,),
            )
        )

    refusal = _complement(caught.value)
    assert refusal.values["expected"]["parent_no"] == other_concept
    assert refusal.values["actual"]["parent_no"] == first_concept


# ── 응답의 임의성과 그 경계 ─────────────────────────────────────────────────


def test_answering_a_number_that_was_never_presented_is_r10() -> None:
    # 임의성은 «답 안 해도 된다»이지 «본 적 없는 것에 답해도 된다»가 아니다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    unseen = stage.plant("다른 가지 설계", STRUCTURE, concept)
    behaviour_parent = stage.plant("설계", STRUCTURE, concept)
    reserved = stage.reserve("동작", BEHAVIOUR, behaviour_parent)

    with pytest.raises(WriteRejection) as caught:
        stage.register(
            _request(
                stage,
                reserved.reservation_no,
                "동작",
                BEHAVIOUR,
                behaviour_parent,
                hit_responses={unseen: RELATED},
            )
        )

    refusal = next(
        one
        for one in caught.value.refusals()
        if one.values.get("argument_name") == "relation_tag_by_no"
    )
    assert refusal.values["actual"] == [unseen]
    assert unseen not in refusal.values["expected"]


def test_no_answer_at_all_commits_and_lays_no_edge_to_the_shown_node() -> None:
    # 보인 번호에 답하라는 요구는 없다 — 무응답 확정이 서고 보인 node와는 간선이 없다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    sibling = stage.plant("설계 하나", STRUCTURE, concept)
    stage.will_meet(sibling)
    reserved = stage.reserve("설계 둘", STRUCTURE, concept)

    outcome = stage.register(
        _request(
            stage, reserved.reservation_no, "설계 둘", STRUCTURE, concept
        )
    )

    ledger = stage.ctx.reservations()
    assert outcome.item_no == reserved.reservation_no
    assert ledger.presented_numbers(outcome.item_no) == frozenset({sibling})
    assert ledger.answered_numbers(outcome.item_no) == frozenset()
    assert ledger.state(outcome.item_no) == "committed"
    assert outcome.citations_laid == () and outcome.related_laid == () and outcome.complements_laid == ()


def test_a_replaces_answer_is_refused_and_the_draft_stays_open() -> None:
    # 대면 replaces 답으로 물리는 길은 걷혔다 — 그 답은 조용히 인용으로 눕지 않고 거절된다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    sibling = stage.plant("설계 하나", STRUCTURE, concept)
    stage.will_meet(sibling)
    reserved = stage.reserve("설계 둘", STRUCTURE, concept)

    with pytest.raises(WriteRejection) as caught:
        stage.register(
            _request(
                stage, reserved.reservation_no, "설계 둘", STRUCTURE, concept,
                hit_responses={sibling: "replaces"},
            )
        )

    (refusal,) = caught.value.refusals()
    assert refusal.values["argument_name"] == "relation_tag_by_no"
    assert refusal.values["actual"] == [sibling]
    assert stage.ctx.reservations().state(reserved.reservation_no) == "open"
    assert stage.ctx.projection().current_of(sibling) is not None


def test_an_unrelated_answer_for_every_shown_number_passes() -> None:
    # 무관도 답이다 — 간선 없이 사건에만 남는다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    sibling = stage.plant("설계 하나", STRUCTURE, concept)
    stage.will_meet(sibling)
    reserved = stage.reserve("설계 둘", STRUCTURE, concept)

    outcome = stage.register(
        _request(
            stage,
            reserved.reservation_no,
            "설계 둘",
            STRUCTURE,
            concept,
            hit_responses={sibling: UNRELATED},
        )
    )

    assert outcome.item_no == reserved.reservation_no
    ledger = stage.ctx.reservations()
    assert ledger.presented_numbers(outcome.item_no) == frozenset({sibling})
    assert ledger.answered_numbers(outcome.item_no) == frozenset({sibling})
    assert ledger.state(outcome.item_no) == "committed"


# ── 등록 표류(R11) — 유일하게 재료를 동반하는 거절 ──────────────────────────


def test_drift_over_the_threshold_rejects_with_a_fresh_confrontation() -> None:
    # ★R11: 문턱 0.20 초과 → 재대면 재료 동반 · **예약 생존** · 항목 없음.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    far_away = stage.plant("남의 동작", BEHAVIOUR, design)
    reserved = stage.reserve("새 설계", STRUCTURE, concept, body="예약 때의 본문")

    stage.confrontation.hits = (
        ConfrontationHit(
            item_no=far_away,
            gist="남의 동작",
            excerpt="발췌",
            stage_tag=BEHAVIOUR,
            current_parent=design,
            similarity_ground="유사",
        ),
    )
    with pytest.raises(WriteRejection) as caught:
        stage.register(
            RegisterRequest(
                reservation_no=reserved.reservation_no,
                gist="새 설계",
                body="완전히 다른 글이 됐다",
                stage_tag=STRUCTURE,
                derivation_ref=concept,
                drift=0.51,
            )
        )

    refusal = next(
        one
        for one in caught.value.refusals()
        if one.code == REFUSAL_RETRY_SAME
    )
    assert refusal.values["threshold"] == REGISTRATION_DRIFT_THRESHOLD
    assert refusal.values["drift"] == 0.51
    assert refusal.values["draft_no"] == reserved.reservation_no
    # 출구를 지나지 않은 무대라 상태가 없어 번호만 나간다.
    assert str(far_away) in refusal.values["similar_nodes"]
    # 예약은 살아 있고, 항목은 서지 않았다.
    ledger = stage.ctx.reservations()
    assert ledger.state(reserved.reservation_no) == "open"
    assert stage.ctx.items().head(reserved.reservation_no) is None
    # 재대면에서 본 번호는 다음 시도에서 답할 수 있다(제시 집합은 합집합).
    assert far_away in ledger.presented_numbers(reserved.reservation_no)


def test_after_a_drift_rejection_the_same_reservation_can_register() -> None:
    # 벌이 아니라 한 바퀴 더 도는 문이다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    far_away = stage.plant("남의 동작", BEHAVIOUR, design)
    reserved = stage.reserve("새 설계", STRUCTURE, concept, body="예약 때의 본문")
    stage.confrontation.hits = (
        ConfrontationHit(
            item_no=far_away,
            gist="남의 동작",
            excerpt="발췌",
            stage_tag=BEHAVIOUR,
            current_parent=design,
            similarity_ground="유사",
        ),
    )
    with pytest.raises(WriteRejection):
        stage.register(
            RegisterRequest(
                reservation_no=reserved.reservation_no,
                gist="새 설계",
                body="다듬은 본문",
                stage_tag=STRUCTURE,
                derivation_ref=concept,
                drift=0.51,
            )
        )

    outcome = stage.register(
        RegisterRequest(
            reservation_no=reserved.reservation_no,
            gist="새 설계",
            body="다듬은 본문",
            stage_tag=STRUCTURE,
            derivation_ref=concept,
            drift=0.11,
            hit_responses={far_away: RELATED},
        )
    )

    # related 답은 근거 인용이 아니라 related 연결로 눕는다.
    assert outcome.citations_laid == ()
    assert outcome.related_laid == (far_away,)


def test_a_changed_body_with_no_measurement_is_a_wiring_fault_not_a_refusal(
) -> None:
    """계량은 **표면이 늘 한다** — 값이 없는 자리가 요청에 없다.

    앞 판은 이 자리를 거절로 답했는데, 표면이 ``None`` 을 내는 경우는 «바이트
    동일»과 «초안 부재»뿐이라 MCP 경로에서 도달 불가였다 — 도달 못 하는 거절은
    부르는 쪽에게 아무것도 안 말한다.
    """
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept, body="예약 본문")

    outcome = stage.register(
        RegisterRequest(
            reservation_no=reserved.reservation_no,
            gist="설계",
            body="바뀐 본문",
            stage_tag=STRUCTURE,
            derivation_ref=concept,
        )
    )

    head = stage.ctx.items().head(outcome.item_no)
    assert head is not None and head.body == "바뀐 본문"


def test_identical_body_needs_no_measurement() -> None:
    # 바이트 동일이면 표류는 정의상 0 — 계량을 요구하지 않는다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept, body="같은 본문")

    outcome = stage.register(
        RegisterRequest(
            reservation_no=reserved.reservation_no,
            gist="설계",
            body="같은 본문",
            stage_tag=STRUCTURE,
            derivation_ref=concept,
        )
    )

    assert outcome.item_no == reserved.reservation_no


# ── 예약본 그대로 확정(as_reserved) ─────────────────────────────────────────


def test_as_reserved_lays_the_reserved_text_verbatim() -> None:
    # ★다듬을 게 없으면 같은 본문을 두 번 보내지 않는다 — 예약본이 그대로 눕는다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve(
        "예약 때의 요지", STRUCTURE, concept, body="예약 때의 본문"
    )
    stage.corpus.calls.clear()

    outcome = stage.register(
        RegisterRequest(
            reservation_no=reserved.reservation_no,
            as_reserved=True,
            derivation_ref=concept,
        )
    )

    head = stage.ctx.items().head(outcome.item_no)
    assert head is not None
    assert (head.gist, head.body, head.stage_tag) == (
        "예약 때의 요지",
        "예약 때의 본문",
        STRUCTURE,
    )
    assert outcome.stage_tag == STRUCTURE      # 응답의 태그도 예약본에서 온다.
    assert stage.corpus.calls == [("admit", outcome.item_no)]


def test_as_reserved_on_a_closed_reservation_says_only_the_state() -> None:
    # 종속 — 확정 내용이 예약에 있으므로 예약이 없으면 나머지 검사는 재료가 없다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept)
    CancelOp(
        reserved.reservation_no, CancelReason("접었다"), stage.tick()
    ).apply(stage.ctx)

    with pytest.raises(WriteRejection) as caught:
        stage.register(
            RegisterRequest(
                reservation_no=reserved.reservation_no,
                as_reserved=True,
                derivation_ref=concept,
            )
        )

    # 다른 위반은 위반이 아니라 «예약 없음»의 그림자다 — 하나만 말한다.
    assert [one.code for one in caught.value.refusals()] == [
        REFUSAL_START_OVER
    ]
    assert caught.value.refusals()[0].values["draft_state"] == (
        DRAFT_STATE_DISCARDED
    )


def test_as_reserved_still_lays_the_relations_it_declares() -> None:
    # 생략되는 것은 **내용의 재송신**뿐이다 — 관계 선언은 그대로 간선이 된다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    sibling = stage.plant("설계 하나", STRUCTURE, concept)
    stage.will_meet(sibling)
    reserved = stage.reserve("설계 둘", STRUCTURE, concept)
    assert sibling in reserved.presented_numbers()

    outcome = stage.register(
        RegisterRequest(
            reservation_no=reserved.reservation_no,
            as_reserved=True,
            derivation_ref=concept,
            hit_responses={sibling: RELATED},
        )
    )

    # related 답은 근거 인용이 아니라 제 표의 related 연결로 눕는다.
    assert outcome.citations_laid == ()
    assert outcome.related_laid == (sibling,)
    assert stage.ctx.edges().citations_from(outcome.item_no) == ()
    links = stage.ctx.edges().related_links_of(outcome.item_no)
    assert [(link.from_no, link.to_no) for link in links] == [(outcome.item_no, sibling)]


# ── 근거 인용 ⊥ related 연결 ─────────────────────────


def _met(stage: WriteStage, *numbers: int) -> None:
    stage.will_meet(*numbers)


def test_cited_nos_lay_citations_and_related_answers_lay_related_links() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    grounds = stage.plant("근거 설계", STRUCTURE, concept)
    neighbour = stage.plant("닿는 설계", STRUCTURE, concept)
    _met(stage, grounds, neighbour)
    reserved = stage.reserve("새 설계", STRUCTURE, concept)

    outcome = stage.register(
        _request(stage, reserved.reservation_no, "새 설계", STRUCTURE, concept,
                 citations=(grounds,),
                 hit_responses={grounds: UNRELATED, neighbour: RELATED})
    )

    edges = stage.ctx.edges()
    assert outcome.citations_laid == (grounds,) and outcome.related_laid == (neighbour,)
    assert [edge.to_no for edge in edges.citations_from(outcome.item_no)] == [grounds]
    assert edges.citations_to(neighbour) == ()
    assert edges.related_of(outcome.item_no) == (neighbour,)


def test_a_target_both_cited_and_answered_related_gets_one_row_in_each_table() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    both = stage.plant("인용도 하고 닿기도 하는 설계", STRUCTURE, concept)
    _met(stage, both)
    reserved = stage.reserve("새 설계", STRUCTURE, concept)

    outcome = stage.register(
        _request(stage, reserved.reservation_no, "새 설계", STRUCTURE, concept,
                 citations=(both,), hit_responses={both: RELATED})
    )

    edges = stage.ctx.edges()
    assert outcome.citations_laid == (both,) and outcome.related_laid == (both,)
    assert [edge.to_no for edge in edges.citations_from(outcome.item_no)] == [both]
    assert [link.to_no for link in edges.related_links_of(outcome.item_no)] == [both]


def test_related_of_reads_both_ends_of_a_link() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    older = stage.plant("앞 설계", STRUCTURE, concept)
    _met(stage, older)
    reserved = stage.reserve("새 설계", STRUCTURE, concept)
    outcome = stage.register(
        _request(stage, reserved.reservation_no, "새 설계", STRUCTURE, concept,
                 hit_responses={older: RELATED})
    )

    edges = stage.ctx.edges()
    assert edges.related_of(outcome.item_no) == (older,)
    assert edges.related_of(older) == (outcome.item_no,)
    assert edges.citations_to(older) == ()


def test_a_cited_number_that_does_not_exist_is_refused_and_lays_nothing() -> None:
    """방어 시험: 없는 번호를 근거로 넣은 확정은 거절되고 두 표 어디에도 행이 늘지 않는다."""
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    neighbour = stage.plant("닿는 설계", STRUCTURE, concept)
    _met(stage, neighbour)
    reserved = stage.reserve("새 설계", STRUCTURE, concept)
    missing = 9_999

    with pytest.raises(WriteRejection):
        stage.register(
            _request(stage, reserved.reservation_no, "새 설계", STRUCTURE, concept,
                     citations=(missing,), hit_responses={neighbour: RELATED})
        )

    edges = stage.ctx.edges()
    assert edges.related_of(neighbour) == ()
    assert edges.citations_from(reserved.reservation_no) == ()
    assert edges.related_links_of(reserved.reservation_no) == ()
    # 거절 뒤에도 같은 예약은 바른 인자로 확정된다 — 제어 가능한 실패다.
    outcome = stage.register(
        _request(stage, reserved.reservation_no, "새 설계", STRUCTURE, concept,
                 hit_responses={neighbour: RELATED})
    )
    assert edges.related_of(outcome.item_no) == (neighbour,)


# ── 뿌리·처분·예약 상태 ─────────────────────────────────────────────────────


def test_a_verdict_on_a_stage_that_cannot_close_points_at_the_plain_door(
) -> None:
    """처분은 반성 계열에서만 — 응대는 «판정 없는 짝 문으로 가라»다.
    """
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept)

    with pytest.raises(WriteRejection) as caught:
        stage.register(
            _request(
                stage,
                reserved.reservation_no,
                "설계",
                STRUCTURE,
                concept,
                disposition="done",
            )
        )

    refusal = next(
        one
        for one in caught.value.refusals()
        if one.code == REFUSAL_USE_OTHER_TOOL
    )
    assert refusal.values["stage_tag"] == STRUCTURE
    assert refusal.values["expected"] == list(stage.ctx.process_definition().disposition_tags())
    assert refusal.values["tool"] == "modify_and_commit_draft"


def test_disposition_outside_the_vocabulary_is_r12() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    rungs = stage.ladder(design)
    reserved = stage.reserve("매듭", REFLECTION, rungs[-1])

    with pytest.raises(WriteRejection) as caught:
        stage.register(
            _request(
                stage,
                reserved.reservation_no,
                "매듭",
                REFLECTION,
                rungs[-1],
                disposition="추가",
            )
        )

    refusal = next(
        one
        for one in caught.value.refusals()
        if one.values.get("argument_name") == "verdict_tag"
    )
    assert refusal.values["actual"] == "추가"
    assert refusal.values["expected"] == ["done"]


def test_a_new_revision_cannot_carry_the_stored_only_changed() -> None:
    """changed 는 저장 어휘에만 남는다 — 새 판의 처분은 쓰기 어휘(done)뿐이다."""
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    rungs = stage.ladder(design)
    reserved = stage.reserve("매듭", REFLECTION, rungs[-1])

    with pytest.raises(WriteRejection) as caught:
        stage.register(
            _request(
                stage,
                reserved.reservation_no,
                "매듭",
                REFLECTION,
                rungs[-1],
                disposition="changed",
            )
        )

    (refusal,) = caught.value.refusals()
    assert refusal.values["argument_name"] == "verdict_tag"
    assert refusal.values["actual"] == "changed"
    assert refusal.values["expected"] == ["done"]


def test_registering_twice_points_at_the_supersede_door() -> None:
    # 예약 상태 — 이미 등록된 번호는 등록의 문이 아니다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept)
    stage.register(
        _request(stage, reserved.reservation_no, "설계", STRUCTURE, concept)
    )

    with pytest.raises(WriteRejection) as caught:
        stage.register(
            _request(
                stage, reserved.reservation_no, "설계", STRUCTURE, concept
            )
        )

    refusal = next(
        one
        for one in caught.value.refusals()
        if one.code == REFUSAL_USE_OTHER_TOOL
    )
    assert refusal.values["tool"] == "supersede_node_by_newer_leaf"
    assert refusal.values["draft_state"] == DRAFT_STATE_COMMITTED
    assert refusal.values["arguments"] == {
        "node_no": reserved.reservation_no
    }


def test_citation_to_a_missing_number_is_r9() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept)

    with pytest.raises(WriteRejection) as caught:
        stage.register(
            _request(
                stage,
                reserved.reservation_no,
                "설계",
                STRUCTURE,
                concept,
                citations=(4_040,),
            )
        )

    refusal = next(
        one
        for one in caught.value.refusals()
        if one.values.get("argument_name") == "cited_nos"
    )
    assert refusal.values["node_no"] == 4_040
    assert refusal.values["node_state"] == NODE_STATE_ABSENT


# ── 거절은 저장 사건을 0으로 남긴다 ─────────────────────────────────────────


def _row_counts(database: Path) -> dict[str, int]:
    """별도 read 연결로 영속을 센다 — 공개 관측(테스트 SSOT의 관례)."""
    connection = sqlite3.connect(str(database))
    try:
        return {
            table: int(
                connection.execute(
                    f"SELECT COUNT(*) FROM {table}"  # noqa: S608 — 상수 표 이름
                ).fetchone()[0]
            )
            for table in (
                "item_revision",
                "derivation",
                "derivation_migration",
                "citation",
                "parallel",
                "reservation_event",
            )
        }
    finally:
        connection.close()


def test_every_rejection_leaves_zero_stored_events(tmp_path: Path) -> None:
    # ★거절 = rollback. (R11만 예외이고 그건 위 시험이 이유와 함께 못박는다.)
    database = tmp_path / "vault.db"
    stage = WriteStage(str(database))
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    child = stage.plant("동작", BEHAVIOUR, design)
    knot = stage.knot_under(child)
    reserved = stage.reserve("후계", STRUCTURE, concept)
    before = _row_counts(database)

    attempts = (
        # R10 — 본 적 없는 번호에 응답.
        RegisterRequest(
            reservation_no=reserved.reservation_no,
            gist="후계",
            body="후계의 본문",
            stage_tag=STRUCTURE,
            derivation_ref=concept,
            hit_responses={child: RELATED},
        ),
        # R20 — 사다리 결손.
        RegisterRequest(
            reservation_no=reserved.reservation_no,
            gist="후계",
            body="후계의 본문",
            stage_tag=REFLECTION,
            derivation_ref=concept,
            disposition="done",
        ),
        # R9 — 없는 번호 인용.
        RegisterRequest(
            reservation_no=reserved.reservation_no,
            gist="후계",
            body="후계의 본문",
            stage_tag=STRUCTURE,
            derivation_ref=concept,
            citations=(9_999,),
        ),
        # R21 — 보완 대상이 형제가 아니다.
        RegisterRequest(
            reservation_no=reserved.reservation_no,
            gist="후계",
            body="후계의 본문",
            stage_tag=STRUCTURE,
            derivation_ref=concept,
            complements=(child,),
        ),
    )
    for attempt in attempts:
        with pytest.raises(WriteRejection):
            stage.register(attempt)

    assert _row_counts(database) == before
    assert stage.corpus.calls[-1] == ("admit", knot)   # 마지막 성공분 그대로.


def _session_of(key: str) -> str:
    return key.split("/agent:", 1)[0]


def _rewrite(stage: WriteStage, old: int, parent: int) -> RegisterRequest:
    reserved = stage.reserve("다시 정한 컨셉", CONCEPT, parent)
    return RegisterRequest(
        reservation_no=reserved.reservation_no,
        gist="다시 정한 컨셉",
        body="다시 정한 컨셉의 본문",
        stage_tag=CONCEPT,
        derivation_ref=parent,
        citations=(old,),
        supersedes_own_recent_no=old,
    )


def test_a_recent_own_rewrite_retires_the_old_node_on_itself() -> None:
    """방금 쓴 제 node를 확정이 물린다 — 대체 간선의 근거는 새 node, 색인에서 철거."""
    stage = WriteStage()
    old = stage.plant("먼저 쓴 컨셉", CONCEPT, caller_key="claude:s1")
    parent = stage.ctx.projection().current_parent_of(old)
    assert parent is not None
    request = _rewrite(stage, old, parent)
    stage.corpus.calls.clear()

    outcome = stage.register(request, caller_key="claude:s1/agent:a1", session_of=_session_of)

    assert outcome.superseded_no == old
    assert stage.corpus.calls == [("admit", outcome.item_no), ("retract", old)]
    projection = stage.ctx.projection()
    assert projection.is_withdrawn(old) is True
    assert projection.successor_of(old) == outcome.item_no
    assert stage.ctx.edges().migration_total() == 0
    # 파생 상태 표가 같은 트랜잭션에서 따라 섰다 — 루트 후위 훑기와 같다.
    survey = projection.tree_survey(ROOT_ITEM_NO)
    assert {
        state.item_no: (state.state, state.close_no, state.is_open_leaf)
        for state in survey.each()
    } == {
        row.item_no: (row.state, row.close_no, row.is_open_leaf)
        for row in stage.ctx.tree_state().each()
    }


def test_a_refused_recent_own_rewrite_writes_nothing() -> None:
    """다른 세션이면 거절이고, 새 node도 대체도 색인 편입도 없다."""
    stage = WriteStage()
    old = stage.plant("남이 쓴 컨셉", CONCEPT, caller_key="claude:s2")
    parent = stage.ctx.projection().current_parent_of(old)
    assert parent is not None
    request = _rewrite(stage, old, parent)
    stage.corpus.calls.clear()

    with pytest.raises(WriteRejection):
        stage.register(request, caller_key="claude:s1", session_of=_session_of)

    assert stage.corpus.calls == []
    assert stage.ctx.projection().is_withdrawn(old) is False
    assert stage.ctx.projection().current_of(request.reservation_no) is None


def test_the_argument_without_a_session_splitter_is_a_wiring_fault() -> None:
    """문이 session_of를 안 넘겼으면 조용히 통과시키지 않고 크게 멈춘다."""
    stage = WriteStage()
    old = stage.plant("먼저 쓴 컨셉", CONCEPT, caller_key="claude:s1")
    parent = stage.ctx.projection().current_parent_of(old)
    assert parent is not None
    request = _rewrite(stage, old, parent)

    with pytest.raises(ValueError, match="session_of"):
        stage.register(request, caller_key="claude:s1")

    assert stage.ctx.projection().is_withdrawn(old) is False
