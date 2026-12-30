"""The main work chain chooser — the node_nos it names for the chain tool, and its boundary.

* tool_node_nos: a chain that ends below the designs names its nodes from the first one off the designs; a chain that
  ends on a design names its end; no chain names nothing;
* the work chain tool, given those node_nos, gives every node of the chain that stands on the work axis.
"""

from __future__ import annotations


from write_stage import BEHAVIOUR, CONCEPT, IMPLEMENTATION, INTEGRATION, REFLECTION, STOREHOUSE, STRUCTURE, WriteStage

from lncontext.body.stage_work import StageWork
from lncontext.body.work_chain_reading import WorkChainReading
from lncontextservice.hooks.main_work_chain import choose_main_work_chain

ME = "claude:me-1"


def _work_chain(stage: WriteStage, *, through_reflection: bool) -> dict[str, int]:
    nodes = {CONCEPT: stage.plant("컨셉", CONCEPT, caller_key=ME)}
    nodes[STRUCTURE] = stage.plant("구조", STRUCTURE, nodes[CONCEPT], caller_key=ME)
    nodes[BEHAVIOUR] = stage.plant("동작", BEHAVIOUR, nodes[STRUCTURE], caller_key=ME)
    if through_reflection:
        nodes[IMPLEMENTATION] = stage.plant("구현", IMPLEMENTATION, nodes[BEHAVIOUR], caller_key=ME)
        nodes[INTEGRATION] = stage.plant("시험", INTEGRATION, nodes[IMPLEMENTATION], caller_key=ME)
        nodes[REFLECTION] = stage.plant("반성", REFLECTION, nodes[INTEGRATION], caller_key=ME)
    return nodes


def test_a_chain_ending_below_the_designs_names_its_nodes_from_the_first_off_them() -> None:
    stage = WriteStage()
    nodes = _work_chain(stage, through_reflection=True)

    chosen = choose_main_work_chain(stage.ctx, (ME,))

    assert chosen.main_concept_no == nodes[CONCEPT] and chosen.chain_end_no == nodes[REFLECTION]
    assert chosen.tool_node_nos() == (nodes[IMPLEMENTATION], nodes[INTEGRATION], nodes[REFLECTION])


def test_a_chain_ending_on_a_design_names_its_end() -> None:
    stage = WriteStage()
    nodes = _work_chain(stage, through_reflection=False)

    chosen = choose_main_work_chain(stage.ctx, (ME,))

    assert chosen.chain_end_no == nodes[BEHAVIOUR]
    assert chosen.tool_node_nos() == (nodes[BEHAVIOUR],)


def test_no_chain_names_nothing() -> None:
    stage = WriteStage()
    stage.plant("남의 컨셉", CONCEPT, caller_key="claude:someone-else")
    nothing_written = choose_main_work_chain(stage.ctx, (ME,))
    stage.plant("창고의 생각", STOREHOUSE, caller_key=ME)
    outside_a_concept = choose_main_work_chain(stage.ctx, (ME,))

    assert nothing_written.written_nos == () and nothing_written.tool_node_nos() == ()
    assert outside_a_concept.written_nos and outside_a_concept.main_concept_no is None
    assert outside_a_concept.tool_node_nos() == () and outside_a_concept.window_count == 1


def test_the_chain_tool_given_those_node_nos_gives_every_node_of_the_chain_on_the_work_axis() -> None:
    for through_reflection in (True, False):
        stage = WriteStage()
        _work_chain(stage, through_reflection=through_reflection)
        chosen = choose_main_work_chain(stage.ctx, (ME,))
        work = set(StageWork(stage.ctx.process_definition()).work_stages())
        on_the_axis = [no for no, tag in zip(chosen.chain_nos, chosen.stage_tags) if tag in work]

        read = WorkChainReading(stage.ctx).chain(chosen.tool_node_nos())

        assert len(on_the_axis) == len(chosen.chain_nos) - 1  # the generation is not on the work axis
        assert set(on_the_axis) <= {one.node_no for one in read.texts}

