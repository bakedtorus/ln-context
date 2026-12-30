"""일의 계산 — 덮임·대기·끝남·막힘·우선순위·차례.

계산은 순수 함수라 저장소 없이 재료만 지어 규칙을 건다:

- 덮임은 현행 자식의 마지막 신고(full·partial·없음)이고, 대체된 자식·대체된 부모를 후계로
  따라간다 · 지금 자식이 아닌 주체의 신고는 세지 않는다.
- 대기는 처분된 node와 처분된 조상 아래를 빼고, partial의 남은 형제는 각자 판정한다 ·
  legacy 세대는 기본으로 걷지 않고, 기점으로 주면 같은 꼴로 걷는다.
- 끝남·막힘(조상 물림·풀기)·순환의 길·우선순위 물림·차례·다음 대상의 거리.
"""

from __future__ import annotations

from typing import Dict, Iterable, Optional, Tuple

from lncontext.body.product_stage_ids import (
    BEHAVIOUR_ID,
    CONCEPT_ID,
    GENERATION_ID,
    IMPLEMENTATION_ID,
    INTEGRATION_ID,
    PROJECT_ID,
    REFLECTION_ID,
    STRUCTURE_ID,
)
from lncontext.body.work_computation import (
    WorkMaterial,
    WorkNode,
    active_generation_nos,
    compute_work_state,
    deferral_cycle_path,
    tree_distance,
)
from lncontext.body.work_ledger_store import (
    CoverageClaim,
    DeferralEvent,
    PriorityEvent,
    WorkDisposition,
    WorkLedgerRows,
)
from lncontext.interface_text import (
    COVERAGE_SCOPE_FULL,
    COVERAGE_SCOPE_PARTIAL,
    DEFERRAL_ADD,
    DEFERRAL_REMOVE,
    PRIORITY_LATER,
    PRIORITY_NORMAL,
    PRIORITY_NOW,
    STATE_OPEN,
    STATE_RESOLVED,
    STATE_SUPERSEDED,
    WORK_DISPOSITION_LEGACY,
    WORK_DISPOSITION_TAKEOVER,
)

COVERABLE = (CONCEPT_ID, STRUCTURE_ID, BEHAVIOUR_ID, IMPLEMENTATION_ID)
REVIEW = (INTEGRATION_ID,)
TERMINAL = (REFLECTION_ID,)
GENERATIONS = (GENERATION_ID,)

# 0 project · 1 generation · 2 concept · 3·4 structure · 5 behaviour(3 아래) ·
# 6 implementation · 7 integration · 8 reflection(verdict로 닫힘 — 7을 덮는다)
BASE: Tuple[Tuple[int, Optional[int], str], ...] = (
    (0, None, PROJECT_ID),
    (1, 0, GENERATION_ID),
    (2, 1, CONCEPT_ID),
    (3, 2, STRUCTURE_ID),
    (4, 2, STRUCTURE_ID),
    (5, 3, BEHAVIOUR_ID),
    (6, 5, IMPLEMENTATION_ID),
    (7, 6, INTEGRATION_ID),
    (8, 7, REFLECTION_ID),
)
CLOSED_BY_DEFAULT = frozenset({8})
# 아래가 아직 리뷰되지 않은 사슬(7·8 없음) — 신고만이 덮는 자리를 재는 무대다.
OPEN_CHAIN: Tuple[Tuple[int, Optional[int], str], ...] = BASE[:7]


def _nodes(
    rows: Iterable[Tuple[int, Optional[int], str]] = BASE,
    superseded: Optional[Dict[int, int]] = None,
    resolved: Iterable[int] = CLOSED_BY_DEFAULT,
) -> Dict[int, WorkNode]:
    successors = superseded or {}
    closed = frozenset(resolved)
    return {
        no: WorkNode(
            node_no=no,
            parent_no=parent,
            stage_tag=stage,
            state=(
                STATE_SUPERSEDED if no in successors
                else STATE_RESOLVED if no in closed else STATE_OPEN
            ),
            successor_no=successors.get(no),
        )
        for no, parent, stage in rows
    }


