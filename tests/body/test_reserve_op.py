"""ReserveOp 공개 계약 — 추가 2스텝의 첫 스텝 (시나리오 B).

과녁 셋: **문 앞의 전이 검사**(사다리 결손·자기 전이가 여기서 죽는다) ·
**형제는 계수로 알려진다**(따로 싣는 몫이 없다) · **거절이 loud**
(허용되는 것 전량을 싣는다).
"""

from __future__ import annotations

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
    CONCEPT_ID,
)
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import (
    NODE_STATE_ABSENT,
    REFUSAL_FIX_ARGUMENT,
)


def test_knot_straight_to_the_top_is_rejected_with_the_whole_transition_table(
) -> None:
    # 시나리오 B: 컨셉 아래 매듭 직행 = 사다리 결손. 허용 전이 **전량**을 싣는다.
    stage = WriteStage()
    concept = stage.plant("성립 불가 컨셉", CONCEPT)

    with pytest.raises(WriteRejection) as caught:
        stage.reserve("이 컨셉은 접는다", REFLECTION, concept)

    rejection = caught.value
    refusal = next(
        one for one in rejection.refusals() if "parent_stage_tag" in one.values
    )
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert refusal.values["argument_name"] == "stage_name"
    assert refusal.values["parent_no"] == concept
    assert refusal.values["parent_stage_tag"] == CONCEPT
    assert refusal.values["actual"] == REFLECTION
    # 컨셉 다음에는 구조와 컨셉이 선다(다층 컨셉).
    assert refusal.values["expected"] == [STRUCTURE, CONCEPT]


def test_self_transition_is_rejected_and_points_at_sibling_plus_complement(
) -> None:
    # 단계 내 세분을 파생으로 표현하려는 시도 — 자기 전이는 표에 없다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)

    with pytest.raises(WriteRejection) as caught:
        stage.reserve("설계의 한 조각", STRUCTURE, design)

    refusal = next(
        one
        for one in caught.value.refusals()
        if "parent_stage_tag" in one.values
    )
    # 자기 전이는 표에 없다 — 값이 그 사실을 그대로 말한다(허용 전이에 없다).
    assert refusal.values["parent_stage_tag"] == STRUCTURE
    assert refusal.values["actual"] == STRUCTURE
    assert STRUCTURE not in refusal.values["expected"]


def test_terminal_tag_has_no_outgoing_transition() -> None:
    # 매듭 아래 파생 — 종단에서 나가는 전이가 0이라 표가 막는다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    knot = stage.knot_under(design)

    with pytest.raises(WriteRejection) as caught:
        stage.reserve("매듭 아래 설계", STRUCTURE, knot)

    refusal = next(
        one
        for one in caught.value.refusals()
        if "parent_stage_tag" in one.values
    )
    assert refusal.values["expected"] == [], "종단에서 나가는 전이가 0이다"


def test_a_sibling_that_did_not_surface_is_counted_not_carried() -> None:
    # ★검색이 빈손이면 대면도 빈손이다 — 형제의 존재는 **계수**가 말한다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    stage.plant("설계 하나", STRUCTURE, concept)
    stage.plant("설계 둘", STRUCTURE, concept)

    outcome = stage.reserve("설계 셋", STRUCTURE, concept)

    assert stage.confrontation.hits == ()          # seam은 빈손이었다.
    assert outcome.presented_numbers() == ()       # 형제를 얹는 몫이 없다.
    assert outcome.confrontation.boundary["sibling_count"] == 2


def test_a_sibling_that_surfaces_rides_the_search_ranking() -> None:
    # 형제도 같은 눈금으로 경쟁한다 — 걸리면 제 창구의 근거를 달고 온다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    first = stage.plant("설계 하나", STRUCTURE, concept)
    stage.plant("설계 둘", STRUCTURE, concept)
    stage.will_meet(first)

    outcome = stage.reserve("설계 셋", STRUCTURE, concept)

    assert outcome.presented_numbers() == (first,)
    assert [hit.similarity_ground for hit in outcome.confrontation.hits] == [
        "벡터"
    ]
    # 못 실은 몫은 여전히 계수가 말한다 — 히트 1 ⊥ 형제 2.
    assert outcome.confrontation.boundary["sibling_count"] == 2


