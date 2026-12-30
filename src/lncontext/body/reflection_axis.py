"""reflection_axis — the decisions and designs a closing node stands on, and how an answer carries them.

The user decided: reading a reflection shows the concepts and designs it is rooted in — not what it cites, the
parent axis, as the reviewer's report has it — because a designer who reads a reflection alone redesigns from imagination.
So the body of a closing node of a chain that has decisions (the default chain's ``reflection``) goes out only with its
axis:

* :class:`ReflectionAxis` answers the axis of a node (``None`` when the node closes no chain of decisions);
* :class:`AxisCarriage` is one answer's carrying of axes. The axis bodies stand outside the quote budget and are never cut,
  as in the reviewer's draft. A body whose whole text already went out in this answer or this context
  stands by its number only. The first closing node of an answer is always carried; a later one whose missing axis would
  bring the axes past :data:`AXIS_CHARS_CAP` waits, and is read by asking for it alone;
* a carriage built with ``gives=False`` (a search) carries no axis: it admits only a node whose axis has all gone out.

Module boundary: reads by number only (no search, no surface). :class:`~lncontext.body.companion.Companion`
asks the carriage before it lays a body, and lays none when it was given no carriage.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import List, Mapping, Optional, Sequence, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.node_states import NodeStates
from lncontext.body.notice import Notice
from lncontext.body.response_bodies import LifetimeLedger, ResponseBodies
from lncontext.body.stage_work import StageWork
from lncontext.body.upstream_selection import parent_axis
from lncontext.interface_text import BODY_WHOLE, NOTICE_REFLECTION_AXIS_FIRST, TOOL_GET_NODES

logger = logging.getLogger(__name__)

# 한 응답이 나르는 축 본문의 합 — 첫 닫음 node 의 축은 이 값과 상관없이 나간다.
AXIS_CHARS_CAP = 16_000


class ReflectionAxis:
    """번호 하나 → 그 닫음 node 가 선 결정과 설계(컨셉부터) — 대상이 아니면 ``None``."""

    def __init__(self, ctx: BodyContext) -> None:
        self._process = ctx.process_definition()
        self._projection = ctx.projection()

    def of(self, item_no: int) -> Optional[Tuple[int, ...]]:
        stage = self._projection.stage_tag_of(item_no)
        if stage is None or not self._process.is_known(stage) or not self._process.closes_decisions(stage):
            return None
        work = StageWork(self._process)
        nearest_first = parent_axis(
            item_no, self._projection.current_parent_of, self._projection.stage_tag_of,
            work.design_stages(), work.work_stages(),
        )
        return tuple(reversed(nearest_first))

    def is_closing_of_decisions(self, item_no: int) -> bool:
        stage = self._projection.stage_tag_of(item_no)
        return stage is not None and self._process.is_known(stage) and self._process.closes_decisions(stage)


@dataclass(frozen=True)
class AxisRow:
    """축 node 하나 — 이 응답이 본문째 나르는 것."""

    node_no: int
    gist: str
    body: str
    ordinal: int
    stage_tag: Optional[str]
    body_state: str


@dataclass(frozen=True)
class CarriedAxes:
    """응답 하나가 나른 축 전부 — 본문을 낸 닫음 node 마다의 축, 실은 축 본문, 본문을 미룬 닫음 node, 축 node 의 상태."""

    axes: Tuple[Tuple[int, Tuple[int, ...]], ...] = ()
    rows: Tuple[AxisRow, ...] = ()
    held: Tuple[int, ...] = ()
    states: Mapping[int, Optional[str]] = field(default_factory=dict)


class AxisCarriage:
    """응답 하나가 나르는 축들 — 응답과 함께 나고 죽는다."""

    def __init__(self, ctx: BodyContext, lifetime: Optional[LifetimeLedger] = None, *, gives: bool = True) -> None:
        self._axis = ReflectionAxis(ctx)
        self._node_states = NodeStates(ctx)
        self._items = ctx.items()
        self._projection = ctx.projection()
        self._lifetime = lifetime
        self._gives = gives
        self._within = ResponseBodies(lifetime=lifetime)
        self._carried: List[Tuple[int, Tuple[int, ...]]] = []
        self._rows: List[AxisRow] = []
        self._held: List[int] = []
        self._chars = 0

    def admits(self, item_no: int, within: Optional[ResponseBodies] = None) -> bool:
        """그 node 의 본문을 내도 되는가 — 축을 실었거나 이미 나갔으면 참이다.

        *within* 은 그 응답이 실은 본문의 장부다. 대상이 아닌 node 는 언제나 참이다.
        """
        axis = self._axis.of(item_no)
        if axis is None:
            return True
        missing = [node for node in axis if not self._out(node, within)]
        if missing and not self._gives:
            return self._hold(item_no, missing)
        need = sum(self._length_of(node) for node in missing)
        if self._chars and need and self._chars + need > AXIS_CHARS_CAP:
            return self._hold(item_no, missing)
        for node in missing:
            self._lay(node, item_no, within)
        self._chars += need
        if self._gives:
            self._carried.append((item_no, axis))
        logger.debug("closing node %d — axis %s · laid %s · %d chars so far", item_no, axis, missing, self._chars)
        return True

    def carried(self) -> CarriedAxes:
        """이 응답이 나른 것 — 축은 컨셉부터다."""
        numbers = sorted({node for _, axis in self._carried for node in axis})
        return CarriedAxes(tuple(self._carried), tuple(self._rows), tuple(self._held), self._node_states.of(numbers))

    def held(self) -> Tuple[int, ...]:
        """축이 안 나가 본문을 미룬 닫음 node 들."""
        return tuple(self._held)

    # ------------------------------------------------------------------ 내부

    def _hold(self, item_no: int, missing: Sequence[int]) -> bool:
        if item_no not in self._held:
            self._held.append(item_no)
        logger.info("closing node %d waits — its axis %s has not gone out (carried %d chars)", item_no, list(missing), self._chars)
        return False

    def _ordinal_of(self, node: int) -> int:
        meta = self._items.revision_meta(node)
        return 1 if meta is None else meta.revision_count

    def _out(self, node: int, within: Optional[ResponseBodies]) -> bool:
        if self._items.current(node) is None:
            return True  # 삭제된 축 — 나를 본문이 없다.
        ordinal = self._ordinal_of(node)
        return self._within.holds_whole(node, ordinal) or (within is not None and within.holds_whole(node, ordinal))

    def _length_of(self, node: int) -> int:
        current = self._items.current(node)
        return 0 if current is None else len(current.body)

    def _lay(self, node: int, carrier: int, within: Optional[ResponseBodies]) -> None:
        current = self._items.current(node)
        assert current is not None  # _out 이 걸렀다
        ordinal = self._ordinal_of(node)
        self._rows.append(AxisRow(
            node_no=node, gist=current.gist, body=current.body, ordinal=ordinal,
            stage_tag=self._projection.stage_tag_of(node),
            body_state=BODY_WHOLE,
        ))
        self._within.record(node, ordinal, carrier=carrier, whole_chars=len(current.body), whole_shown=True)
        if within is not None:
            within.record(node, ordinal, carrier=carrier, whole_chars=len(current.body))


def axis_first_notices(held: Sequence[int]) -> Tuple[Notice, ...]:
    """본문을 미룬 닫음 node 들의 고지 — 번호로 읽으면 축과 함께 나간다."""
    if not held:
        return ()
    return (Notice(kind=NOTICE_REFLECTION_AXIS_FIRST, values={"node_nos": list(held), "next_tool": TOOL_GET_NODES}),)


__all__ = ["AXIS_CHARS_CAP", "AxisCarriage", "AxisRow", "CarriedAxes", "ReflectionAxis", "axis_first_notices"]
