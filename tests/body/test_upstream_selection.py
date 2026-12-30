"""The upstream selection, on material given as plain tables (first finishing condition).

* the parent axis up to the generation gives the three design stages; work nodes between are gone through, not kept;
* citations of the designated node and its parent axis go one step: a cited design stands but its own parent axis and
  citations are not followed, unless a parent axis reaches it too;
* a citation cycle and a ground two nodes share stand once, with every path that reached them;
* a citation outside the three stages is named in cited_outside_scope_nos, not followed;
* a superseded ground names its successor, which stands as an entry and is not followed;
* a deleted ground is marked and not followed;
* the order is (depth, stage, number), and a designated node off the work axis is refused.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import pytest

from lncontext.body.product_stage_ids import (
    BEHAVIOUR_ID,
    CONCEPT_ID,
    GENERATION_ID,
    IDEA_ID,
    IMPLEMENTATION_ID,
    INTEGRATION_ID,
    REFLECTION_ID,
    STRUCTURE_ID,
)
from lncontext.body.upstream_selection import (
    VIA_CITATION,
    VIA_DESIGNATED,
    VIA_PARENT,
    VIA_SUCCESSOR,
    NotOnWorkAxis,
    SelectionPath,
    UpstreamMaterial,
    select_upstream,
)

C, S, B, IMPL, T, R, G, IDEA = (CONCEPT_ID, STRUCTURE_ID, BEHAVIOUR_ID, IMPLEMENTATION_ID, INTEGRATION_ID, REFLECTION_ID,
                             GENERATION_ID, IDEA_ID)


WORK = (C, S, B, IMPL, T, R)
DESIGN = (C, S, B)


def material(nodes: Dict[int, Tuple[str, int]], citations: Optional[Dict[int, Sequence[Tuple[int, int]]]] = None,
             successors: Optional[Dict[int, int]] = None, deleted: Sequence[int] = (),
             work: Tuple[str, ...] = WORK, design: Tuple[str, ...] = DESIGN) -> UpstreamMaterial:
    """*nodes*: number -> (stage, parent); *work*·*design* — the store's stage axis (default chain unless given)."""
    cited = citations or {}
    after = successors or {}
    return UpstreamMaterial(
        parent_of=lambda number: nodes[number][1] if number in nodes else None,
        stage_of=lambda number: nodes[number][0] if number in nodes else None,
        citations_of=lambda number: tuple(cited.get(number, ())),
        successor_of=after.get,
        is_deleted=lambda number: number in deleted,
        work_stages=work,
        design_stages=design,
    )


def numbers(entries: Sequence) -> List[int]:
    return [entry.node_no for entry in entries]


# 1 generation; 2 concept; 3 structure; 4 behaviour; 5 implementation; 6 integration; 7 reflection.
LADDER = {1: (G, 0), 2: (C, 1), 3: (S, 2), 4: (B, 3), 5: (IMPL, 4), 6: (T, 5), 7: (R, 6)}


def test_the_parent_axis_gives_the_three_design_stages_and_goes_through_the_work_nodes() -> None:
    entries = select_upstream(7, material(LADDER))
    assert numbers(entries) == [7, 4, 3, 2]
    assert entries[0].paths == [SelectionPath(VIA_DESIGNATED, None)]
    assert entries[1].paths == [SelectionPath(VIA_PARENT, 5)]  # reached from the implementation, which is not kept
    assert [entry.depth for entry in entries] == [0, 3, 4, 5]


