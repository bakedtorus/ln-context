"""upstream_reading — the upstream report's snapshot: the selection and the full texts at one boundary.

:meth:`UpstreamReading.snapshot` opens one read transaction, takes the revision column's greatest ``birth`` as the
boundary, reads the selection material (current parents, stage tags, citations with their cited ordinals,
supersessions, deletions) and calls :func:`~lncontext.body.upstream_selection.select_upstream`. Then, still in that
transaction, it reads every text the report gives: each entry's revision as it stood at the boundary (a deleted
entry's last revision before the deletion), and — for an entry a citation reached at an older revision — that cited
revision too. Revisions are append-only, so the texts read are the texts of those (node, ordinal) coordinates for
good: a write after the boundary changes nothing here.

A text that cannot be read is a :class:`ReadFault` (the node, the ordinal and the reason) and an error line — the
report is then not complete; it is never filled with another revision or an empty text.

Refusals (:class:`~lncontext.body.read_rejection.ReadRejection`, FIX_ARGUMENT on ``node_no``): a number never issued,
a deleted node, a node off the work axis (``reason_tag`` ``not_work_stage``).
"""

from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Dict, Iterator, List, Optional, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.item_revision import ItemRevision
from lncontext.body.read_rejection import ReadRejection
from lncontext.body.stage_work import StageWork
from lncontext.body.upstream_selection import NotOnWorkAxis, UpstreamEntry, UpstreamMaterial, select_upstream
from lncontext.body.write_checks import fix_argument
from lncontext.interface_text import (
    NODE_STATE_ABSENT,
    NODE_STATE_DELETED,
    REASON_NOT_WORK_STAGE,
    TOOL_GET_UPSTREAM_REPORT,
)

logger = logging.getLogger(__name__)

NODE_ARGUMENT = "node_no"


@dataclass(frozen=True)
class ReportText:
    """One revision's full text: the entry it belongs to, the ordinal, its summary and body."""

    node_no: int
    revision_ordinal: int
    summary_text: str
    body_text: str


@dataclass(frozen=True)
class ReadFault:
    node_no: int
    revision_ordinal: Optional[int]
    reason: str


@dataclass(frozen=True)
class UpstreamSnapshot:
    designated_no: int
    boundary_birth: int
    entries: Tuple[UpstreamEntry, ...]
    # node -> the revision ordinal as it stood at the boundary (a deleted node: its last revision before deletion)
    boundary_ordinals: Dict[int, int]
    texts: Tuple[ReportText, ...]
    faults: Tuple[ReadFault, ...]
    # the designated node closes a chain of decisions: its text goes out after the texts it stands on
    axis_first_flag: bool = False


