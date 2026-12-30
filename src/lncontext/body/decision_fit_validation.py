"""decision_fit_validation — a reviewer's commit answers, for each upstream concept shown, whether the review fits it.

The user decided: reviewers sometimes write a review without reading the upstream, so a reflection draft's
confrontation carries the reviewed node's one-step upstream, and the commit is accepted only when the reviewer has
answered, for every concept that confrontation carried, whether this review fits that concept (``fits``) or departs
from it (``departs``). The behaviour is the design:

* a carried concept without an answer — ``decision_fit_unanswered`` (expected: the unanswered numbers);
* an answer for a number the draft did not carry as an upstream concept — ``decision_fit_unshown``;
* a verdict commit with ``departs`` — ``decision_fit_departs``: a review that departs from a concept closes nothing.

All three are FIX_ARGUMENT on ``decision_fit_by_no``; the value vocabulary (``fits``/``departs``) is checked by the
argument's declaration before this runs. Module boundary: a pure function of what it is given.
"""

from __future__ import annotations

import logging
from typing import AbstractSet, List, Mapping, Tuple

from lncontext.body.refusal import Refusal
from lncontext.body.write_checks import fix_argument
from lncontext.interface_text import (
    DECISION_FIT_DEPARTS,
    DECISION_FIT_FITS,
    REASON_DECISION_FIT_DEPARTS,
    REASON_DECISION_FIT_UNANSWERED,
    REASON_DECISION_FIT_UNSHOWN,
)

logger = logging.getLogger(__name__)

DECISION_FIT_ARGUMENT = "decision_fit_by_no"


def decision_fit_refusals(
    shown: AbstractSet[int], answers: Mapping[int, str], is_verdict: bool, draft_no: int
) -> Tuple[Refusal, ...]:
    """The refusals of one commit's concept-fit answers — empty when they are complete and consistent."""
    refusals: List[Refusal] = []
    unshown = sorted(number for number in answers if number not in shown)
    if unshown:
        refusals.append(fix_argument(
            "decision_fit_unshown", DECISION_FIT_ARGUMENT, reason_tag=REASON_DECISION_FIT_UNSHOWN,
            expected=sorted(shown), actual=unshown,
        ))
    unanswered = sorted(number for number in shown if number not in answers)
    if unanswered:
        logger.warning(
            "commit refused — draft %d leaves %d upstream concept(s) without a fit answer: %s",
            draft_no, len(unanswered), unanswered,
        )
        refusals.append(fix_argument(
            "decision_fit_unanswered", DECISION_FIT_ARGUMENT, reason_tag=REASON_DECISION_FIT_UNANSWERED,
            expected=unanswered, actual=sorted(answers),
        ))
    departing = sorted(number for number, word in answers.items() if word == DECISION_FIT_DEPARTS)
    if is_verdict and departing:
        refusals.append(fix_argument(
            "decision_fit_departs", DECISION_FIT_ARGUMENT, reason_tag=REASON_DECISION_FIT_DEPARTS,
            expected=[DECISION_FIT_FITS], actual=departing,
        ))
    return tuple(refusals)


__all__ = ["DECISION_FIT_ARGUMENT", "decision_fit_refusals"]