def test_a_root_reservation_counts_the_siblings_under_the_root() -> None:
    """뿌리 특례가 없어졌으므로 모집단도 언제나 있다.

    루트 아래에 세우는 요청의 형제는 루트의 현행 자식들이다 — «상위가 없다»가
    아니라 «상위가 루트다»이므로 계수도 그 자리에서 참이다.
    """
    stage = WriteStage()
    stage.plant("먼저 선 세대", GENERATION)

    outcome = stage.reserve("다음 세대", GENERATION)

    assert outcome.confrontation.boundary["sibling_count"] == 1


def test_empty_confrontation_answers_with_boundary_values() -> None:
    # 0건은 거절이 아니라 경계의 값들이다.
    stage = WriteStage()

    outcome = stage.reserve("첫 컨셉", CONCEPT)

    assert outcome.presented_numbers() == ()
    boundary = outcome.confrontation.boundary
    # 검색 층의 계수는 한 칸도 안 잃고 그대로 실린다.
    assert stage.confrontation.boundary.items() <= boundary.items()
    assert boundary["sibling_count"] == 0            # 계수는 그 위에 얹힌다.
    assert outcome.reservation_no > 0


def test_reservation_number_and_window_come_back_with_the_confrontation(
) -> None:
    # 번호를 받는 행위와 정본 대면이 한 응답에 융합된다.
    stage = WriteStage()

    outcome = stage.reserve(CONCEPT_ID, CONCEPT, window=42.0)

    assert outcome.expires_at == stage.now() + 42.0
    assert stage.ctx.reservations().state(outcome.reservation_no) == "open"
    assert stage.confrontation.queries != []


def test_a_tag_outside_the_vocabulary_carries_the_whole_vocabulary() -> None:
    """어휘 밖 태그는 «그럼 무엇이 되는가»를 값으로 싣는다.

    ★공백·상한은 여기 없다 — 저장소를 안 봐도 참인 조건이라
    **선언**이 지고, 그 자리는 본체에 도달하지 않는다.
    """
    stage = WriteStage()

    with pytest.raises(WriteRejection) as caught:
        stage.reserve("요지", "없는층", body="본문")

    refusal = next(
        one
        for one in caught.value.refusals()
        if one.values.get("argument_name") == "stage_name"
    )
    assert refusal.values["actual"] == "없는층"
    assert CONCEPT in refusal.values["expected"]


def test_missing_parent_is_rejected_with_that_numbers_state() -> None:
    # R2 — «그 번호의 상태»를 싣는다.
    stage = WriteStage()

    with pytest.raises(WriteRejection) as caught:
        stage.reserve("떠 있는 설계", STRUCTURE, 404)

    refusal = next(
        one
        for one in caught.value.refusals()
        if one.values.get("argument_name") == "parent_no"
    )
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert refusal.values["node_no"] == 404
    assert refusal.values["node_state"] == NODE_STATE_ABSENT


def test_a_rejected_reservation_burns_no_number() -> None:
    # 거절은 저장 사건을 0으로 남긴다 — 번호는 재사용되지 않으므로 구멍도 안 낸다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)

    with pytest.raises(WriteRejection):
        stage.reserve("사다리 없는 매듭", REFLECTION, concept)
    after = stage.reserve("정상 설계", STRUCTURE, concept)

    assert after.reservation_no == concept + 1
    assert stage.ctx.reservations().open_reservations() == (
        after.reservation_no,
    )


def test_withdrawn_siblings_are_out_of_the_sibling_count() -> None:
    # 물러난 형제는 대면의 모집단에서 빠진다 — 계수의 모집단도 같아야
    # «N 중 몇이 실렸나»가 읽힌다. 후계만 남아 형제는 1이다.
        
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    knot = stage.knot_under(design)
    successor = stage.plant("후계 설계", STRUCTURE, concept)
    stage.supersede(design, successor, knot)
    stage.will_meet(successor)

    outcome = stage.reserve("또 다른 설계", STRUCTURE, concept)

    assert outcome.presented_numbers() == (successor,)
    assert design not in outcome.presented_numbers()
    assert outcome.confrontation.boundary["sibling_count"] == 1


def test_behaviour_under_structure_is_the_allowed_rung() -> None:
    # 정상 하강(시나리오 A) — 한 칸 아래는 통과한다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)

    outcome = stage.reserve("동작", BEHAVIOUR, design)

    assert stage.ctx.reservations().state(outcome.reservation_no) == "open"
