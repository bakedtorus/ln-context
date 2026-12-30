"""decision_relevance_validation — a reviewer's open reflection says how directly its problem bears on a decision.

The user decided: the reviewer only finds problems and ranks each by how directly it bears on the concept; the
designer and the person decide when it is handled, and the closing is computed from the designer's own priority, never
from this answer. The behaviour is the design. On a commit of a draft whose confrontation carried upstream decisions
(``decision_fit_nos``) through a door that leaves the chain open:

* no ``decision_relevance_tag`` — ``relevance_unanswered`` (expected: the vocabulary);
* ``decision_unmet`` or ``within_decision`` without a ``relevance_decision_no`` among those decisions —
  ``relevance_decision_unshown`` (expected: the shown decisions);
* a number with ``outside_decision`` — ``relevance_misplaced`` on ``relevance_decision_no``.

On a draft that carried no upstream decision, a relevance answer is ``relevance_misplaced`` on the tag. The verdict
doors do not declare these arguments, so their declaration refuses them before this runs. All are FIX_ARGUMENT.

Module boundary: a pure function of what it is given; the registration validation calls it.
"""

from __future__ import annotations

import logging
from typing import AbstractSet, List, Optional, Tuple

from lncontext.body.refusal import Refusal
from lncontext.body.write_checks import fix_argument
from lncontext.interface_text import (
    DECISION_RELEVANCE_OUTSIDE,
    DECISION_RELEVANCE_TOKENS,
    REASON_RELEVANCE_DECISION_UNSHOWN,
    REASON_RELEVANCE_MISPLACED,
    REASON_RELEVANCE_UNANSWERED,
)

logger = logging.getLogger(__name__)

RELEVANCE_TAG_ARGUMENT = "decision_relevance_tag"
RELEVANCE_DECISION_ARGUMENT = "relevance_decision_no"


def decision_relevance_refusals(
    shown: AbstractSet[int], tag: Optional[str], decision_no: Optional[int], is_verdict: bool, draft_no: int,
) -> Tuple[Refusal, ...]:
    """The refusals of one commit's relevance answer — empty when it is complete and in place."""
    if is_verdict:
        return ()
    refusals: List[Refusal] = []
    if not shown:
        if tag is not None or decision_no is not None:
            refusals.append(fix_argument(
                "relevance_misplaced", RELEVANCE_TAG_ARGUMENT if tag is not None else RELEVANCE_DECISION_ARGUMENT,
                reason_tag=REASON_RELEVANCE_MISPLACED, expected=[], actual=tag if tag is not None else decision_no,
            ))
        return tuple(refusals)
    if tag is None:
        logger.warning("commit refused — draft %d is an open reflection with no decision relevance", draft_no)
        refusals.append(fix_argument(
            "relevance_unanswered", RELEVANCE_TAG_ARGUMENT, reason_tag=REASON_RELEVANCE_UNANSWERED,
            expected=list(DECISION_RELEVANCE_TOKENS),
        ))
        return tuple(refusals)
    if tag == DECISION_RELEVANCE_OUTSIDE:
        if decision_no is not None:
            refusals.append(fix_argument(
                "relevance_misplaced", RELEVANCE_DECISION_ARGUMENT, reason_tag=REASON_RELEVANCE_MISPLACED,
                expected=[], actual=decision_no,
            ))
        return tuple(refusals)
    if decision_no is None or decision_no not in shown:
        refusals.append(fix_argument(
            "relevance_decision_unshown", RELEVANCE_DECISION_ARGUMENT, reason_tag=REASON_RELEVANCE_DECISION_UNSHOWN,
            expected=sorted(shown), actual=decision_no,
        ))
    return tuple(refusals)


__all__ = ["RELEVANCE_DECISION_ARGUMENT", "RELEVANCE_TAG_ARGUMENT", "decision_relevance_refusals"]
