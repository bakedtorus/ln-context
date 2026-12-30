"""prompt_recall_scope — whom the prompt recall answers and which stages it looks in.

The recall is for the session that talks with the person: one that declared no role, or the designer's. An implementer's
or a reviewer's session gets its coordinates from the work it was handed. It looks in the stages that carry decisions,
designs and findings, and leaves out the two stages that record how a design was built.

``release`` is not a stage of the product's first definition, so it has no fixed identifier; a store that has a stage of
that name is searched there too.
"""

from __future__ import annotations

from typing import FrozenSet, Sequence

from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.product_stage_ids import (
    BEHAVIOUR_ID,
    CONCEPT_ID,
    DESIGNER_ID,
    IDEA_ID,
    NOUN_ID,
    POTENTIAL_PROBLEM_ID,
    PROBE_ID,
    REFLECTION_ID,
    STRUCTURE_ID,
)

RECALLED_STAGE_IDS = frozenset({
    CONCEPT_ID, STRUCTURE_ID, BEHAVIOUR_ID, REFLECTION_ID, PROBE_ID, IDEA_ID, POTENTIAL_PROBLEM_ID, NOUN_ID,
})
RECALLED_STAGE_NAMES = frozenset({"release"})


def recalls_for(role_ids: Sequence[str]) -> bool:
    """Whether a session holding *role_ids* is answered: none declared, or the designer's among them."""
    return not role_ids or DESIGNER_ID in role_ids


def recalled_stages(process: ProcessDefinition) -> FrozenSet[str]:
    """The stages of *process* the recall looks in; one this store does not have is left out."""
    return frozenset(
        tag for tag, name in process.names().items() if tag in RECALLED_STAGE_IDS or name in RECALLED_STAGE_NAMES)


__all__ = ["RECALLED_STAGE_IDS", "RECALLED_STAGE_NAMES", "recalled_stages", "recalls_for"]
