"""upstream_selection — the upstream design of one node, closed over parent axes and citations.

:func:`select_upstream` takes one node and the material the caller read in one read transaction
(:class:`UpstreamMaterial` — explicit callables, no store), and answers the selection list of the report that
``get_upstream_report`` gives a reviewer:

* the designated node first;
* going up its current parent axis to the generation, every design-stage node on the way (the work nodes between —
  in the default chain implementation, integration, reflection — are passed through, not selected);
* the cited nodes of those three stages that the designated node or a node of its parent axis cites — one step:
  a node reached only through a citation stands as an entry but is not expanded, so neither its
  parent axis nor its own citations are followed; a node reached on a parent axis is expanded, even when a citation
  reached it first — a ground shared by two nodes stands once, with every path that reached it;
* a superseded node stays, with its successor named; the successor is added as an entry of its own, and nothing below
  it is followed;
* a deleted node stays, marked, and is not followed.

A cited node outside the three stages (implementation, reflection, the storehouse stages) is not followed; its number
stays in the citing entry's ``cited_outside_scope_nos`` so nothing drops silently. No relation is guessed: what is not
an explicit parent or citation edge is not selected.

The order is (depth from the designated node, stage rank, node number) — the same material gives the same list.

★**The stage axis is the store's, not the default chain's**: the work stages and the design stages arrive
in :class:`UpstreamMaterial` as the caller computed them from the store's transition table
(:class:`~lncontext.body.stage_work.StageWork`), so a domain whose stages are named otherwise (``컨셉``·``구조설계``·
``동작설계``) selects the same way. This module names no stage.

Module boundary: the standard library only.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

# How an entry was reached.
VIA_DESIGNATED = "designated"
VIA_PARENT = "parent_axis"
VIA_CITATION = "citation"
VIA_SUCCESSOR = "successor"

ROOT_NO = 0


@dataclass(frozen=True)
class UpstreamMaterial:
    """What the selection reads, as the caller read it in one transaction.

    ``parent_of(n)`` — the current parent (``None`` or 0 at the root); ``stage_of(n)`` — the current stage tag
    (``None`` for a number never issued); ``citations_of(n)`` — ``(cited_no, cited_revision_ordinal)`` pairs;
    ``successor_of(n)`` — the node that superseded *n*, or ``None``; ``is_deleted(n)``. ``work_stages`` — the store's
    work axis in chain order (where a designated node must stand, and the stage rank); ``design_stages`` — the stages
    the report collects.
    """

    parent_of: Callable[[int], Optional[int]]
    stage_of: Callable[[int], Optional[str]]
    citations_of: Callable[[int], Sequence[Tuple[int, int]]]
    successor_of: Callable[[int], Optional[int]]
    is_deleted: Callable[[int], bool]
    work_stages: Tuple[str, ...]
    design_stages: Tuple[str, ...]


@dataclass(frozen=True)
class SelectionPath:
    """One way an entry was reached: ``via`` one of the VIA_* tokens, from ``from_no``; a citation carries the
    revision ordinal that was cited."""

    via: str
    from_no: Optional[int]
    cited_revision_ordinal: Optional[int] = None


@dataclass
class UpstreamEntry:
    node_no: int
    stage_tag: str
    depth: int
    paths: List[SelectionPath] = field(default_factory=list)
    superseded_by_no: Optional[int] = None
    deleted_flag: bool = False
    cited_outside_scope_nos: List[int] = field(default_factory=list)

    def cited_revision_ordinals(self) -> Tuple[int, ...]:
        """The distinct revision ordinals the citations that reached this entry cited, in order."""
        found: List[int] = []
        for path in self.paths:
            ordinal = path.cited_revision_ordinal
            if ordinal is not None and ordinal not in found:
                found.append(ordinal)
        return tuple(sorted(found))


class NotOnWorkAxis(ValueError):
    """The designated node is not on the store's work axis (its stage and the axis are carried)."""

    def __init__(self, node_no: int, stage_tag: Optional[str], work_stages: Tuple[str, ...]) -> None:
        super().__init__(
            f"node {node_no} stands at stage {stage_tag!r}, not on the work axis {list(work_stages)}"
        )
        self.node_no = node_no
        self.stage_tag = stage_tag
        self.work_stages = work_stages


