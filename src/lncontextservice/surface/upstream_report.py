"""upstream_report — get_upstream_report's report book: one snapshot per report, handed out in pieces.

The first call (``node_no``, optional ``char_max``) takes a snapshot
(:class:`~lncontext.body.upstream_reading.UpstreamReading`), keeps it in memory under a fresh report id for the
same lifetime as a draft (``expires_time``), and answers its first piece. A next call passes the piece's
``next_cursor_text`` back as ``cursor_text``. Every piece reads the kept snapshot, so a write after the boundary
never enters a report and pieces of one report never mix with another's.

A piece is the report's items in order — for each entry its fields (``item_tag`` ``entry``), then its texts
(``item_tag`` ``text``: the revision at the boundary, and a cited older revision when a citation reached it). The text
of a designated node that closes a chain of decisions stands after the texts of its parent axis, and goes
out only when each of them stands whole in the same piece or went out in the caller's context; otherwise its place
carries ``body_state`` ``axis_first`` and no body. A body
that does not fit the piece's budget is cut mid-text: ``body_offset`` says where the slice starts and
``continued_flag`` that the next piece goes on with it — the slices put back together are the body. Bodies are never
folded as «shown before»: reading the same report again gives the whole text again.

The last piece carries ``complete_flag`` true only when every text was read and none was held back; with a text that could not be read it
stays false and ``unread_nos`` names those nodes. Pieces before the last carry ``complete_flag`` false and
``next_cursor_text``.

The snapshots and their signed cursors are a :class:`~lncontextservice.surface.snapshot_book.SnapshotBook`: an altered cursor, one from another
server lifetime (a restart) or from another store is FIX_ARGUMENT ``cursor_text``; a report past its lifetime is
START_OVER ``report_expired``. Either way the caller starts again with ``node_no``.

Module boundary: the body's reading seam, the refusal value and the wire time only.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from lncontext.body.refusal import Refusal
from lncontext.body.response_bodies import LifetimeLedger
from lncontext.body.upstream_reading import ReportText, UpstreamReading, UpstreamSnapshot
from lncontext.body.upstream_selection import VIA_PARENT, UpstreamEntry
from lncontext.interface_text import BODY_AXIS_FIRST, REASON_REPORT_EXPIRED, TOOL_GET_UPSTREAM_REPORT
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
from lncontextservice.surface.work_chain import CURSOR_POSITION_FIELDS, PIECE_FIELDS_CHARS

logger = logging.getLogger(__name__)

ITEM_ENTRY = "entry"
ITEM_TEXT = "text"


@dataclass
class _Report:
    snapshot: UpstreamSnapshot
    char_max: int
    units: Tuple[Tuple[str, Any], ...]
    # the (node, revision) texts the designated closing node stands on — empty for any other node; None stands for an
    # axis node whose text could not be read
    axis: Tuple[Optional[Tuple[int, int]], ...]


class UpstreamReports:
    """The report book of one read surface: keeps snapshots for their lifetime and cuts them into pieces."""

    def __init__(self, reading: UpstreamReading, key: bytes, clock: Callable[[], float], lifetime_seconds: float,
                 binding: str, ledger: Optional[LifetimeLedger] = None) -> None:
        """*ledger* 는 부르는 문맥의 장부다 — 낸 글을 적고, 닫음 node 의 글 앞에서 축이 나갔는지 묻는다."""
        self._ledger = ledger
        self._reading = reading
        self._book: SnapshotBook[_Report] = SnapshotBook(key, "upstream", binding, clock, lifetime_seconds)

    def reported_nos(self) -> set[int]:
        """The nodes a report was fixed for in this book and still kept (get_nodes leaves them out of its
        notice)."""
        return {kept.snapshot.snapshot.designated_no for kept in self._book.held()}

    def first(self, node_no: int, char_max: int) -> Dict[str, Any]:
        snapshot = self._reading.snapshot(node_no)
        kept = self._book.keep(_Report(snapshot, char_max, _units(snapshot), _axis(snapshot)))
        logger.info("upstream report %s — node %d, boundary %d, %d entries, %d units, expires %s",
                    kept.snapshot_id, node_no, snapshot.boundary_birth, len(snapshot.entries),
                    len(kept.snapshot.units), time_text(kept.expires_at))
        return self._piece(kept, 0, 0, 0, char_max)

    def next(self, cursor_text: str, node_no: Optional[int], char_max: Optional[int]) -> Dict[str, Any]:
        try:
            kept, (index, unit, offset) = self._book.opened(cursor_text, CURSOR_POSITION_FIELDS)
        except SnapshotExpired as expired:
            logger.info("upstream report %s — cursor after the report's lifetime: START_OVER", expired)
            raise SurfaceRejection(TOOL_GET_UPSTREAM_REPORT, Refusal(
                "report_expired", {"reason_tag": REASON_REPORT_EXPIRED})) from expired
        except SnapshotUnknown as unknown:
            logger.info("upstream report %s — no such report in this server", unknown)
            raise SurfaceRejection(TOOL_GET_UPSTREAM_REPORT, argument_refusal(
                "upstream_cursor_unknown_report",
                "cursor_text", "next_cursor_text", cursor_text)) from unknown
        except CursorUnreadable as unreadable:
            logger.info("upstream report — cursor_text refused: %s", unreadable)
            raise SurfaceRejection(TOOL_GET_UPSTREAM_REPORT, argument_refusal(
                "upstream_cursor_unreadable",
                "cursor_text", "next_cursor_text", cursor_text)) from unreadable
        report = kept.snapshot
        if node_no is not None and node_no != report.snapshot.designated_no:
            raise SurfaceRejection(TOOL_GET_UPSTREAM_REPORT, argument_refusal(
                "upstream_cursor_other_node",
                "node_no", report.snapshot.designated_no, node_no))
        return self._piece(kept, index, unit, offset, report.char_max if char_max is None else char_max)

    # ------------------------------------------------------------ pieces

    def _piece(self, kept: Kept[_Report], index: int, unit: int, offset: int, char_max: int) -> Dict[str, Any]:
        report = kept.snapshot
        items: List[Dict[str, Any]] = []
        whole: Set[Tuple[int, int]] = set()  # the texts that stand whole in this piece
        held = False
        room = max(1, char_max - PIECE_FIELDS_CHARS)
        position = (unit, offset)
        while position[0] < len(report.units):
            kind, value = report.units[position[0]]
            if kind == ITEM_ENTRY:
                item = value
                cost = _length(item)
                if items and cost > room:
                    break
                items.append(item)
                room -= cost
                position = (position[0] + 1, 0)
                continue
            text: ReportText = value
            start = position[1]
            if text.node_no == report.snapshot.designated_no and not self._axis_is_out(kept, whole):
                items.append(_held_item(text, start))
                held = True
                position = (position[0] + 1, 0)
                continue
            head = {"item_tag": ITEM_TEXT, "node_no": text.node_no, "revision_ordinal": text.revision_ordinal,
                    "body_offset": start, "body_text": "", "continued_flag": False}
            if start == 0:
                head["summary_text"] = text.summary_text
            budget = room - _length(head)
            if items and budget <= 0:
                break
            body = text.body_text[start:start + max(1, budget)]
            end = start + len(body)
            head["body_text"] = body
            head["continued_flag"] = end < len(text.body_text)
            items.append(head)
            room -= _length(head)
            self._note(text, start, end, whole)
            position = (position[0] + 1, 0) if end >= len(text.body_text) else (position[0], end)
            if head["continued_flag"]:
                break
        piece: Dict[str, Any] = {
            "report_id": kept.snapshot_id, "node_no": report.snapshot.designated_no,
            "boundary_birth": report.snapshot.boundary_birth, "piece_index": index,
            "entry_count": len(report.snapshot.entries), "expires_time": time_text(kept.expires_at),
            "items": items,
        }
        if position[0] < len(report.units):
            piece["complete_flag"] = False
            piece["next_cursor_text"] = self._book.cursor(kept, (index + 1, *position))
        else:
            unread = sorted({fault.node_no for fault in report.snapshot.faults})
            piece["complete_flag"] = not unread and not held
            if unread:
                piece["unread_nos"] = unread
        logger.debug("upstream report %s — piece %d, %d items, complete %s", kept.snapshot_id, index, len(items),
                     piece["complete_flag"])
        return piece

    def _note(self, text: ReportText, start: int, end: int, whole: Set[Tuple[int, int]]) -> None:
        """The slice went out: whole in this piece, and as a part of the body in the caller's context."""
        key, last = (text.node_no, text.revision_ordinal), end >= len(text.body_text)
        if start == 0 and last:
            whole.add(key)
        if self._ledger is not None and end > start:
            self._ledger.record_read_part(*key, start, end, last=last)

    def _axis_is_out(self, kept: Kept[_Report], whole: Set[Tuple[int, int]]) -> bool:
        """Every text the closing node stands on stands whole in this piece or went out in the caller's context."""
        missing = [
            one for one in kept.snapshot.axis
            if one is None or (one not in whole and not (self._ledger is not None and self._ledger.remembers_whole(*one)))
        ]
        if missing:
            logger.info("upstream report %s — node %d waits: its axis %s has not gone out in this context",
                        kept.snapshot_id, kept.snapshot.snapshot.designated_no, missing)
        return not missing


