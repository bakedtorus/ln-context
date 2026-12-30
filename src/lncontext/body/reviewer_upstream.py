"""reviewer_upstream — the one-step upstream a reviewer's draft is shown.

A reviewer sometimes writes a review without calling ``get_upstream_report``. So when a reflection draft opens, its
confrontation carries the upstream of the node under review (the draft's parent), in the one-step range of
:func:`~lncontext.body.upstream_selection.select_upstream`:

* ``axis`` — the design nodes of the reviewed node's parent axis, nearest first; the answer carries their bodies;
* ``cited`` — the designs the reviewed node or its axis cites directly (and a superseded one's successor), in the
  selection's order; the answer carries them as a node index and a summary line;
* ``concepts`` — the numbers of both at the store's first work stage (the concept stage): the reviewer answers, at
  commit, whether the review fits each of them (``decision_fit_by_no``).

The reviewed node itself is not an entry here — the draft is written under it and reads it already.

Module boundary: the selection leaf and the material the caller read; no store, no surface.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import FrozenSet, Optional, Tuple

from lncontext.body.upstream_selection import VIA_PARENT, UpstreamMaterial, select_upstream

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ReviewerUpstream:
    axis: Tuple[int, ...]
    cited: Tuple[int, ...]
    concepts: FrozenSet[int]

    def numbers(self) -> Tuple[int, ...]:
        return self.axis + self.cited


def reviewer_upstream(
    reviewed_no: int, material: UpstreamMaterial, concept_stage: Optional[str]
) -> Optional[ReviewerUpstream]:
    """The upstream of *reviewed_no* for a reviewer's draft — ``None`` when it stands off the work axis."""
    if material.stage_of(reviewed_no) not in material.work_stages:
        logger.debug("reviewer upstream — node %d is off the work axis; no upstream is shown", reviewed_no)
        return None
    entries = select_upstream(reviewed_no, material)[1:]
    axis = tuple(entry.node_no for entry in entries
                 if not entry.deleted_flag and any(path.via == VIA_PARENT for path in entry.paths))
    cited = tuple(entry.node_no for entry in entries if entry.node_no not in axis and not entry.deleted_flag)
    concepts = frozenset(number for number in axis + cited
                         if concept_stage is not None and material.stage_of(number) == concept_stage)
    logger.debug("reviewer upstream — node %d · axis %d · cited %d · concepts %d",
                 reviewed_no, len(axis), len(cited), len(concepts))
    return ReviewerUpstream(axis=axis, cited=cited, concepts=concepts)


__all__ = ["ReviewerUpstream", "reviewer_upstream"]