def _material(
    nodes: Optional[Dict[int, WorkNode]] = None,
    claims: Iterable[CoverageClaim] = (),
    dispositions: Iterable[WorkDisposition] = (),
    priorities: Iterable[PriorityEvent] = (),
    deferrals: Iterable[DeferralEvent] = (),
) -> WorkMaterial:
    return WorkMaterial(
        nodes=_nodes() if nodes is None else nodes,
        ledgers=WorkLedgerRows(
            coverage_claims=tuple(claims),
            dispositions=tuple(dispositions),
            priorities=tuple(priorities),
            deferrals=tuple(deferrals),
        ),
        coverable_stage_tags=COVERABLE,
        generation_stage_tags=GENERATIONS,
        review_stage_tags=REVIEW,
        terminal_stage_tags=TERMINAL,
    )


def _claim(seq: int, covered: int, claimant: int, remaining: Tuple[int, ...] = ()) -> CoverageClaim:
    scope = COVERAGE_SCOPE_PARTIAL if remaining else COVERAGE_SCOPE_FULL
    return CoverageClaim(seq, covered, claimant, scope, remaining, float(seq))


def _legacy(seq: int, node: int) -> WorkDisposition:
    return WorkDisposition(seq, node, WORK_DISPOSITION_LEGACY, "옛 일", None, float(seq))


def _defer(seq: int, waiting: int, first: int, action: str = DEFERRAL_ADD) -> DeferralEvent:
    return DeferralEvent(seq, waiting, first, action, float(seq))


def _priority(seq: int, node: int, tag: str) -> PriorityEvent:
    return PriorityEvent(seq, node, tag, float(seq))


# ------------------------------------------------------------------ 덮임


def test_without_claims_every_coverable_node_waits() -> None:
    state = compute_work_state(_material(nodes=_nodes(OPEN_CHAIN)))
    assert state.waiting_nos == {2, 3, 4, 5, 6}
    assert not state.is_waiting(1)


def test_a_reflection_covers_its_path_up_to_the_concept_without_any_claim() -> None:
    # 8(verdict)이 7을 덮고, 7의 부모 축 6·5·3·2도 신고 없이 덮인다 — 형제 4만 남는다.
    state = compute_work_state(_material())
    assert state.waiting_nos == {4}
    assert {no: state.review_covers[no] for no in (2, 3, 5, 6, 7, 8)} == {
        2: 8, 3: 8, 5: 8, 6: 8, 7: 8, 8: 8,
    }
    assert 1 not in state.review_covers, "the generation is not a coverable stage"
    assert state.has_waiting_under(2) and not state.has_waiting_under(3)
    assert state.is_done(3) and not state.is_done(2)


def test_an_open_reflection_covers_what_is_above_it_and_waits_itself() -> None:
    state = compute_work_state(_material(nodes=_nodes(resolved=())))
    assert state.waiting_nos == {4, 8}
    assert state.review_covers[6] == 8 and 8 not in state.review_covers
    assert state.is_done(3), "a redesign waiting does not hold what comes first"


def test_the_smallest_reflection_on_the_path_is_the_one_that_covers() -> None:
    rows = (*BASE, (9, 5, IMPLEMENTATION_ID), (10, 9, INTEGRATION_ID), (11, 10, REFLECTION_ID))
    state = compute_work_state(_material(nodes=_nodes(rows, resolved=(8, 11))))
    assert state.review_covers[5] == 8 and state.review_covers[9] == 11
    assert state.review_covers[2] == 8


# ------------------------------------------------------------------ 리뷰 층·종단 층


def test_an_integration_waits_until_a_reflection_stands_under_it_with_or_without_verdict() -> None:
    bare = compute_work_state(_material(_nodes(BASE[:-1])))
    assert bare.is_waiting(7), "no reflection yet: it waits for its review"
    open_review = compute_work_state(_material(_nodes(resolved=())))
    assert not open_review.is_waiting(7), "a reflection without a verdict covers it too"
    assert open_review.review_covers[7] == 8


def test_an_open_reflection_waits_for_a_follow_up_and_a_closed_one_is_covered() -> None:
    state = compute_work_state(_material(_nodes(resolved=())))
    assert state.is_waiting(8)
    assert 8 not in state.review_covers
    closed = compute_work_state(_material())
    assert not closed.is_waiting(8)