def _units(snapshot: UpstreamSnapshot) -> Tuple[Tuple[str, Any], ...]:
    texts: Dict[int, List[ReportText]] = {}
    for text in snapshot.texts:
        texts.setdefault(text.node_no, []).append(text)
    faults: Dict[int, List[Dict[str, Any]]] = {}
    for fault in snapshot.faults:
        faults.setdefault(fault.node_no, []).append(
            {"revision_ordinal": fault.revision_ordinal, "reason_text": fault.reason})
    units: List[Tuple[str, Any]] = []
    # A closing node's own text waits for the texts of the axis it stands on; its entry stays first.
    waiting: List[Tuple[str, Any]] = []
    behind = {entry.node_no for entry in snapshot.entries
              if any(path.via == VIA_PARENT for path in entry.paths)} if snapshot.axis_first_flag else set()
    for entry in snapshot.entries:
        units.append((ITEM_ENTRY, _entry_item(entry, snapshot, texts.get(entry.node_no, []),
                                               faults.get(entry.node_no))))
        own = [(ITEM_TEXT, text) for text in texts.get(entry.node_no, [])]
        if behind and entry.node_no == snapshot.designated_no:
            waiting = own
            continue
        units.extend(own)
        if entry.node_no in behind:
            behind.discard(entry.node_no)
            if not behind:
                units.extend(waiting)
    return tuple(units)


