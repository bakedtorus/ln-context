"""changelog_groups — the rows of the changelog by the chain they moved.

A flat list in time order hands its reader numbers and no place, and what is read next is those numbers, one after another.
So the rows are grouped by where each node stands: the nearest decision and the nearest design above it (or itself). The
group is headed by those two; a node under no decision (an idea chain, a generation) is headed by its topmost node. The
groups stand newest first by their newest row, and a group's rows keep the order they came in.

Module boundary: a pure function of the rows and of :class:`Place` answers the caller gives — no store.
:class:`PlaceReading` is the reading the changelog view gives it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.recency_row import RecencyRow
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.stage_work import StageWork

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class HeadNode:
    node_no: int
    gist: str
    stage_tag: Optional[str]


@dataclass(frozen=True)
class Place:
    """한 node 가 선 자리 — 머리(컨셉, 설계 차례)와, 그 node 로 상류 보고서를 부를 수 있는가."""

    heads: Tuple[HeadNode, ...]
    reports: bool


@dataclass(frozen=True)
class ChangelogGroup:
    heads: Tuple[HeadNode, ...]
    rows: Tuple[RecencyRow, ...]
    # 그 묶음에서 가장 새로운 작업 축 node — 상류 보고서의 인자다. 없으면 ``None``.
    report_no: Optional[int]


def grouped_rows(rows: Sequence[RecencyRow], place_of: Callable[[int], Place]) -> Tuple[ChangelogGroup, ...]:
    """최근순의 행들 → 묶음들 — 묶음의 차례는 그 안의 가장 새 행의 차례다."""
    places: Dict[int, Place] = {}
    order: List[Tuple[int, ...]] = []
    held: Dict[Tuple[int, ...], List[RecencyRow]] = {}
    heads: Dict[Tuple[int, ...], Tuple[HeadNode, ...]] = {}
    for row in rows:
        if row.item_no not in places:
            places[row.item_no] = place_of(row.item_no)
        place = places[row.item_no]
        key = tuple(head.node_no for head in place.heads)
        if key not in held:
            order.append(key)
            held[key] = []
            heads[key] = place.heads
        held[key].append(row)
    return tuple(
        ChangelogGroup(
            heads=heads[key],
            rows=tuple(held[key]),
            report_no=next((row.item_no for row in held[key] if places[row.item_no].reports), None),
        )
        for key in order
    )


class PlaceReading:
    """저장소에서 읽는 자리 — 지금 부모 축 하나이고 인용은 보지 않는다."""

    def __init__(self, ctx: BodyContext) -> None:
        self._items = ctx.items()
        self._projection = ctx.projection()
        self._process = ctx.process_definition()

    def of(self, item_no: int) -> Place:
        work = StageWork(self._process)
        decisions, designs = set(self._process.concept_tags()), set(work.design_stages())
        decision: Optional[int] = None
        design: Optional[int] = None
        top = item_no
        seen = set()
        node: Optional[int] = item_no
        while node is not None and node != ROOT_ITEM_NO and node not in seen:
            seen.add(node)
            top = node
            stage = self._projection.stage_tag_of(node)
            if stage in decisions:
                decision = node
                break
            if design is None and stage in designs:
                design = node
            node = self._projection.current_parent_of(node)
        if node is None:
            logger.error("changelog — node %d has no place: the parent axis above %d ends before the root "
                         "why=changelog_place_unread", item_no, top)
            return Place((), False)
        chosen = [one for one in (decision, design) if one is not None] if decision is not None else [top]
        if item_no == ROOT_ITEM_NO:
            chosen = []
        head = self._items.head(item_no)
        reports = (
            head is not None and not head.is_deletion()
            and self._projection.stage_tag_of(item_no) in work.work_stages()
        )
        return Place(tuple(self._head_of(one) for one in chosen), reports)

    def _head_of(self, node: int) -> HeadNode:
        revision = self._items.head(node)
        return HeadNode(node, "" if revision is None else revision.gist, self._projection.stage_tag_of(node))


__all__ = ["ChangelogGroup", "HeadNode", "Place", "PlaceReading", "grouped_rows"]
