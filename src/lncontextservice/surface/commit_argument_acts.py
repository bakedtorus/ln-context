"""What each argument of the four commit tools does to other nodes, and so how its role is judged.

One act is judged the same whichever tool does it. A commit argument that only builds the new node, or draws the new
node's own relations, is judged with the new node's stage. One that changes another node's state is judged as the tool
of that act judges it:

* an :data:`ACT_NODE_WRITE` argument (a takeover of a reflection, a replacement, a coverage report) — that tool judges
  the stage with no exemption, so a commit that carries one is not a new reproduction;
* an :data:`ACT_DESIGN` argument (taking over legacy work) — that tool is the designer's, so the commit is too.

:data:`COMMIT_ARGUMENT_ACTS` names every argument the commit shapes declare; a gate test fails when the shapes declare
one this table does not name, so a new argument cannot pass by unjudged.

Module boundary: a leaf over an accepted request; the write surface calls it and it calls nothing.
"""

from __future__ import annotations

from typing import Mapping, Tuple

from lncontextservice.surface.request_shape import AcceptedRequest

ACT_NEW_NODE = "new_node"
ACT_NODE_WRITE = "node_write"
ACT_DESIGN = "design"

TAKEN_OVER_ARGUMENT = "taken_over_nos"

COMMIT_ARGUMENT_ACTS: Mapping[str, str] = {
    "draft_no": ACT_NEW_NODE,
    "parent_no": ACT_NEW_NODE,
    "summary_text": ACT_NEW_NODE,
    "body_text": ACT_NEW_NODE,
    "stage_name": ACT_NEW_NODE,
    "author_text": ACT_NEW_NODE,
    "cited_nos": ACT_NEW_NODE,
    "sibling_complement_nos": ACT_NEW_NODE,
    "decision_fit_by_no": ACT_NEW_NODE,
    "decision_relevance_tag": ACT_NEW_NODE,
    "relevance_decision_no": ACT_NEW_NODE,
    # The same session's own node, written within the hour.
    "supersedes_own_recent_no": ACT_NEW_NODE,
    "followed_up_reflection_nos": ACT_NODE_WRITE,
    "replacement_reason_no": ACT_NODE_WRITE,
    "covers_parent_tag": ACT_NODE_WRITE,
    "remaining_sibling_nos": ACT_NODE_WRITE,
    TAKEN_OVER_ARGUMENT: ACT_DESIGN,
}
_LISTS = frozenset({"followed_up_reflection_nos", "remaining_sibling_nos"})


def may_reproduce(request: AcceptedRequest) -> bool:
    """Whether the commit may be a new reproduction — no argument of it changes another node's state."""
    return not any(
        bool(request.integers(name)) if name in _LISTS else request.has(name)
        for name, act in COMMIT_ARGUMENT_ACTS.items() if act == ACT_NODE_WRITE
    )


def legacy_work_taken_over(request: AcceptedRequest) -> Tuple[int, ...]:
    """The legacy work this commit takes over — the designer's act, as mark_citation_as_takeover's."""
    return request.integers(TAKEN_OVER_ARGUMENT)


__all__ = [
    "ACT_DESIGN", "ACT_NEW_NODE", "ACT_NODE_WRITE", "COMMIT_ARGUMENT_ACTS", "TAKEN_OVER_ARGUMENT",
    "legacy_work_taken_over", "may_reproduce",
]