def _axis(snapshot: UpstreamSnapshot) -> Tuple[Optional[Tuple[int, int]], ...]:
    """The boundary texts of the parent axis of a designated closing node."""
    if not snapshot.axis_first_flag:
        return ()
    read = {(text.node_no, text.revision_ordinal): text.body_text for text in snapshot.texts}
    found: List[Optional[Tuple[int, int]]] = []
    for entry in snapshot.entries:
        if any(path.via == VIA_PARENT for path in entry.paths):
            key = (entry.node_no, snapshot.boundary_ordinals.get(entry.node_no, 0))
            if key not in read:
                found.append(None)
            elif read[key]:
                found.append(key)
    return tuple(found)


def _held_item(text: ReportText, start: int) -> Dict[str, Any]:
    """The closing node's text without its body — get_nodes gives it with its axis."""
    return {
        "item_tag": ITEM_TEXT, "node_no": text.node_no, "revision_ordinal": text.revision_ordinal, "body_offset": start,
        "body_text": "", "continued_flag": False, "body_state": BODY_AXIS_FIRST, "summary_text": text.summary_text,
    }


def _entry_item(entry: UpstreamEntry, snapshot: UpstreamSnapshot, texts: List[ReportText],
                faults: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
    standing = snapshot.boundary_ordinals.get(entry.node_no)
    item: Dict[str, Any] = {
        "item_tag": ITEM_ENTRY, "node_no": entry.node_no, "stage_tag": entry.stage_tag,
        "summary_text": texts[0].summary_text if texts else None,
        "selection_paths": [{key: value for key, value in (
            ("via_tag", path.via), ("from_no", path.from_no),
            ("cited_revision_ordinal", path.cited_revision_ordinal)) if value is not None}
            for path in entry.paths],
        "revision_ordinal": standing,
    }
    older = [ordinal for ordinal in entry.cited_revision_ordinals() if ordinal != standing]
    if older:
        item["cited_revision_ordinals"] = older
    if entry.superseded_by_no is not None:
        item["superseded_by_no"] = entry.superseded_by_no
    if entry.deleted_flag:
        item["deleted_flag"] = True
    if entry.cited_outside_scope_nos:
        item["cited_outside_scope_nos"] = sorted(entry.cited_outside_scope_nos)
    if faults:
        item["read_faults"] = faults
    return item


def _length(item: Dict[str, Any]) -> int:
    return len(json.dumps(item, ensure_ascii=False, separators=(",", ":")))


__all__ = ["ITEM_ENTRY", "ITEM_TEXT", "UpstreamReports"]
