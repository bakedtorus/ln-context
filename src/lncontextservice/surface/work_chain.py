"""work_chain — get_work_chain_omitting_bodies_in_context: a chain whose known texts go out as numbers.


The first call (``node_nos``) fixes the chain (:class:`~lncontext.body.work_chain_reading.WorkChainReading`) and gives
its first piece; ``cursor_text`` gives the next. An item is one (node, revision). When the caller's context was already
given that revision whole (:meth:`~lncontextservice.surface.delivered_bodies.DeliveredBodies.remembers_whole`), the item
stands without its body, ``body_state`` ``shown_this_lifetime``; otherwise its body goes out, ``body_state`` ``whole``,
cut over pieces where the budget ends (``body_offset``, ``continued_flag``), and a body that went out to its end is
written into the ledger as read. Only whole texts count as known: the prefix a search gave does not.

Each piece judges again what the context knows. A compaction between two pieces therefore brings
``context_epoch_cleared``: what an earlier piece gave as a number is not given again by a later one, and the caller
starts over. A piece counts the items it closed — ``known_count`` by number, ``sent_count`` with their body — so over
the pieces of one chain the two add up to ``item_count``.

The text of a node that closes a chain of decisions goes out only when the texts of its parent axis stand whole in the
same piece or went out in this context; otherwise its place carries ``body_state`` ``axis_first`` and no
body, and the piece is not complete.

Module boundary: the chain's reading, the ledger and the snapshot book.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from lncontext.body.response_bodies import LifetimeLedger
from lncontext.body.refusal import Refusal
from lncontext.body.work_chain_reading import ChainText, WorkChain, WorkChainReading
from lncontext.interface_text import (
    BODY_AXIS_FIRST,
    BODY_SHOWN_THIS_LIFETIME,
    BODY_WHOLE,
    REASON_REPORT_EXPIRED,
    TOOL_GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT,
)
from lncontextservice.surface.request_shape import argument_refusal
from lncontextservice.surface.snapshot_book import (
    CursorUnreadable,
    Kept,
    SnapshotBook,
    SnapshotExpired,
    SnapshotUnknown,
)
from lncontextservice.surface.surface_rejection import SurfaceRejection
from lncontextservice.surface.wire_time import time_text

logger = logging.getLogger(__name__)

NODE_NOS_MAX = 8
# What one piece's fixed fields take at most, beside its items — kept out of the items' budget.
PIECE_FIELDS_CHARS = 400
# A cursor's position: the piece's index, the item and how far into its body.
CURSOR_POSITION_FIELDS = 3


class WorkChains:
    """The chains of one read surface, cut into pieces against the ledger of its context."""

    def __init__(self, reading: WorkChainReading, key: bytes, clock: Callable[[], float], lifetime_seconds: float,
                 binding: str, ledger: Optional[LifetimeLedger] = None) -> None:
        self._reading = reading
        self._ledger = ledger
        self._book: SnapshotBook[WorkChain] = SnapshotBook(key, "work_chain", binding, clock, lifetime_seconds)

    def first(self, node_nos: Sequence[int], char_max: int) -> Dict[str, Any]:
        if not 1 <= len(node_nos) <= NODE_NOS_MAX or len(set(node_nos)) != len(node_nos):
            raise SurfaceRejection(TOOL_GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT, argument_refusal(
                "work_chain_nodes_out_of_range", "node_nos", f"1 to {NODE_NOS_MAX} different node numbers",
                list(node_nos)))
        return self._piece(self._book.keep(self._reading.chain(node_nos)), 0, 0, 0, char_max)

    def next(self, cursor_text: str, char_max: int) -> Dict[str, Any]:
        try:
            kept, (index, unit, offset) = self._book.opened(cursor_text, CURSOR_POSITION_FIELDS)
        except SnapshotExpired as expired:
            raise SurfaceRejection(TOOL_GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT, Refusal(
                "report_expired", {"reason_tag": REASON_REPORT_EXPIRED})) from expired
        except SnapshotUnknown as unknown:
            raise SurfaceRejection(TOOL_GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT, argument_refusal(
                "upstream_cursor_unknown_report", "cursor_text", "next_cursor_text", cursor_text)) from unknown
        except CursorUnreadable as unreadable:
            logger.info("work chain — cursor_text refused: %s", unreadable)
            raise SurfaceRejection(TOOL_GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT, argument_refusal(
                "upstream_cursor_unreadable", "cursor_text", "next_cursor_text", cursor_text)) from unreadable
        return self._piece(kept, index, unit, offset, char_max)

    # ------------------------------------------------------------ pieces

    def _piece(self, kept: Kept[WorkChain], index: int, unit: int, offset: int, char_max: int) -> Dict[str, Any]:
        chain = kept.snapshot
        items: List[Dict[str, Any]] = []
        whole: Set[Tuple[int, int]] = set()  # the texts that stand whole in this piece
        held = False
        known = sent = 0
        room = max(1, char_max - PIECE_FIELDS_CHARS)
        while unit < len(chain.texts):
            text = chain.texts[unit]
            if offset == 0 and self._knows(text.node_no, text.revision_ordinal):
                item = _item(text, 0, "", False)
                item["body_state"] = BODY_SHOWN_THIS_LIFETIME
                cost = _length(item)
                if items and cost > room:
                    break
                items.append(item)
                known, room, unit = known + 1, room - cost, unit + 1
                continue
            if not all(one in whole or self._knows(*one) for one in text.axis):
                item = _item(text, 0, "", False)
                item["body_state"] = BODY_AXIS_FIRST
                items.append(item)
                held, unit, offset = True, unit + 1, 0
                continue
            head = _item(text, offset, "", True)
            budget = room - _length(head)
            if items and budget <= 0:
                break
            body = text.body_text[offset:offset + max(1, budget)]
            end = offset + len(body)
            last = end >= len(text.body_text)
            item = _item(text, offset, body, not last)
            items.append(item)
            room -= _length(item)
            self._note(text, offset, end, last)
            if offset == 0 and last:
                whole.add((text.node_no, text.revision_ordinal))
            if not last:
                offset = end
                break
            sent, unit, offset = sent + 1, unit + 1, 0
        piece: Dict[str, Any] = {
            "node_nos": list(chain.node_nos), "boundary_birth": chain.boundary_birth, "piece_index": index,
            "item_count": len(chain.texts), "known_count": known, "sent_count": sent,
            "expires_time": time_text(kept.expires_at), "items": items,
        }
        if unit < len(chain.texts):
            piece["complete_flag"] = False
            piece["next_cursor_text"] = self._book.cursor(kept, (index + 1, unit, offset))
        else:
            piece["complete_flag"] = not chain.unread_nos and not held
            if chain.unread_nos:
                piece["unread_nos"] = list(chain.unread_nos)
        logger.debug("work chain — nodes %s piece %d: %d items, %d known, %d sent", list(chain.node_nos), index,
                     len(items), known, sent)
        return piece

    def _knows(self, node_no: int, ordinal: int) -> bool:
        return self._ledger is not None and self._ledger.remembers_whole(node_no, ordinal)

    def _note(self, text: ChainText, start: int, end: int, last: bool) -> None:
        """A whole body is written as read; a slice only as far as it went out without a gap."""
        if self._ledger is None:
            return
        if start == 0 and last:
            self._ledger.record_read(text.node_no, text.revision_ordinal)
        elif end > start:
            self._ledger.record_read_part(text.node_no, text.revision_ordinal, start, end, last=last)


def _item(text: ChainText, offset: int, body: str, continued: bool) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "node_no": text.node_no, "revision_ordinal": text.revision_ordinal, "stage_tag": text.stage_tag,
        "summary_text": text.summary_text, "current_parent_no": text.current_parent_no, "body_state": BODY_WHOLE,
    }
    if offset or body or continued:
        item["body_offset"] = offset
        item["body_text"] = body
        item["continued_flag"] = continued
    if text.successor_no is not None:
        item["successor_no"] = text.successor_no
    if text.deleted_flag:
        item["deleted_flag"] = True
    if text.cited_outside_scope_nos:
        item["cited_outside_scope_nos"] = list(text.cited_outside_scope_nos)
    return item


def _length(item: Dict[str, Any]) -> int:
    return len(json.dumps(item, ensure_ascii=False, separators=(",", ":")))


__all__ = ["CURSOR_POSITION_FIELDS", "NODE_NOS_MAX", "PIECE_FIELDS_CHARS", "WorkChains"]