def test_review_and_redesign_do_not_hold_a_deferral_but_count_as_waiting_under() -> None:
    rows = (*BASE[:-1], (9, 7, REFLECTION_ID), (10, 1, CONCEPT_ID))
    claims = [_claim(1, 2, 3, (4,)), _claim(2, 3, 5), _claim(3, 5, 6), _claim(4, 6, 7)]
    material = _material(
        _nodes(rows, resolved=()), claims=claims, deferrals=[_defer(1, 10, 3)]
    )
    state = compute_work_state(material)
    assert state.waiting_nos >= {9}, "the open reflection waits"
    assert state.is_done(3), "only an open reflection is left under 3"
    assert not state.is_blocked(10)
    assert state.has_waiting_under(3) and state.has_waiting_under(2)
    reviewed = compute_work_state(_material(_nodes(rows, resolved=(9,)), claims=claims))
    assert not reviewed.has_waiting_under(3)


def test_the_last_claim_of_a_current_child_is_the_coverage() -> None:
    state = compute_work_state(
        _material(claims=[_claim(1, 2, 3, (4,)), _claim(2, 2, 4)])
    )
    coverage = state.coverage[2]
    assert (coverage.claimant_no, coverage.scope_tag, coverage.remaining_nos) == (4, COVERAGE_SCOPE_FULL, ())
    assert not state.is_waiting(2)


def test_a_partial_claim_covers_the_parent_and_leaves_the_named_siblings_to_their_own_judgement() -> None:
    state = compute_work_state(_material(claims=[_claim(1, 2, 3, (4,)), _claim(2, 3, 5)]))
    assert state.coverage[2].remaining_nos == (4,)
    assert not state.is_waiting(2)
    assert not state.is_waiting(3)  # 5가 3을 덮었다.
    assert state.is_waiting(4)  # 남은 형제는 자기를 덮는 아래 층이 없으므로 대기다.


def test_a_claim_from_a_node_that_is_no_longer_a_child_does_not_count() -> None:
    rows = list(OPEN_CHAIN)
    rows[4] = (4, 1, CONCEPT_ID)  # 4가 다른 자리로 옮겨 갔다.
    state = compute_work_state(_material(nodes=_nodes(rows), claims=[_claim(1, 2, 4)]))
    assert 2 not in state.coverage and state.is_waiting(2)


def test_a_superseded_childs_claim_counts_as_its_successors() -> None:
    nodes = _nodes((*BASE, (8, 2, STRUCTURE_ID)), superseded={3: 8})
    state = compute_work_state(_material(nodes=nodes, claims=[_claim(1, 2, 3)]))
    assert state.coverage[2].claimant_no == 8
    assert not state.is_waiting(3), "a superseded node is not waiting"


def test_a_claim_on_a_superseded_parent_follows_to_its_successor() -> None:
    rows = [row for row in BASE if row[0] not in (3, 4)]
    rows += [(9, 1, CONCEPT_ID), (3, 9, STRUCTURE_ID), (4, 9, STRUCTURE_ID)]
    nodes = _nodes(rows, superseded={2: 9})
    state = compute_work_state(_material(nodes=nodes, claims=[_claim(1, 2, 3)]))
    assert state.coverage[9].claimant_no == 3
    assert not state.is_waiting(9)


# ------------------------------------------------------------------ 대기·끝남


def test_a_disposed_node_and_everything_under_it_are_not_waiting_and_it_is_done() -> None:
    state = compute_work_state(_material(nodes=_nodes(OPEN_CHAIN), dispositions=[_legacy(1, 3)]))
    assert state.waiting_nos == {2, 4}
    assert state.is_done(3) and state.is_done(6)
    assert not state.is_done(2), "4 still waits under 2"


def test_done_means_nothing_waits_at_or_below_it() -> None:
    claims = [_claim(1, 2, 3), _claim(2, 3, 5), _claim(3, 5, 6), _claim(4, 6, 7)]
    state = compute_work_state(_material(claims=claims))
    assert state.waiting_nos == {4}
    assert state.is_done(3) and state.is_done(5) and state.is_done(6)
    assert not state.is_done(2) and not state.is_done(1)
    assert state.waiting_under(1) == (4,)


def test_a_generation_taken_over_is_legacy_and_is_walked_only_when_named() -> None:
    rows = (*OPEN_CHAIN, (10, 0, GENERATION_ID), (11, 10, CONCEPT_ID))
    takeover = WorkDisposition(1, 1, WORK_DISPOSITION_TAKEOVER, None, 10, 1.0)
    material = _material(nodes=_nodes(rows), dispositions=[takeover])
    assert active_generation_nos(material) == (10,)
    assert compute_work_state(material).waiting_nos == {11}
    legacy = compute_work_state(material, scope_generation_nos=[1])
    assert legacy.waiting_nos == {2, 3, 4, 5, 6}, "a generation's takeover does not dispose what is under it"


