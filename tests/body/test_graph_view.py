"""연결관계도의 공개 계약.

과녁 넷: **다이아몬드 접기**(같은 노드·같은 간선이 두 번 오지 않는다) · **삭제된
끝점은 표식만이고 확장 기점이 아니다** ⊥ **물러난 노드는 정상 확장된다**(이
표면이 물러난 몸체의 주 도달로다) · **중단 세 가지를 뭉치지 않는다**(반경 소진 ⊥
경계 고갈 ⊥ 예산 초과) · **요지·본문은 싣지 않는다**(위상만 답한다).
"""

from __future__ import annotations

import pytest
from write_stage import BEHAVIOUR, CONCEPT, STRUCTURE, WriteStage

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
)
from lncontext.interface_text import NODE_STATE_DELETED
from lncontext.body.graph_edge_row import (
    CITATION,
    DERIVATION,
    PARALLEL,
)
from lncontext.body.graph_result import (
    BOUNDARY_EXHAUSTED,
    BUDGET_EXCEEDED,
    RADIUS_EXHAUSTED,
)
from lncontext.body.graph_view import GraphView
from lncontext.body.item_store import ItemStore
from lncontext.body.register_request import RegisterRequest
from lncontext.body.read_rejection import ReadRejection
from lncontext.interface_text import (
    NODE_STATE_ABSENT,
    REFUSAL_FIX_ARGUMENT,
)


def _cite(stage: WriteStage, gist: str, parent: int, target: int) -> int:
    """*target* 을 인용하며 태어나는 항목 하나(인용은 등록 순간에만)."""
    reserved = stage.reserve(gist, STRUCTURE, parent)
    return stage.register(
        RegisterRequest(
            reservation_no=reserved.reservation_no,
            gist=gist,
            body=f"{gist}의 본문",
            stage_tag=STRUCTURE,
            derivation_ref=parent,
            citations=(target,),
        )
    ).item_no


def test_a_node_reachable_two_ways_is_folded_once() -> None:
    # 다이아몬드 접기 — visited가 노드도 간선도 한 번만 싣는다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    target = stage.plant("먼저 선 설계", STRUCTURE, concept)
    citer = _cite(stage, "인용하는 설계", concept, target)

    result = GraphView(stage.ctx).build([citer], radius=2)
    numbers = result.numbers()
    assert len(numbers) == len(set(numbers))
    assert target in numbers  # 인용으로 한 홉·부모로 두 홉 — 한 번만 든다.
    keys = [edge.key() for edge in result.edges()]
    assert len(keys) == len(set(keys))
    kinds = {edge.kind for edge in result.edges()}
    assert kinds == {DERIVATION, CITATION}


def test_a_deleted_endpoint_is_marked_but_never_expanded() -> None:
    # 삭제된 끝점: 표식만·요지 없음·확장 기점 아님.
    stage = WriteStage()
    left = stage.plant("컨셉 왼쪽", CONCEPT)
    right = stage.plant("컨셉 오른쪽", CONCEPT)
    doomed = stage.plant("지워질 설계", STRUCTURE, left)
    citer = _cite(stage, "인용하는 설계", right, doomed)
    stage.ctx.items().append_revision(
        birth=stage.ctx.birth_issuer().issue(),
        item_no=doomed,
        verb="delete",
        gist="",
        body="",
        body_digest=ItemStore.digest_of("지워질 설계의 본문"),
        captured_at=stage.tick(),
        knot_ref=1,
    )

    result = GraphView(stage.ctx).build([citer], radius=2)
    mark = result.mark_of(doomed)
    assert mark is not None
    assert mark.is_deleted is True
    assert mark.is_expandable() is False
    assert mark.mark_tag() == NODE_STATE_DELETED
    # 삭제된 끝의 부모(left)는 그 끝을 지나서는 창에 들어오지 않는다.
    assert left not in result.numbers()
    assert doomed in result.numbers()


def test_a_withdrawn_seed_expands_normally_and_links_to_its_heir() -> None:
    # 물러난 노드는 정상 노드다 — 이 표면이 물러난 몸체의 주 도달로다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    child = stage.plant("동작", BEHAVIOUR, design)
    # 옛 저장의 changed 판 — 대체 근거의 처분은 저장 값 그대로 실린다.
    knot = stage.knot_under(child, disposition="changed")
    successor = stage.plant("후계 설계", STRUCTURE, concept)
    stage.supersede(design, successor, knot)

    result = GraphView(stage.ctx).build([design], radius=1)
    mark = result.mark_of(design)
    assert mark is not None
    assert mark.is_withdrawn is True
    assert mark.successor_no == successor
    assert mark.is_expandable() is True
    assert concept in result.numbers()      # 부모로 뻗었다.
    assert successor in result.numbers()    # 대체 간선으로 후계에 이었다.

    supersession = next(
        edge
        for edge in result.edges()
        if edge.kind == PARALLEL and edge.attr == "supersedes"
    )
    assert supersession.from_no == successor and supersession.to_no == design
    assert supersession.ground_knot_no == knot
    assert supersession.ground_disposition == "changed"
    assert supersession.ground_knot_no == knot

    derivation = next(
        edge for edge in result.edges() if edge.kind == DERIVATION
    )
    # 파생 간선에는 근거 매듭 칸 자체가 비어 있다 — «없음»은 값의 부재다.
    assert derivation.ground_knot_no is None


def test_the_three_stops_are_told_apart() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    for index in range(4):
        stage.plant(f"설계 {index}", STRUCTURE, concept)

    view = GraphView(stage.ctx)
    # 반경 소진 — 물어본 만큼만 갔다(정상).
    assert view.build([concept], radius=1).stop_reason() == RADIUS_EXHAUSTED
    # 경계 고갈 — 그래프가 반경보다 작다.
    exhausted = view.build([concept], radius=9)
    assert exhausted.stop_reason() == BOUNDARY_EXHAUSTED
    # 예산 초과 — 어디서·얼마나 잘렸나를 함께 싣는다.
    squeezed = view.build([concept], radius=9, node_budget=3)
    assert squeezed.stop_reason() == BUDGET_EXCEEDED
    # 세대도 못 편 노드다 — concept의 파생 부모라 경계에 함께 선다.
    assert squeezed.unexpanded() == (concept, stage.generation())
    assert squeezed.dropped() > 0
    assert len(squeezed.unexpanded()) == 2


def test_radius_zero_answers_only_the_edges_inside_the_window() -> None:
    # r=0 = prune의 질의 — 밖으로 새 항목을 데려오지 않는다(마지막).
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    design = stage.plant("설계", STRUCTURE, concept)
    stage.plant("바깥 설계", STRUCTURE, concept)

    result = GraphView(stage.ctx).build([concept, design], radius=0)
    assert set(result.numbers()) == {concept, design}
    assert result.stop_reason() == RADIUS_EXHAUSTED
    assert [
        (edge.from_no, edge.to_no) for edge in result.edges()
    ] == [(design, concept)]


def test_an_absent_seed_is_refused_loudly() -> None:
    """빈 목록은 여기 안 온다 — 그 조건은 선언이 지고 광고한다."""
    stage = WriteStage()
    stage.plant(CONCEPT_ID, CONCEPT)
    view = GraphView(stage.ctx)

    with pytest.raises(ReadRejection) as absent:
        view.build([404], radius=1)
    refusal = absent.value.refusal()
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert refusal.values["argument_name"] == "seed_nos"
    assert refusal.values["node_state"] == NODE_STATE_ABSENT
    assert refusal.values["actual"] == [404]
