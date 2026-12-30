"""The main work chain section of the resupply after a compaction.

The section names the chain the session was working on and tells the session to read it whole with the store's tool:
the whole chain is not put into the hook's output, nor into a file. Three forms:

* a chain: a header line saying why it was chosen, one line per node from the generation to its end (two spaces deeper
  per depth, ``[number] stage — summary``), and the line naming the ``node_nos`` to pass to
  ``get_work_chain_omitting_bodies_in_context``;
* no writes: the session has no node in the store yet;
* no concept: none of the session's last writes stands under a concept.

Module boundary: a body read context and a :class:`~lncontextservice.hooks.main_work_chain.MainWorkChain` in, a text
out; the wording is the catalog's ``hook.supply.main_chain_*``.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List

from lncontext.body.body_context import BodyContext
from lncontext.interface_text import text
from lncontextservice.hooks.main_work_chain import MainWorkChain

# One depth of the chain's lines.
INDENT = "  "


def main_chain_section(ctx: BodyContext, chosen: MainWorkChain) -> str:
    """The section for *chosen* — one of its three forms."""
    if not chosen.written_nos:
        return text("hook.supply.main_chain_no_writes")
    if chosen.main_concept_no is None or chosen.last_written_at is None:
        return text("hook.supply.main_chain_no_concept", window=chosen.window_count)
    end = chosen.chain_nos[-1]
    lines: List[str] = [text(
        "hook.supply.main_chain_header", concept_no=chosen.main_concept_no,
        count=chosen.concept_counts[chosen.main_concept_no], window=chosen.window_count,
        last_written=_when(chosen.last_written_at), end_no=end,
    )]
    projection = ctx.projection()
    definition = ctx.process_definition()
    for depth, no in enumerate(chosen.chain_nos):
        current = projection.current_of(no)
        if current is None:
            raise LookupError(f"node {no} on the main work chain is not current")
        tag = projection.stage_tag_of(no)
        stage = "" if tag is None else definition.name_of(tag)
        lines.append(f"{INDENT * depth}[{no}] {stage} — {current.gist}")
    lines.append(text("hook.supply.main_chain_read", tool_node_nos=list(chosen.tool_node_nos()), end_no=end))
    return "\n".join(lines)


def _when(captured_at: float) -> str:
    return datetime.fromtimestamp(captured_at, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


__all__ = ["INDENT", "main_chain_section"]
