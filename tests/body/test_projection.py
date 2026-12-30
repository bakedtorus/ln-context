"""Projection 공개 계약 — 술어와 그 위에 선 정리.

여기서 보는 것은 **술어 한 벌이 쓰기와 지도에 같은 답을 준다**는 계약이다.
재료는 실 op으로 세운 트리다(무대 = ``write_stage``) — 손으로 조립한 트리는
시스템이 실제로 만들 수 있는 트리가 아니라, 술어가 그 위에서 참이어도 아무것도
증명하지 못한다.
"""

from __future__ import annotations

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
)
from write_stage import (
    BEHAVIOUR,
    CONCEPT,
    REFLECTION,
    STRUCTURE,
    WriteStage,
)



def test_knot_is_current_plus_disposition_and_record_is_not() -> None:
    # 매듭 = 현행 ∧ 처분 있음 ⊥ 기록 = 반성 계열인데 처분 없음(닫지 않는다).
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    rungs = stage.ladder(concept)
    record = stage.plant("시험 기록", REFLECTION, rungs[-1])
    knot = stage.plant("결론", REFLECTION, rungs[-1], disposition="done")

    projection = stage.ctx.projection()
    assert projection.is_knot(knot) is True
    assert projection.is_knot(record) is False
    assert projection.disposition_of(knot) == "done"
    assert projection.disposition_of(record) is None


def test_stage_tag_is_read_from_the_add_revision() -> None:
    # 태그는 항목 불변 속성이라 add 판에만 실린다 — 개정 뒤에도 그 칸을 읽는다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    stage.ctx.items().append_revision(
        birth=stage.ctx.birth_issuer().issue(),
        item_no=concept,
        verb="modify",
        gist=CONCEPT_ID,
        body="고쳐 쓴 본문",
        body_digest=stage.ctx.items().digest_of("고쳐 쓴 본문"),
        captured_at=stage.tick(),
        knot_ref=None,
    )
    assert stage.ctx.projection().stage_tag_of(concept) == CONCEPT


def test_covers_is_upward_and_a_knot_covers_its_ancestor() -> None:
    # 덮음은 상향이다 — 매듭은 하위에 매달려 자기 조상 사슬을 덮는다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    knot = stage.knot_under(design)

    projection = stage.ctx.projection()
    assert projection.covers(knot, design) is True
    assert projection.covers(knot, concept) is True
    # 아래로는 안 덮는다(매듭의 후손이 아니다).
    assert projection.covers(knot, knot) is False


def test_migrated_successor_is_not_covered_by_the_older_knot() -> None:
    # 반례의 지금 꼴: 근거(매듭)를 품은 가지는 물러난
    # node 아래 남고, 다른 자식만 후계로 간다 — 어느 쪽도 후계를 덮지 못한다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    child = stage.plant("동작", BEHAVIOUR, design)
    knot = stage.knot_under(child)
    other = stage.plant("다른 동작", BEHAVIOUR, design)

    successor = stage.plant("후계 설계", STRUCTURE, concept)
    stage.supersede(design, successor, knot)

    projection = stage.ctx.projection()
    # 근거 가지는 후계 아래로 가지 않았다 — 후계의 후손은 옮겨 온 다른 자식뿐.
    assert knot not in projection.descendants(successor)
    assert projection.descendants(successor) == (other,)
    # 그러니 덮이지 않는다 — 갓 태어난 전선이 즉시 닫히면 안 된다.
    assert projection.covers(knot, successor) is False
    # 구 노드 아래에는 근거 가지가 남아 그 매듭이 여전히 후손이다. 상태 계산에서
    # 구 노드는 «물러남»이 «닫힘»보다 먼저 판정되므로 그 매듭이 전선을
    # 다시 닫거나 열지 않는다.
    assert knot in projection.descendants(design)
    assert projection.is_withdrawn(design) is True


def test_a_knot_can_never_be_covered_so_it_is_not_revisable() -> None:
    # 정리: 매듭은 파생 부모가 못 되므로 후손이 ∅ — 덮는 매듭이 존재 불가.
    # ★별도 규칙 없이 covers가 구조적으로 거짓을 낸다(이 시험이 그 증명이다).
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    knot = stage.knot_under(design)
    other = stage.knot_under(design, disposition="done", prefix="둘째")

    projection = stage.ctx.projection()
    assert projection.descendants(knot) == ()
    assert projection.covers(other, knot) is False
    assert projection.covers(knot, knot) is False


def test_withdrawn_is_computed_from_the_successor_edge() -> None:
    # 물러남은 저장 칸이 아니라 «후계가 섰는가»의 계산이다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    knot = stage.knot_under(design)
    projection = stage.ctx.projection()
    assert projection.is_withdrawn(design) is False

    successor = stage.plant("후계 설계", STRUCTURE, concept)
    stage.supersede(design, successor, knot)
    assert projection.is_withdrawn(design) is True


def test_open_frontier_uses_the_maps_covering_not_direct_children() -> None:
    # 역행 재료(셋째 기둥) — «열림»은 지도의 덮음과 같은 한 벌이다:
    # 삭제·매듭·물러남·어떤 매듭에든 덮인 것을 뺀 나머지.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    behaviour = stage.plant("동작", BEHAVIOUR, design)
    knot = stage.knot_under(behaviour)
    open_design = stage.plant("열린 설계", STRUCTURE, concept)

    frontier = stage.ctx.projection().open_frontier_within(concept)
    assert knot not in frontier            # 매듭 자신은 전선이 아니다.
    assert behaviour not in frontier       # 종단 매듭이 조상 사슬을 덮는다.
    assert design not in frontier          # 중간 칸도 같은 덮음 아래다.
    assert open_design in frontier         # 덮이지 않은 가지만 남는다.