def select_upstream(designated: int, material: UpstreamMaterial) -> Tuple[UpstreamEntry, ...]:
    """The selection list for *designated* (module doc); :class:`NotOnWorkAxis` off the work axis."""
    stage = material.stage_of(designated)
    if stage not in material.work_stages:
        raise NotOnWorkAxis(designated, stage, material.work_stages)
    rank = {tag: order for order, tag in enumerate(material.work_stages)}
    entries: Dict[int, UpstreamEntry] = {}
    passed: Dict[int, int] = {}  # work nodes the parent axis went through, not selected: number -> depth
    queue: deque[Tuple[int, int, bool]] = deque()  # (node, depth, expand)
    expanded: set[int] = set()  # entries queued to follow their parent axis and citations

    def reach(node: int, depth: int, path: SelectionPath, *, expand: bool = True) -> None:
        if node in entries:
            if path not in entries[node].paths:
                entries[node].paths.append(path)
            entry = entries[node]
            # A node a citation or a supersession reached first is expanded once a parent axis reaches it too, superseded
            # or not — as when the parent axis reached it first.
            if expand and node not in expanded and not entry.deleted_flag:
                expanded.add(node)
                queue.append((node, entry.depth, True))
            return
        node_stage = material.stage_of(node)
        if node_stage is None:
            return
        entry = UpstreamEntry(node, node_stage, depth, [path])
        entries[node] = entry
        if material.is_deleted(node):
            entry.deleted_flag = True
            return
        successor = material.successor_of(node)
        if successor is not None:
            entry.superseded_by_no = successor
            reach(successor, depth + 1, SelectionPath(VIA_SUCCESSOR, node), expand=False)
        if expand:
            expanded.add(node)
            queue.append((node, depth, True))

    reach(designated, 0, SelectionPath(VIA_DESIGNATED, None))
    while queue:
        node, depth, _ = queue.popleft()
        _expand(node, depth, material, entries, passed, queue, reach)
    return tuple(sorted(entries.values(), key=lambda entry: (
        entry.depth, rank.get(entry.stage_tag, len(rank)), entry.node_no)))


def parent_axis(
    designated: int, parent_of: Callable[[int], Optional[int]], stage_of: Callable[[int], Optional[str]],
    design_stages: Sequence[str], work_stages: Sequence[str],
) -> Tuple[int, ...]:
    """The design nodes above *designated* on its current parent axis, nearest first — no citation is followed.

    The parent-axis part of :func:`select_upstream` alone: the same nodes, read by key one parent at a time,
    up to the first node that is off the work axis (the generation and the root).
    """
    found: List[int] = []
    seen = {designated}
    node = parent_of(designated)
    while node is not None and node != ROOT_NO and node not in seen:
        seen.add(node)
        stage = stage_of(node)
        if stage in design_stages:
            found.append(node)
        elif stage not in work_stages:
            break
        node = parent_of(node)
    return tuple(found)


def _expand(node: int, depth: int, material: UpstreamMaterial, entries: Dict[int, UpstreamEntry],
            passed: Dict[int, int], queue: "deque[Tuple[int, int, bool]]",
            reach: Callable[..., None]) -> None:
    parent = material.parent_of(node)
    if parent is not None and parent != ROOT_NO:
        parent_stage = material.stage_of(parent)
        path = SelectionPath(VIA_PARENT, node)
        if parent_stage in material.design_stages:
            reach(parent, depth + 1, path)
        elif parent_stage in material.work_stages and parent not in passed and parent not in entries:
            # A work node between the designated node and its design: gone through, not selected.
            passed[parent] = depth + 1
            queue.append((parent, depth + 1, True))
    entry = entries.get(node)
    if entry is None:
        return  # a passed-through work node: its citations are not the designated node's nor a design's
    for cited, ordinal in material.citations_of(node):
        if material.stage_of(cited) in material.design_stages:
            # One step: a cited design stands but is not expanded.
            reach(cited, depth + 1, SelectionPath(VIA_CITATION, node, ordinal), expand=False)
        elif cited not in entry.cited_outside_scope_nos:
            entry.cited_outside_scope_nos.append(cited)


__all__ = ["NotOnWorkAxis", "SelectionPath", "UpstreamEntry", "UpstreamMaterial", "VIA_CITATION",
           "VIA_DESIGNATED", "VIA_PARENT", "VIA_SUCCESSOR", "parent_axis", "select_upstream"]
