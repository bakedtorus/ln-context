"""The design on the texts a designer reads: every design node states what it covers, its scope and its finishing condition.

The design decided that structural and behavioural limits are different things, so each stage states its own.
The design places the rule on three surfaces: the SKILL.md Designer item (warm-up manual, Hermes variant and MCP
instructions), the structure and behaviour specifications of HOW_TO_USE, and the stage prose of the tool descriptions.
"""

from __future__ import annotations

from pathlib import Path

from stage_definition_stage import in_names

from lncontext.body.product_stages import product_process_definition
from lncontextservice.plugin_skill import role_guidance
from lncontextservice.surface.process_narration import ProcessNarration

MANUAL = Path(__file__).resolve().parents[2] / "src/lncontext/skills/software-design/ln-context-plugin/references/writing-nodes.md"


def _flat(value: str) -> str:
    return " ".join(value.split())


def _stage_section(stage: str) -> str:
    """The stage's bullet in writing-nodes.md, which took over HOW_TO_USE 3.3."""
    [line] = [one for one in MANUAL.read_text(encoding="utf-8").splitlines() if one.startswith(f"- **`{stage}`** — ")]
    return _flat(line)


def test_skill_designer_item_requires_scope_and_finishing_condition_per_stage() -> None:
    for manual in (in_names(role_guidance()),):
        designer = _flat(manual.split("**Designer**", 1)[1].split("**Implementer and tester**", 1)[0])
        assert (
            "Every design node states, finite and checkable, what it covers, its scope and the condition that finishes it"
            in designer
        )
        assert "a `structure` its parts and relations, what it holds and leaves out, and the check that its invariants hold" in designer
        assert (
            "a `behaviour` its operation, the conditions and inputs it handles and what it does not, "
            "and the check that each branch and refusal acts as written"
        ) in designer
        assert "tests or condition" not in designer


def test_how_to_use_structure_and_behaviour_each_carry_their_own_scope_and_finishing_condition() -> None:
    structure = _stage_section("structure")
    behaviour = _stage_section("behaviour")
    assert "its scope (what it holds and leaves out) and its finishing condition (the check that the invariants hold)" in structure
    assert "its scope and finishing condition" in behaviour
    assert "every condition and refusal and what it returns" in behaviour


def test_tool_stage_prose_gives_each_design_stage_its_scope_and_finishing_condition() -> None:
    prose = _flat(ProcessNarration(product_process_definition()).default_prose())
    assert "States its structural scope (what it holds and leaves out) and the condition that finishes it" in prose
    assert "States its behavioural scope (the conditions and inputs it handles, what it does not do)" in prose
    assert "the check that each branch and refusal acts as written" in prose


# ------------------------------------------------------------------ density and size


def test_tool_stage_prose_says_how_wide_and_how_detailed_each_design_stage_is() -> None:
    prose = _flat(ProcessNarration(product_process_definition()).default_prose())
    structure = prose.split('- "structure"', 1)[1].split('- "behaviour"', 1)[0]
    behaviour = prose.split('- "behaviour"', 1)[1].split('- "implementation"', 1)[0]
    # 그 뒤에는 이단설계의 문장이 이어진다.
    assert structure.strip().endswith(
        'Describes the parts within its concept, small enough that each "behaviour" under it takes one operation.'
        " It defines parts, boundaries, invariants and prohibitions, not procedure.")
    sized = "Takes one operation, in enough detail that the implementer has nothing to interpret; a wider one is divided."
    connected = 'It specifies how the parts of its "structure" connect:'
    assert sized in behaviour and behaviour.index(sized) < behaviour.index(connected)


def test_tool_stage_prose_gives_behaviour_the_connections_and_reflection_the_consistency_audit() -> None:
    """create_draft 의 stage 설명이 이단설계와 정합성 감사를 싣는다."""
    prose = _flat(ProcessNarration(product_process_definition()).default_prose())
    behaviour = prose.split('- "behaviour"', 1)[1].split('- "implementation"', 1)[0]
    reflection = prose.split('- "reflection"', 1)[1]
    for part in ("the state transitions", "who enters and who clears each state or lock it introduces and the command that clears it",
                 "how it crosses the existing commands", "the failure and recovery paths",
                 'It does not restate the "structure" items in compressed form', "divided by command or crossing, not compressed"):
        assert part in behaviour, part
    for part in ("audits the design consistency of the states, locks and contracts introduced", "reachable exits",
                 "a clearing path a real call takes", "named actors", "no deadlock with an existing command",
                 'a defect found there is a "reflection" without a verdict even when everything listed was built'):
        assert part in reflection, part


def test_the_behaviour_rule_is_written_so_that_nothing_is_left_to_interpret() -> None:
    behaviour = _stage_section("behaviour")
    assert ("one operation written out so the implementer has nothing to interpret: what it acts on, the names and texts a "
            "caller sees, the values, the order, every condition and refusal and what it returns, what stays as it is") in behaviour
    assert "A sentence that can be built two ways is not finished." in behaviour


def test_the_structure_rule_divides_until_each_behaviour_takes_one_part() -> None:
    assert "One that would hold more than eight behaviours is too wide: divide it." in _stage_section("structure")


def test_the_topic_file_says_when_a_body_is_shortened_and_that_a_designer_does_not() -> None:
    """The general rule of the design and the designer's of the design stand in one bullet, so neither reads as the other."""
    [bullet] = [_flat(one) for one in MANUAL.read_text(encoding="utf-8").splitlines() if one.startswith("- **A body over the limit**")]
    assert "ask whether the summary covers every sentence. If yes, shorten" in bullet
    assert "When unsure, split: splitting throws nothing away and shortening does." in bullet
    assert bullet.endswith("so a designer does not shorten a design: each item becomes a node of its own.")


def test_the_number_the_manual_names_is_the_cap_there_is() -> None:
    from lncontext.body.child_cap import SAME_STAGE_CHILDREN_MAX
    from lncontext.body.write_thresholds import BODY_MAX_CHARS_DEFAULT

    assert (SAME_STAGE_CHILDREN_MAX, BODY_MAX_CHARS_DEFAULT) == (8, 900)
