"""main_work_chain — the main work chain of a session: the one choice the handover text and the warm supply share.

* **The written nodes come from the revision column.** The revisions whose ``caller_key`` is one of the session keys,
  or one of them followed by the subagent joint, in birth order
  (:meth:`~lncontext.body.item_store.ItemStore.revisions_of_sessions`) — the same answer on the store and on a copy.
  A node stands at the place of its last write; a retired or withdrawn node is left out and counted.
* **The main concept** = the nearest concept of each of the last :data:`RECENT_WINDOW` written nodes, the one with
  the most; a tie goes to the one written later. A node with no concept above it (a storehouse branch, a generation)
  is never the main concept.
* **The chain** runs from the generation to its end: of the nodes under the main concept, the open leaf written last,
  else the node written last.
* :meth:`MainWorkChain.tool_node_nos` names the nodes to pass to ``get_work_chain_omitting_bodies_in_context``: the
  tool gives the designs above them, so one call gives the chain.

Module boundary: a body read context and explicit keys in, a value out; it knows nothing of a hook or of a text. A store that cannot be read raises.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.stage_work import StageWork
from lncontextservice.caller_names import AGENT_KEY_INFIX

logger = logging.getLogger(__name__)

# How many of the last writes choose the main concept — provisional, the design's use is to measure it again.
RECENT_WINDOW = 30


def session_part(caller_key: str) -> str:
    """The session part of a caller key — before the first ``/agent:`` (the rule of)."""
    return caller_key.split(AGENT_KEY_INFIX, 1)[0]


@dataclass(frozen=True)
class MainWorkChain:
    """The session's written nodes and the chain chosen from them.

    ``written_nos`` empty: the session wrote nothing in the store. ``main_concept_no`` None with nodes written: none of
    the last ``window_count`` stands under a concept. ``other_nos`` are the nodes of that window under another concept
    or under none, in the order written.
    """

    written_nos: Tuple[int, ...]
    dropped_count: int
    concept_counts: Dict[int, int] = field(default_factory=dict)
    main_concept_no: Optional[int] = None
    chain_nos: Tuple[int, ...] = ()
    last_written_at: Optional[float] = None
    window_count: int = 0
    other_nos: Tuple[int, ...] = ()
    design_stage_tags: Tuple[str, ...] = ()
    stage_tags: Tuple[Optional[str], ...] = ()

    @property
    def chain_end_no(self) -> Optional[int]:
        return self.chain_nos[-1] if self.chain_nos else None

    def tool_node_nos(self) -> Tuple[int, ...]:
        """The node_nos for ``get_work_chain_omitting_bodies_in_context``: from the first node of the chain off the
        design stages to its end; the end alone when every node is a design; nothing without a chain."""
        designs = set(self.design_stage_tags)
        below_a_design = False  # the generation above the designs is not the first node off them
        for index, stage in enumerate(self.stage_tags):
            if stage in designs:
                below_a_design = True
            elif below_a_design:
                return self.chain_nos[index:]
        return self.chain_nos[-1:]


def choose_main_work_chain(ctx: BodyContext, session_keys: Sequence[str]) -> MainWorkChain:
    """The main work chain of the sessions *session_keys* (oldest first) — reads only."""
    keys = tuple(dict.fromkeys(session_part(key) for key in session_keys if key))
    if not keys:
        raise ValueError("choosing a main work chain needs at least one session key")
    written, written_at, dropped = _written(ctx, keys)
    if not written:
        logger.info("main work chain — no node written by %s why=main_chain_no_writes", ", ".join(keys))
        return MainWorkChain((), dropped)
    window = written[-RECENT_WINDOW:]
    concept_of = {no: _nearest_concept(ctx, no) for no in window}
    counts = Counter(concept for concept in concept_of.values() if concept is not None)
    if not counts:
        logger.info("main work chain — none of the last %d writes stands under a concept why=main_chain_no_concept",
                    len(window))
        return MainWorkChain(tuple(written), dropped, window_count=len(window), other_nos=tuple(window))
    last_index = {concept: max(i for i, no in enumerate(window) if concept_of[no] == concept) for concept in counts}
    main = max(counts, key=lambda concept: (counts[concept], last_index[concept]))
    under_main = [no for no in window if concept_of[no] == main]
    end = _chain_end(ctx, under_main)
    chain = _path(ctx, end)
    projection = ctx.projection()
    chosen = MainWorkChain(
        tuple(written), dropped, dict(counts), main, chain, written_at[under_main[-1]], len(window),
        tuple(no for no in window if concept_of[no] != main),
        tuple(StageWork(ctx.process_definition()).design_stages()),
        tuple(projection.stage_tag_of(no) for no in chain),
    )
    logger.info("main work chain — concept %d (%d of %d) ends at %d, %d nodes, tool node_nos %s "
                "why=main_chain_chosen", main, counts[main], len(window), end, len(chain),
                list(chosen.tool_node_nos()))
    return chosen


def _written(ctx: BodyContext, keys: Sequence[str]) -> Tuple[List[int], Dict[int, float], int]:
    """The current node numbers in the order written (each at its last write), when each was last written, and how
    many were left out."""
    order: Dict[int, float] = {}
    for revision in ctx.items().revisions_of_sessions(keys, AGENT_KEY_INFIX):
        order.pop(revision.item_no, None)
        order[revision.item_no] = revision.captured_at
    projection = ctx.projection()
    kept = [no for no in order if projection.current_of(no) is not None and not projection.is_withdrawn(no)]
    return kept, order, len(order) - len(kept)


def _nearest_concept(ctx: BodyContext, item_no: int) -> Optional[int]:
    concepts = set(ctx.process_definition().concept_tags())
    projection = ctx.projection()
    for no in (item_no, *projection.ancestors(item_no)):
        if projection.stage_tag_of(no) in concepts:
            return no
    return None


def _chain_end(ctx: BodyContext, under_main: Sequence[int]) -> int:
    rows = ctx.tree_state().rows_of(list(under_main))
    for no in reversed(under_main):
        row = rows.get(no)
        if row is not None and row.is_open_leaf:
            return no
    return under_main[-1]


def _path(ctx: BodyContext, end: int) -> Tuple[int, ...]:
    ancestors = [no for no in ctx.projection().ancestors(end) if no != ROOT_ITEM_NO]
    return (*reversed(ancestors), end)


__all__ = ["MainWorkChain", "RECENT_WINDOW", "choose_main_work_chain", "session_part"]