def test_citations_go_one_step_and_a_cited_design_is_not_expanded() -> None:
    nodes = {**LADDER, 10: (C, 1), 11: (S, 10), 12: (B, 11), 13: (IMPL, 12), 20: (C, 1)}
    # The behaviour cites a structure of another concept; that structure cites a third concept. One step:
    # the cited structure stands, but neither its concept (its parent axis) nor the concept it cites comes in. The
    # implementation's own citations are not followed either (it is only gone through).
    entries = select_upstream(7, material(nodes, {4: [(11, 1)], 11: [(20, 1)], 5: [(12, 1)], 7: [(13, 1)]}))
    assert numbers(entries) == [7, 4, 3, 11, 2]
    eleven = next(entry for entry in entries if entry.node_no == 11)
    assert eleven.paths == [SelectionPath(VIA_CITATION, 4, 1)]
    assert eleven.cited_outside_scope_nos == []  # its citations were not read
    assert 10 not in numbers(entries) and 20 not in numbers(entries) and 12 not in numbers(entries)
    assert entries[0].cited_outside_scope_nos == [13]  # the reflection's citation of an implementation


def test_a_cycle_and_a_shared_ground_stand_once_with_every_path() -> None:
    nodes = {1: (G, 0), 2: (C, 1), 3: (S, 2), 4: (S, 2), 5: (B, 3), 6: (C, 1)}
    entries = select_upstream(5, material(nodes, {5: [(4, 1), (6, 2)], 4: [(3, 1), (6, 1)], 3: [(4, 1), (6, 1)]}))
    assert sorted(numbers(entries)) == [2, 3, 4, 5, 6] and len(entries) == 5
    shared = next(entry for entry in entries if entry.node_no == 6)
    # 5 and its parent axis node 3 both cite 6; 4 is only cited, so its citation of 6 is not read.
    assert shared.paths == [SelectionPath(VIA_CITATION, 5, 2), SelectionPath(VIA_CITATION, 3, 1)]
    assert shared.cited_revision_ordinals() == (1, 2)
    four = next(entry for entry in entries if entry.node_no == 4)
    assert SelectionPath(VIA_CITATION, 5, 1) in four.paths and SelectionPath(VIA_CITATION, 3, 1) in four.paths


def test_a_node_a_citation_reached_first_is_expanded_when_a_parent_axis_reaches_it() -> None:
    nodes = {**LADDER, 20: (C, 1)}
    # The behaviour cites its own concept; the concept is also on its parent axis, so it is expanded and its citation
    # of another concept comes in. Were the concept only cited, that citation would not be read.
    entries = select_upstream(4, material(nodes, {4: [(2, 1)], 2: [(20, 1)]}))
    by_no = {entry.node_no: entry for entry in entries}
    assert 20 in by_no and by_no[20].paths == [SelectionPath(VIA_CITATION, 2, 1)]
    assert SelectionPath(VIA_PARENT, 3) in by_no[2].paths


@pytest.mark.parametrize("cited", [[(3, 1)], []], ids=["cited first", "parent axis first"])
def test_a_superseded_node_of_the_parent_axis_is_expanded_whichever_way_reached_it_first(cited: List[Tuple[int, int]]) -> None:
    """물러난 설계라도 부모 축에 있으면 그 위의 컨셉까지 오른다 — 인용이 먼저 닿았어도 같다."""
    nodes = {**LADDER, 43: (S, 2)}
    entries = select_upstream(7, material(nodes, {7: cited}, successors={3: 43}))
    by_no = {entry.node_no: entry for entry in entries}
    assert by_no[3].paths[0].via == (VIA_CITATION if cited else VIA_PARENT)  # which way came first
    assert 2 in by_no and SelectionPath(VIA_PARENT, 3) in by_no[2].paths
    assert by_no[3].superseded_by_no == 43 and by_no[43].paths == [SelectionPath(VIA_SUCCESSOR, 3)]


def test_a_superseded_node_a_supersession_reached_first_is_expanded_on_the_parent_axis() -> None:
    nodes = {**LADDER, 44: (S, 2), 45: (S, 2)}
    # 44 (cited) was superseded by 3, and 3 itself by 45: the parent axis reaches 3 after the supersession did.
    entries = select_upstream(7, material(nodes, {7: [(44, 1)]}, successors={44: 3, 3: 45}))
    by_no = {entry.node_no: entry for entry in entries}
    assert [path.via for path in by_no[3].paths] == [VIA_SUCCESSOR, VIA_PARENT]
    assert 2 in by_no


