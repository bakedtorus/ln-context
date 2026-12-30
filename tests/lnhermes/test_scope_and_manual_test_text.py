"""The manuals say what a review checks, what a reviewer reports, and where a person's test result goes.

The design (the review checks only the tests a design names; the designer recommends a proof strength), the design (a
light review still reports what was widened or plainly not what the decision asked for) and the design (a person's
manual test is an integration under what was tested).
"""

from __future__ import annotations

from pathlib import Path

from lncontextservice.plugin_skill import role_guidance

REPOSITORY = Path(__file__).resolve().parents[2]
SKILL = REPOSITORY / "src" / "lncontext" / "skills" / "software-design" / "ln-context-plugin" / "SKILL.md"


def _flat(text: str) -> str:
    return " ".join(text.split())


def _section(text: str, head: str, next_head: str) -> str:
    return text.split(head, 1)[1].split(next_head, 1)[0]


def _writing_nodes() -> str:
    """HOW_TO_USE is gone; what it said of a person's test moved to the skill's writing-nodes.md."""
    return _flat((REPOSITORY / "src/lncontext/skills/software-design/ln-context-plugin/references/writing-nodes.md").read_text(encoding="utf-8"))


def test_the_skill_reviewer_checks_only_named_tests_and_reports_widening_on_both_supplies() -> None:
    """Asked of the common skill and the Hermes warm-up manual."""
    for text in (_flat(role_guidance()),):
        reviewer = _section(text, "**Reviewer**", "**Designer**")
        assert "A test no design names is not a review target" in reviewer
        assert "the only test requirement" in reviewer
        assert "A missing test never sends work back to design" not in reviewer
        assert "a passing unit test per decision" not in reviewer
        assert "widened" in reviewer and "plainly not what the decision asked for" in reviewer
        assert "potential_problem" not in reviewer
        assert "Within the concept you may add a test and use its result" in reviewer


def test_the_reviewer_finds_problems_and_the_designer_sets_their_priority() -> None:
    """every problem is an open reflection with its decision relevance; the
    reviewer does not judge when it is handled, the designer sets the priority and the person defers a missing decision."""
    text = _flat(role_guidance())
    reviewer = _section(text, "**Reviewer**", "**Designer**")
    designer = _section(text, "**Designer**", "**Implementer")
    assert "Every problem you find, inside the concept or beyond it, is a reflection without a verdict" in reviewer
    assert "`decision_relevance_tag`" in reviewer and "Do not judge whether it waits or comes first" in reviewer
    assert "set its priority on it with `set_node_priority`" in designer
    assert "Deferring a `decision_unmet` one is the person's: ask." in designer
    assert "Cite the tests the reviewer added within the concept." in designer
    skill = _flat(SKILL.read_text(encoding="utf-8"))
    assert "potential_problem" not in skill and "potential_problem" not in text
    assert "potential_problem" not in _writing_nodes()


def test_the_skill_designer_recommends_a_proof_strength() -> None:
    for text in (_flat(role_guidance()),):
        designer = _section(text, "**Designer**", "**Implementer")
        assert "recommends the proof strength it needs, such as specified tests" in designer


def test_the_topic_file_puts_a_persons_manual_test_under_what_was_tested() -> None:
    said = _writing_nodes()
    assert "**A person's test result goes under what was tested**" in said
    assert "the person who tried it is the `author_text`" in said
    assert "cite that manual-test `integration` in `cited_nos`" in said
