"""work_chain_reading — the chain of some work nodes: their upstream designs and themselves, each text once.


For each node the selection is the reviewer's — :func:`~lncontext.body.upstream_selection.select_upstream`: the design
nodes of its current parent axis and, one step, what it and its axis cite — with the node itself. The selections are put
together by (number, revision): one node that several share stands once. The order is the store's: by stage in the
order of the chain (the decisions first), within a stage by number, an older cited revision before the standing one;
the nodes asked for stand last, in the order given, so the text of a node that closes a chain comes after the texts it
stands on.

Reads only, in one transaction; nothing of a lifetime ledger, nothing of a door.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from typing import Dict, List, Optional, Sequence, Set, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.item_revision import ItemRevision
from lncontext.body.read_rejection import ReadRejection
from lncontext.body.upstream_reading import UpstreamReading
from lncontext.body.upstream_selection import (
    NotOnWorkAxis,
    UpstreamEntry,
    UpstreamMaterial,
    parent_axis,
    select_upstream,
)
from lncontext.body.write_checks import fix_argument
from lncontext.interface_text import (
    REASON_NODE_NOT_CURRENT,
    REASON_NOT_WORK_STAGE,
    TOOL_GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT,
)

logger = logging.getLogger(__name__)

NODES_ARGUMENT = "node_nos"


@dataclass(frozen=True)
class ChainText:
    """One (node, revision) of the chain with its whole text."""

    node_no: int
    revision_ordinal: int
    stage_tag: str
    summary_text: str
    body_text: str
    current_parent_no: Optional[int]
    successor_no: Optional[int] = None
    deleted_flag: bool = False
    cited_outside_scope_nos: Tuple[int, ...] = ()
    # Of a node asked for that closes a chain of decisions: the (node, revision) texts it stands on.
    axis: Tuple[Tuple[int, int], ...] = ()


@dataclass(frozen=True)
class WorkChain:
    node_nos: Tuple[int, ...]
    boundary_birth: int
    texts: Tuple[ChainText, ...]
    unread_nos: Tuple[int, ...]


class WorkChainReading:
    """The chain of some nodes as it stands now — reads only, in one transaction."""

    def __init__(self, ctx: BodyContext) -> None:
        self._ctx = ctx
        self._items = ctx.items()
        self._edges = ctx.edges()

    def chain(self, node_nos: Sequence[int]) -> WorkChain:
        if self._ctx.in_transaction():
            raise RuntimeError("the work chain needs a connection without an open transaction")
        self._ctx.begin_read()
        try:
            return self._read(tuple(node_nos))
        finally:
            self._ctx.rollback()

    # ------------------------------------------------------------ inside

    def _read(self, node_nos: Tuple[int, ...]) -> WorkChain:
        boundary = self._items.latest_birth()
        material = UpstreamReading(self._ctx).material()
        entries: Dict[int, UpstreamEntry] = {}
        ordinals: Dict[int, Set[int]] = {}
        for node_no in node_nos:
            if self._items.current(node_no) is None or self._edges.superseded_by(node_no) is not None:
                raise ReadRejection(TOOL_GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT, fix_argument(
                    "work_chain_node_not_current", NODES_ARGUMENT, node_no=node_no,
                    reason_tag=REASON_NODE_NOT_CURRENT, expected="current nodes"))
            try:
                selected = select_upstream(node_no, material)
            except NotOnWorkAxis as off:
                raise ReadRejection(TOOL_GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT, fix_argument(
                    "work_chain_node_not_work_stage", NODES_ARGUMENT, node_no=node_no,
                    reason_tag=REASON_NOT_WORK_STAGE, expected=list(off.work_stages), actual=off.stage_tag)) from off
            for entry in selected:
                entries.setdefault(entry.node_no, entry)
                ordinals.setdefault(entry.node_no, set()).update(entry.cited_revision_ordinals())
        rank = {tag: order for order, tag in enumerate(material.work_stages)}
        above = sorted((one for one in entries.values() if one.node_no not in node_nos),
                       key=lambda one: (rank.get(one.stage_tag, len(rank)), one.node_no))
        texts: List[ChainText] = []
        unread: List[int] = []
        for entry in (*above, *(entries[one] for one in node_nos)):
            self._texts_of(entry, ordinals[entry.node_no], texts, unread)
        texts = [self._with_axis(one, texts, material) if one.node_no in node_nos else one for one in texts]
        logger.info("work chain read — nodes %s, boundary birth %d, %d texts, %d unread", list(node_nos), boundary,
                    len(texts), len(unread))
        return WorkChain(node_nos, boundary, tuple(texts), tuple(sorted(set(unread))))

    def _with_axis(self, text: ChainText, texts: Sequence[ChainText], material: UpstreamMaterial) -> ChainText:
        if not self._ctx.process_definition().closes_decisions(text.stage_tag):
            return text
        axis = parent_axis(text.node_no, material.parent_of, material.stage_of, material.design_stages,
                           material.work_stages)
        standing = {one.node_no: one.revision_ordinal for one in texts}
        return replace(text, axis=tuple((one, standing.get(one, 0)) for one in axis))

    def _texts_of(self, entry: UpstreamEntry, cited: Set[int], texts: List[ChainText], unread: List[int]) -> None:
        standing = self._standing(entry)
        if standing is None:
            logger.error("work chain — node %d has no revision to read why=work_chain_text_unread", entry.node_no)
            unread.append(entry.node_no)
            return
        wanted = sorted({ordinal for ordinal in cited if ordinal != standing.ordinal}) + [standing.ordinal]
        for ordinal in wanted:
            revision = standing if ordinal == standing.ordinal else self._items.revision_at(entry.node_no, ordinal)
            if revision is None:
                logger.error("work chain — node %d has no revision %d why=work_chain_text_unread", entry.node_no, ordinal)
                unread.append(entry.node_no)
                continue
            pair = self._edges.derivation_of(entry.node_no)
            texts.append(ChainText(
                entry.node_no, revision.ordinal, entry.stage_tag, revision.gist, revision.body,
                None if pair is None else pair.current_parent, entry.superseded_by_no, entry.deleted_flag,
                tuple(sorted(entry.cited_outside_scope_nos))))

    def _standing(self, entry: UpstreamEntry) -> Optional[ItemRevision]:
        if not entry.deleted_flag:
            return self._items.head(entry.node_no)
        living = [one for one in self._items.versions(entry.node_no) if not one.is_deletion()]
        return living[-1] if living else None


__all__ = ["ChainText", "NODES_ARGUMENT", "WorkChain", "WorkChainReading"]