# ------------------------------------------------------------------ 막힘


def test_a_deferral_on_an_ancestor_blocks_the_waiting_node_until_the_first_is_done() -> None:
    state = compute_work_state(_material(deferrals=[_defer(1, 3, 4)]))
    assert state.blockers_of(6) == (4,)
    assert state.is_blocked(6) and state.is_blocked(3)
    assert not state.is_blocked(4)
    done = compute_work_state(_material(deferrals=[_defer(1, 3, 4)], dispositions=[_legacy(2, 4)]))
    assert not done.is_blocked(6), "a disposed first is done"


def test_removing_a_deferral_unblocks_and_a_superseded_end_follows_its_successor() -> None:
    removed = compute_work_state(_material(deferrals=[_defer(1, 3, 4), _defer(2, 3, 4, DEFERRAL_REMOVE)]))
    assert removed.deferral_edges == frozenset() and not removed.is_blocked(6)
    nodes = _nodes((*BASE, (8, 2, STRUCTURE_ID)), superseded={4: 8})
    followed = compute_work_state(_material(nodes=nodes, deferrals=[_defer(1, 3, 4)]))
    assert followed.deferral_edges == {(3, 8)}


def test_the_cycle_path_runs_from_first_back_to_waiting() -> None:
    edges = {(10, 11), (11, 12)}
    assert deferral_cycle_path(edges, 12, 10, _nodes()) == (10, 11, 12)
    assert deferral_cycle_path(edges, 10, 12, _nodes()) is None
    assert deferral_cycle_path(edges, 5, 5, _nodes()) == (5,)


def test_a_cycle_through_the_tree_is_a_cycle() -> None:
    # 순환의 두 꼴: first가 waiting의 후손·조상이다.
    assert deferral_cycle_path(set(), 2, 4, _nodes()) == (4, 2)
    assert deferral_cycle_path(set(), 5, 3, _nodes()) == (3, 5)
    # 간선과 트리가 섞인 순환: 4는 6(5 아래)을 기다리고, 5가 4를 기다리려 한다.
    assert deferral_cycle_path({(4, 6)}, 5, 4, _nodes()) == (4, 6, 5)
    # 이어지지 않은 두 subtree 사이는 순환이 아니다.
    assert deferral_cycle_path(set(), 5, 4, _nodes()) is None
    assert deferral_cycle_path({(4, 7)}, 7, 4, _nodes()) == (4, 7)


# ------------------------------------------------------------------ 우선순위·차례


def test_priority_is_the_last_event_on_the_node_or_its_nearest_ancestor() -> None:
    state = compute_work_state(
        _material(priorities=[_priority(1, 2, PRIORITY_LATER), _priority(2, 3, PRIORITY_NOW), _priority(3, 2, PRIORITY_NORMAL)])
    )
    assert state.priority_of(6) == PRIORITY_NOW
    assert state.priority_of(4) == PRIORITY_NORMAL
    assert compute_work_state(_material()).priority_of(4) == PRIORITY_NORMAL


def test_the_order_is_priority_then_how_many_it_unblocks_then_number() -> None:
    state = compute_work_state(_material(nodes=_nodes(OPEN_CHAIN), deferrals=[_defer(1, 3, 4)]))
    # 3과 그 아래 5·6은 4를 기다린다. 4는 그 셋을 풀어 주므로 2보다 앞선다.
    assert state.order() == (4, 2)
    assert state.unblocked_count_of(4) == 3
    free = compute_work_state(_material(nodes=_nodes(OPEN_CHAIN), priorities=[_priority(1, 6, PRIORITY_LATER), _priority(2, 5, PRIORITY_NOW)],
                                        deferrals=[_defer(1, 4, 3)]))
    # 5와 그 아래 6은 now를 물려받는다(6 자신은 later). 3은 4를 풀어 준다.
    assert free.order() == (5, 3, 2, 6)


def test_next_targets_put_tree_distance_right_after_priority() -> None:
    rows = (*OPEN_CHAIN, (12, 1, CONCEPT_ID), (13, 12, STRUCTURE_ID))
    state = compute_work_state(_material(nodes=_nodes(rows)))
    assert tree_distance(6, 4, state.material.nodes) == 4
    assert tree_distance(6, 5, state.material.nodes) == 1
    targets = state.next_targets(6)
    assert targets[:3] == (6, 5, 3)
    assert targets.index(13) > targets.index(4)
