"""Review of the upward-path chain on the texts other agents read.

The chain's own tests pin the SKILL.md items and the role-boundary judgement. Nothing read HOW_TO_USE 2.7 or the
declare_roles EFFECT, which the design also changes, so these pin both: the only path open to every role
is the reproduction integration, the implementer marks it as a problem and returns to work, and the reflection is the
reviewer's.
"""

from __future__ import annotations

from lncontext.interface_text import text



def test_the_role_guidance_opens_only_the_reproduction_and_gives_the_reflection_to_the_reviewer() -> None:
    """HOW_TO_USE 2.7 is gone; the implementer's guidance, which every declaration carries, says it."""
    from lncontextservice.plugin_skill import role_guidance

    implementer = " ".join(role_guidance().split("**Implementer and tester**", 1)[1].split())
    assert "commit its case (a test case or a logical explanation) as an `{integration}` under your work" in implementer or \
        "commit its case (a test case or a logical explanation) as an `integration` under your work" in implementer
    assert "state in it that it is a problem, and return to your work" in implementer
    assert "Write no reflection (the reviewer does)" in implementer


def test_the_writing_set_effect_names_only_the_reproduction_as_the_upward_path() -> None:
    effect = text("tool.declare_roles", roles_lines="-", refused_when="-", role_change_paragraph="-").split("\nEFFECT\n", 1)[1].split("\nRETURNS\n", 1)[0]
    assert "a new reproduction under the stage before it passes for any role" in effect
    assert "reflection without verdict" not in effect
