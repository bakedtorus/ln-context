"""The skill's changing-records.md carries the supersession order of the design (it took over HOW_TO_USE 2.3).

The reconsideration steps end the analysis chain in the integration that proves why the node changes, or in a
reflection; an integration grounds the replacement only under the old node; the branch that holds the reason stays
under the old node and its integration is the reviewer's open work. Without a test reading those paragraphs the text
could drift back to the old order (a reflection as the only reason, the whole chain moving to the successor) and
nothing would catch it.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOPIC = ROOT / "src/lncontext/skills/software-design/ln-context-plugin/references/changing-records.md"


def _section_2_3() -> str:
    return TOPIC.read_text(encoding="utf-8")


def _paragraph(section: str, prefix: str) -> str:
    return next(p for p in section.split("\n\n") if p.startswith(prefix))


def test_the_reason_may_be_the_integration_just_before_the_reflection() -> None:
    reason = _paragraph(_section_2_3(), "The reason is itself a node")
    assert "a `reflection`, or the `integration` just before it" in reason


def test_the_reconsideration_steps_end_in_the_integration_under_the_old_node() -> None:
    section = _section_2_3()
    steps = _paragraph(section, "1. Write the analysis down the old node's own chain")
    assert "under the child that is the cause" in steps
    assert "ending in the `integration` that proves why it changes" in steps
    assert "supersede the old node with it (`supersede_node_by_newer_leaf`), giving that node as the reason" in steps
    kept = _paragraph(section, "The old node then leaves search.")
    assert "`reason_not_under_target`" in kept
    assert "The branch that holds the reason stays under the old node" in kept
    assert "`kept_child_no`" in kept
    assert "open work for the reviewer" in kept
    assert "closes neither the old node nor the new one" in kept
    assert "`node_state.grounds_of`" in kept


def test_the_supersession_paragraph_names_both_reasons_and_the_kept_branch() -> None:
    section = _section_2_3()
    assert "a `reflection`, or the `integration` just before it" in section
    assert "| still hold under the new text (a rewording, a tightened specification) | supersede |" in section


def test_the_commit_doors_name_an_integration_as_a_replacement_reason_too() -> None:
    """확정 문의 생성물·입력 꼴과 replacement_not_retired의 expected는 integration 근거도 말한다."""
    from lncontext.interface_text import text as catalog_text

    generated = (ROOT / "src/lncontext/interface_text.py").read_text(encoding="utf-8")
    shapes = (ROOT / "src/lncontextservice/surface/write_shapes.py").read_text(encoding="utf-8")
    replacement = (ROOT / "src/lncontext/body/declared_replacement.py").read_text(encoding="utf-8")
    for text in (generated, shapes, replacement):
        assert "the reflection on which" not in text
        assert "a reflection grounding" not in text
    assert "an integration among the replaced node's descendants or a reflection anywhere" in replacement
    assert "on that integration or reflection" in generated
    assert "an integration among its descendants or a reflection anywhere that says why it is replaced" in (
        catalog_text("refusal_case.replacement_not_retired")
    )