class UpstreamReading:
    """The snapshot of one report — reads only, in one transaction, and leaves the connection as it found it."""

    def __init__(self, ctx: BodyContext) -> None:
        self._ctx = ctx
        self._items = ctx.items()
        self._edges = ctx.edges()

    def snapshot(self, node_no: int) -> UpstreamSnapshot:
        with self._read_transaction():
            boundary = self._items.latest_birth()
            head = self._items.head(node_no)
            if head is None:
                raise ReadRejection(TOOL_GET_UPSTREAM_REPORT, fix_argument(
                    "node_absent", NODE_ARGUMENT, node_no=node_no, node_state=NODE_STATE_ABSENT))
            if head.is_deletion():
                raise ReadRejection(TOOL_GET_UPSTREAM_REPORT, fix_argument(
                    "node_deleted", NODE_ARGUMENT, node_no=node_no, node_state=NODE_STATE_DELETED))
            material = self._material()
            try:
                entries = select_upstream(node_no, material)
            except NotOnWorkAxis as off:
                # expected는 이 저장소의 작업 축 전량 — 받는 쪽이 그 안의 node를 고르게 한다.
                raise ReadRejection(TOOL_GET_UPSTREAM_REPORT, fix_argument(
                    "upstream_node_not_work_stage", NODE_ARGUMENT, node_no=node_no, reason_tag=REASON_NOT_WORK_STAGE,
                    expected=list(off.work_stages), actual=off.stage_tag)) from off
            ordinals: Dict[int, int] = {}
            texts: List[ReportText] = []
            faults: List[ReadFault] = []
            for entry in entries:
                self._read_entry(entry, ordinals, texts, faults)
        logger.info("upstream report snapshot — node %d, boundary birth %d, %d entries, %d texts, %d unread",
                    node_no, boundary, len(entries), len(texts), len(faults))
        closing = any(
            entry.node_no == node_no and self._ctx.process_definition().closes_decisions(entry.stage_tag) for entry in entries
        )
        return UpstreamSnapshot(node_no, boundary, entries, ordinals, tuple(texts), tuple(faults), closing)

    # ------------------------------------------------------------ inside

    @contextmanager
    def _read_transaction(self) -> Iterator[None]:
        """One snapshot for the boundary, the selection and every text; rolled back after (nothing is written)."""
        if self._ctx.in_transaction():
            raise RuntimeError("the upstream report needs a connection without an open transaction")
        self._ctx.begin_read()
        try:
            yield
        finally:
            self._ctx.rollback()

    def _material(self) -> UpstreamMaterial:
        return self.material()

    def material(self) -> UpstreamMaterial:
        """선정의 재료 — 부르는 쪽의 트랜잭션 안에서 읽는다(리뷰어 대면이 쓴다)."""
        parents = self._edges.current_parents()
        stages = self._items.latest_stage_tags()

        def successor_of(number: int) -> Optional[int]:
            edge = self._edges.superseded_by(number)
            return None if edge is None else edge.from_no

        def is_deleted(number: int) -> bool:
            head = self._items.head(number)
            return head is not None and head.is_deletion()

        # stage 축은 이 저장소의 전이 표가 답한다 — 기본 사슬의 이름을 박지 않는다.
        stages_of_table = StageWork(self._ctx.process_definition())
        return UpstreamMaterial(
            parent_of=parents.get,
            stage_of=stages.get,
            citations_of=lambda number: tuple((edge.to_no, edge.target_ordinal)
                                              for edge in self._edges.citations_from(number)),
            successor_of=successor_of,
            is_deleted=is_deleted,
            work_stages=stages_of_table.work_stages(),
            design_stages=stages_of_table.design_stages(),
        )

    def _read_entry(self, entry: UpstreamEntry, ordinals: Dict[int, int], texts: List[ReportText],
                    faults: List[ReadFault]) -> None:
        number = entry.node_no
        try:
            standing = self._standing_revision(number, entry.deleted_flag)
        except (sqlite3.Error, LookupError) as unread:
            self._fault(faults, number, None, repr(unread))
            return
        if standing is None:
            self._fault(faults, number, None, "no revision to read")
            return
        ordinals[number] = standing.ordinal
        texts.append(ReportText(number, standing.ordinal, standing.gist, standing.body))
        for cited in entry.cited_revision_ordinals():
            if cited == standing.ordinal:
                continue
            try:
                revision = self._items.revision_at(number, cited)
            except (sqlite3.Error, LookupError) as unread:
                self._fault(faults, number, cited, repr(unread))
                continue
            if revision is None:
                self._fault(faults, number, cited, "the cited revision is not in the revision column")
                continue
            texts.append(ReportText(number, revision.ordinal, revision.gist, revision.body))

    def _standing_revision(self, number: int, deleted: bool) -> Optional[ItemRevision]:
        if not deleted:
            return self._items.head(number)
        living = [revision for revision in self._items.versions(number) if not revision.is_deletion()]
        return living[-1] if living else None

    @staticmethod
    def _fault(faults: List[ReadFault], number: int, ordinal: Optional[int], reason: str) -> None:
        logger.error("upstream report — node %d revision %s unread why=upstream_text_unread: %s", number, ordinal,
                     reason)
        faults.append(ReadFault(number, ordinal, reason))


__all__ = ["ReadFault", "ReportText", "UpstreamReading", "UpstreamSnapshot"]
