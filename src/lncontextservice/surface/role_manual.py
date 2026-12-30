"""The items of the role guidance, cut from it as it stands.

The guidance (``references/roles.md``) holds one item per group of the product's work stages. The text is written nowhere
else: each item is the stretch from its heading to the next heading, letter for letter, with the stages it names as
``{concept}`` and the like. :mod:`~lncontextservice.surface.stage_guides` decides which stage reads which item.

Module boundary: a leaf over the skill text.
"""

from __future__ import annotations

from typing import Tuple

from lncontextservice.plugin_skill import PluginSkillError

_SECTION = "# Work by role"
_REVIEWER, _DESIGNER, _IMPLEMENTER = "**Reviewer**", "**Designer**", "**Implementer and tester**"
# The order of the guidance.
ROLE_HEADINGS: Tuple[str, ...] = (_REVIEWER, _DESIGNER, _IMPLEMENTER)


def role_items(manual: str) -> Tuple[str, ...]:
    """The three role items of *manual*, in :data:`ROLE_HEADINGS` order; a guidance of another shape is refused."""
    if not manual.startswith(_SECTION + "\n") or manual.count("\n#") != 0:
        raise PluginSkillError(f"the role guidance must be one {_SECTION!r} section")
    section = manual[len(_SECTION):]
    starts = []
    for heading in ROLE_HEADINGS:
        mark = "\n" + heading
        if section.count(mark) != 1:
            raise PluginSkillError(f"the role guidance must hold the role heading {heading!r} exactly once")
        starts.append(section.index(mark) + 1)
    if starts != sorted(starts):
        raise PluginSkillError("the role guidance's role headings are out of order")
    ends = [*starts[1:], len(section)]
    return tuple(section[start:end].strip() for start, end in zip(starts, ends))


__all__ = ["ROLE_HEADINGS", "role_items"]