def test_a_deleted_node_of_the_parent_axis_is_still_not_expanded() -> None:
    entries = select_upstream(7, material(dict(LADDER), {7: [(3, 1)]}, deleted=[3]))
    by_no = {entry.node_no: entry for entry in entries}
    assert [path.via for path in by_no[3].paths] == [VIA_CITATION, VIA_PARENT]
    assert by_no[3].deleted_flag and 2 not in by_no


def test_a_citation_outside_the_design_stages_is_named_not_followed() -> None:
    nodes = {**LADDER, 30: (IDEA, 1), 31: (R, 6)}
    entries = select_upstream(4, material(nodes, {4: [(30, 1), (31, 1), (2, 1)]}))
    # The concept is cited by the behaviour (depth 1) and above the structure: one entry, both paths, concept first.
    assert numbers(entries) == [4, 2, 3]
    assert entries[0].cited_outside_scope_nos == [30, 31]
    assert entries[1].paths == [SelectionPath(VIA_CITATION, 4, 1), SelectionPath(VIA_PARENT, 3)]


def test_a_superseded_ground_names_its_successor_which_is_not_followed() -> None:
    nodes = {**LADDER, 40: (S, 2), 41: (S, 2), 42: (C, 1)}
    # 40 was superseded by 41; 41 cites 42, which must not come in through the successor.
    entries = select_upstream(4, material(nodes, {4: [(40, 1)], 41: [(42, 1)]}, successors={40: 41}))
    by_no = {entry.node_no: entry for entry in entries}
    assert by_no[40].superseded_by_no == 41
    assert by_no[41].paths == [SelectionPath(VIA_SUCCESSOR, 40)]
    assert 42 not in by_no


def test_a_deleted_ground_is_marked_and_not_followed() -> None:
    nodes = {**LADDER, 50: (S, 51), 51: (C, 1)}
    entries = select_upstream(4, material(nodes, {4: [(50, 1)]}, deleted=[50]))
    by_no = {entry.node_no: entry for entry in entries}
    assert by_no[50].deleted_flag and 51 not in by_no


def test_the_order_is_depth_stage_number_and_the_same_material_gives_the_same_list() -> None:
    nodes = {1: (G, 0), 2: (C, 1), 3: (S, 2), 4: (B, 3), 9: (C, 1), 8: (S, 9), 7: (B, 8)}
    given = material(nodes, {4: [(9, 1), (8, 1), (7, 1)]})
    first = select_upstream(4, given)
    assert [(entry.depth, entry.node_no) for entry in first] == [(0, 4), (1, 9), (1, 3), (1, 8), (1, 7), (2, 2)]
    assert numbers(select_upstream(4, given)) == numbers(first)


@pytest.mark.parametrize("stage", [G, IDEA])
def test_a_designated_node_off_the_work_axis_is_refused(stage: str) -> None:
    with pytest.raises(NotOnWorkAxis) as refused:
        select_upstream(9, material({9: (stage, 0)}))
    assert refused.value.stage_tag == stage


def test_a_domain_whose_stages_are_named_otherwise_selects_the_same_way() -> None:
    """The stage axis is the store's — a 컨셉·구조설계·동작설계 chain gives the same selection."""
    korean = ("컨셉", "구조설계", "동작설계", "구현", "통합", "반성")
    ladder = {1: ("세대", 0), 2: ("컨셉", 1), 3: ("구조설계", 2), 4: ("동작설계", 3), 5: ("구현", 4)}
    entries = select_upstream(4, material(ladder, work=korean, design=korean[:3]))
    assert numbers(entries) == [4, 3, 2]
    with pytest.raises(NotOnWorkAxis) as refused:
        select_upstream(4, material(ladder))  # the default chain's names do not cover this store
    assert refused.value.stage_tag == "동작설계"
    assert refused.value.work_stages == WORK
