"""node_states — the states of many nodes in one read of the derived state table.

The draft confrontation's answer names nodes the confrontation itself did not meet: a signpost's numbers, a hit's
``adopted_by_nos``, a parent number. Their node indexes need a state too, and the answer asks for all of them at once
(:meth:`~lncontext.body.tree_state_reading.TreeStateReading.rows_of`), not one query per number.

A number without a row is a deleted node (or one this store never had): it answers ``None`` and its index is the bare
number. Module boundary: the context's state table only; the wire calls :meth:`NodeStates.of`.
"""

from __future__ import annotations

import logging
from typing import Dict, Optional, Sequence

from lncontext.body.body_context import BodyContext
from lncontext.body.tree_status import OPEN, RESOLVED

logger = logging.getLogger(__name__)


class NodeStates:
    """``open``, a close basis, or ``None`` (no row) for each number asked."""

    def __init__(self, ctx: BodyContext) -> None:
        self._table = ctx.tree_state()

    def of(self, numbers: Sequence[int]) -> Dict[int, Optional[str]]:
        if not numbers:
            return {}
        rows = self._table.rows_of(list(numbers))
        states: Dict[int, Optional[str]] = {}
        for number in numbers:
            row = rows.get(number)
            states[number] = None if row is None else (row.close_basis if row.state == RESOLVED else OPEN)
        missing = [number for number in numbers if rows.get(number) is None]
        logger.debug("node states read — asked=%d without_row=%s", len(numbers), missing)
        return states


__all__ = ["NodeStates"]
