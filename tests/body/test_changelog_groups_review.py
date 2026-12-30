"""Where the changelog puts a deleted and a superseded node.

The design names the deletion among its finishing conditions: a deleted or retired node stands as a row, and its place
is read from the parent axis it has now. The report of a group is asked for by a node that can be reported.
"""

from __future__ import annotations

from read_stage import ReadStage
from test_recency_view import _lay_deletion, _supersede
from write_stage import CONCEPT, STRUCTURE

from lncontext.body.changelog_groups import ChangelogGroup


def _group_of(stage: ReadStage, node_no: int) -> ChangelogGroup:
    [found] = [one for one in stage.recency.build(limit=100).groups() if node_no in [row.item_no for row in one.rows]]
    return found


def test_a_deleted_node_stands_under_its_chain_and_is_not_the_node_to_report() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant("구조 베타", STRUCTURE, concept)
    knot = stage.knot_under(design)
    _lay_deletion(stage, design, knot)
    group = _group_of(stage, design)
    assert [head.node_no for head in group.heads] == [concept, design]
    assert [head.gist for head in group.heads] == ["컨셉 알파", "구조 베타"]
    assert group.rows[0].event.verb == "delete"
    assert group.report_no != design


def test_a_superseded_node_stands_under_its_own_chain() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    design = stage.plant("구조 베타", STRUCTURE, concept)
    knot = stage.knot_under(design)
    successor = _supersede(stage, concept, design, knot)
    assert [head.node_no for head in _group_of(stage, design).heads] == [concept, design]
    assert [head.node_no for head in _group_of(stage, successor).heads] == [concept, successor]
