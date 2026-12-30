"""Lossless structured-text rendering and slim envelopes for spooled agy MCP responses.

Pure module (no filesystem or process I/O): converts large (>7,000B) JSON responses of the seven
essential ln-context tools into compact, lossless structured text without JSON escaping overhead,
splits oversized text into multiple ``systemMessage`` chunks under the measured ceiling (프로브),
and builds the slim MCP tool response envelope carrying ``delivered_via``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

SPOOL_STEP_MAX_CHARS = 24_000
DELIVERED_VIA_TAG = "agy_pre_invocation_inject"
BRIDGE_TOOLS: frozenset[str] = frozenset({
    "declare_roles",
    "get_nodes",
    "retrieve_nodes",
    "create_draft",
    "get_upstream_report",
    "get_work_chain_omitting_bodies_in_context",
    "get_node_revision",
})

_INLINE_NOTE = (
    "Full structured response was spooled for lossless inline delivery via PreInvocation systemMessage "
    "before your next model call; read the injected [ln_context:<tool>] system message."
)


def _compact_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _append_notices(lines: list[str], notices: Any, heading: str = "Notices") -> None:
    if not isinstance(notices, list) or not notices:
        return
    lines.append(f"### {heading}")
    for notice in notices:
        if isinstance(notice, Mapping):
            kind = notice.get("kind_tag", "notice")
            rest = {k: v for k, v in notice.items() if k != "kind_tag"}
            detail = f" {_compact_json(rest)}" if rest else ""
            lines.append(f"- [{kind}]{detail}")
        else:
            lines.append(f"- {notice}")


def _append_citations(lines: list[str], citations: Any) -> None:
    if not isinstance(citations, list) or not citations:
        return
    lines.append("Citations:")
    for cit in citations:
        if not isinstance(cit, Mapping):
            lines.append(f"- {cit}")
            continue
        meta_parts: list[str] = [f"#{cit.get('cited_no')}"]
        for key in ("stage_tag", "state_tag", "reliability_level_tag", "body_state"):
            val = cit.get(key)
            if val:
                meta_parts.append(f"{key}={val}")
        if cit.get("cited_revision_ordinal") is not None:
            meta_parts.append(f"rev={cit['cited_revision_ordinal']}")
        if cit.get("adopted_by_nos"):
            meta_parts.append(f"adopted_by={cit['adopted_by_nos']}")
        header = " ".join(meta_parts)
        summary = cit.get("summary_text")
        lines.append(f"- {header}" + (f" | {summary}" if summary else ""))
        text = cit.get("text")
        if isinstance(text, str) and text:
            lines.append(f"  {text}")


def _append_node_state(lines: list[str], state: Any) -> None:
    if not isinstance(state, Mapping) or not state:
        return
    parts: list[str] = []
    for key in (
        "work_state_tag", "priority_tag", "blocking_nos", "coverage_claim", "closing",
        "decision_relevance", "outside_open_count", "complements", "cited_nos", "citing_nos",
        "child_nos", "predecessor_nos", "followup_nos", "grounds_of", "related_nos",
    ):
        val = state.get(key)
        if val not in (None, [], {}, False):
            parts.append(f"{key}={_compact_json(val)}")
    if parts:
        lines.append("State: " + "; ".join(parts))


def _append_node_block(
    lines: list[str],
    node: Mapping[str, Any],
    *,
    parent_summaries: Mapping[str, Any] | None = None,
    prefix: str = "##",
) -> None:
    node_no = node.get("node_no")
    stage = node.get("stage_tag", "")
    summary = node.get("summary_text", "")
    header = f"{prefix} #{node_no}" + (f" [{stage}]" if stage else "") + (f" {summary}" if summary else "")
    lines.append(header)
    meta: list[str] = []
    parent_no = node.get("current_parent_no")
    if parent_no is not None:
        meta.append(f"parent={parent_no}")
    parent_summary = node.get("parent_summary_text")
    if not parent_summary and parent_summaries and parent_no is not None:
        parent_key = str(parent_no).rstrip("ovfclt")
        parent_summary = parent_summaries.get(parent_key)
    if parent_summary:
        meta.append(f"parent_summary={parent_summary!r}")
    for key in (
        "parent_state", "reliability_level_tag", "adopted_by_nos", "close_basis",
        "body_state", "revision_ordinal", "body_carrier_no", "body_chars_shown", "body_chars_total",
        "origin_tag",
    ):
        val = node.get(key)
        if val not in (None, [], ""):
            meta.append(f"{key}={_compact_json(val) if isinstance(val, (list, dict)) else val}")
    if meta:
        lines.append("Meta: " + ", ".join(meta))
    body = node.get("body_text")
    if isinstance(body, str) and body:
        lines.append(body)
    _append_citations(lines, node.get("citations"))
    _append_notices(lines, node.get("notices"), heading="Node notices")
    _append_node_state(lines, node.get("node_state"))


def _append_grouped_hits(
    lines: list[str],
    groups: Any,
    parent_summaries: Mapping[str, Any] | None = None,
) -> None:
    if not isinstance(groups, list) or not groups:
        return
    lines.append("### Nodes by parent")
    for group in groups:
        if not isinstance(group, Mapping):
            lines.append(f"- {group}")
            continue
        parent_no = group.get("parent_no")
        p_sum = group.get("parent_summary_text")
        if not p_sum and parent_summaries and parent_no is not None:
            p_sum = parent_summaries.get(str(parent_no).rstrip("ovfclt"))
        lines.append(f"- parent={parent_no}" + (f" ({p_sum})" if p_sum else ""))
        members = group.get("members")
        if isinstance(members, list):
            for member in members:
                if isinstance(member, Mapping):
                    m_no = member.get("node_no")
                    m_stage = member.get("stage_tag", "")
                    m_sum = member.get("summary_text", "")
                    close = member.get("close_basis")
                    extra = f" close={close}" if close else ""
                    lines.append(f"  - #{m_no} [{m_stage}]{extra} {m_sum}")
                else:
                    lines.append(f"  - {member}")


def _append_unconfirmed(lines: list[str], nodes: Any) -> None:
    if not isinstance(nodes, list) or not nodes:
        return
    lines.append("### Unconfirmed nodes")
    for node in nodes:
        if isinstance(node, Mapping):
            lines.append(
                f"- #{node.get('node_no')} [{node.get('stage_tag', '')}] "
                f"parent={node.get('current_parent_no')} "
                f"adopted_by={node.get('adopted_by_nos', [])} {node.get('summary_text', '')}"
            )
        else:
            lines.append(f"- {node}")


def _append_signposts(lines: list[str], signposts: Any) -> None:
    if not isinstance(signposts, list) or not signposts:
        return
    lines.append("### Signposts")
    for signpost in signposts:
        lines.append(f"- {_compact_json(signpost)}")


def _append_axes(lines: list[str], result: Mapping[str, Any]) -> None:
    axes = result.get("reflection_axes")
    if isinstance(axes, list) and axes:
        lines.append("### Reflection axes")
        for axis in axes:
            lines.append(f"- {_compact_json(axis)}")
    axis_nodes = result.get("axis_nodes")
    if isinstance(axis_nodes, list) and axis_nodes:
        lines.append("### Axis nodes")
        for node in axis_nodes:
            if isinstance(node, Mapping):
                _append_node_block(lines, node, prefix="####")


def _render_declare_roles(result: Mapping[str, Any]) -> str:
    lines = ["[ln_context:declare_roles]"]
    for key in (
        "role_names", "writing_stage_names", "confronting_stage_names",
        "todo_stage_names", "changed_flag", "role_policy",
    ):
        if key in result:
            lines.append(f"{key}: {_compact_json(result[key])}")
    _append_notices(lines, result.get("notices"))
    guides = result.get("stage_guides")
    if isinstance(guides, list) and guides:
        lines.append("## Stage guides")
        for guide in guides:
            if not isinstance(guide, Mapping):
                lines.append(str(guide))
                continue
            stages = ", ".join(str(s) for s in guide.get("stage_names", ()))
            source = guide.get("source_tag", "")
            changed = guide.get("base_changed_flag")
            meta = f"source={source}" + (f", base_changed={changed}" if changed is not None else "")
            lines.append(f"### [{stages}] ({meta})")
            text = guide.get("text")
            if isinstance(text, str) and text:
                lines.append(text)
    asking = result.get("designer_asking_policy")
    if isinstance(asking, Mapping):
        lines.append(
            f"## Designer asking policy (ask_when={asking.get('ask_when')}, "
            f"approval_when={asking.get('approval_when')})"
        )
        text = asking.get("text")
        if isinstance(text, str) and text:
            lines.append(text)
    return "\n".join(lines)


def _render_get_nodes(result: Mapping[str, Any]) -> str:
    lines = ["[ln_context:get_nodes]"]
    counts = [
        f"{key}={result[key]}"
        for key in ("asked_count", "current_count", "deleted_count", "absent_count", "folded_count")
        if key in result
    ]
    if counts:
        lines.append("Counts: " + ", ".join(counts))
    if "node_nos" in result:
        lines.append(f"node_nos: {_compact_json(result['node_nos'])}")
    if result.get("project_coordinate"):
        lines.append(f"project_coordinate: {_compact_json(result['project_coordinate'])}")
    parent_summaries = result.get("parent_summaries_by_no")
    parent_map = parent_summaries if isinstance(parent_summaries, Mapping) else None
    entries = result.get("entries")
    if isinstance(entries, list):
        for entry in entries:
            if not isinstance(entry, Mapping):
                lines.append(str(entry))
                continue
            kind = entry.get("kind_tag")
            if kind == "current" and isinstance(entry.get("item"), Mapping):
                _append_node_block(lines, entry["item"], parent_summaries=parent_map)
            else:
                lines.append(f"## #{entry.get('node_no')} [{kind}] {_compact_json(entry)}")
    _append_axes(lines, result)
    _append_notices(lines, result.get("notices"))
    return "\n".join(lines)


def _append_similarity_report(lines: list[str], report: Mapping[str, Any]) -> None:
    parent_summaries = report.get("parent_summaries_by_no")
    parent_map = parent_summaries if isinstance(parent_summaries, Mapping) else None
    for key in (
        "scope", "population", "above_threshold_count", "index_reach_no", "newest_no",
        "is_everything_flag", "incomplete_parts", "degradation", "sibling_count",
        "similar_nos", "sibling_nos", "open_reflection_nos", "upstream_nos",
        "decision_fit_nos", "already_shown_nos",
    ):
        val = report.get(key)
        if val not in (None, [], {}):
            lines.append(f"{key}: {_compact_json(val)}")
    _append_notices(lines, report.get("notices"), heading="Report notices")
    for section, title in (
        ("listed_nodes", "Listed nodes"),
        ("upstream_nodes", "Upstream nodes"),
        ("similar_nodes", "Similar nodes"),
    ):
        nodes = report.get(section)
        if isinstance(nodes, list) and nodes:
            lines.append(f"### {title}")
            for node in nodes:
                if isinstance(node, Mapping):
                    _append_node_block(lines, node, parent_summaries=parent_map, prefix="####")
                else:
                    lines.append(f"- {node}")
    _append_unconfirmed(lines, report.get("unconfirmed_nodes"))
    _append_grouped_hits(lines, report.get("nodes_by_parent"), parent_map)
    _append_signposts(lines, report.get("signposts"))


def _render_retrieve_nodes(result: Mapping[str, Any]) -> str:
    lines = ["[ln_context:retrieve_nodes]"]
    if result.get("project_coordinate"):
        lines.append(f"project_coordinate: {_compact_json(result['project_coordinate'])}")
    _append_similarity_report(lines, result)
    return "\n".join(lines)


def _render_create_draft(result: Mapping[str, Any]) -> str:
    lines = ["[ln_context:create_draft]"]
    lines.append(f"draft_no: {result.get('draft_no')} | expires_time: {result.get('expires_time')}")
    commit_calls = result.get("commit_calls")
    if isinstance(commit_calls, Mapping) and commit_calls:
        lines.append("### Commit calls")
        for tool_name, spec in commit_calls.items():
            lines.append(f"- {tool_name}: {_compact_json(spec)}")
    adopted = result.get("adopted_nodes")
    if isinstance(adopted, list) and adopted:
        lines.append("### Adopted nodes")
        for node in adopted:
            if isinstance(node, Mapping):
                _append_node_block(lines, node, prefix="####")
    _append_notices(lines, result.get("notices"))
    report = result.get("similarity_report")
    if isinstance(report, Mapping):
        lines.append("## Similarity report")
        _append_similarity_report(lines, report)
    return "\n".join(lines)


def _render_upstream_report(result: Mapping[str, Any]) -> str:
    lines = ["[ln_context:get_upstream_report]"]
    for key in (
        "report_id", "node_no", "boundary_birth", "piece_index", "entry_count",
        "complete_flag", "expires_time", "next_cursor_text", "unread_nos", "project_coordinate",
    ):
        val = result.get(key)
        if val not in (None, []):
            lines.append(f"{key}: {_compact_json(val) if isinstance(val, (list, dict)) else val}")
    _append_notices(lines, result.get("notices"))
    items = result.get("items")
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, Mapping):
                lines.append(str(item))
                continue
            tag = item.get("item_tag")
            if tag == "text":
                offset = item.get("body_offset", 0)
                cont = item.get("continued_flag", False)
                summary = item.get("summary_text", "")
                lines.append(
                    f"### #{item.get('node_no')} rev={item.get('revision_ordinal')} "
                    f"offset={offset} continued={cont}" + (f" | {summary}" if summary else "")
                )
                body = item.get("body_text")
                if isinstance(body, str) and body:
                    lines.append(body)
            else:
                lines.append(f"## Entry #{item.get('node_no')} [{item.get('stage_tag', '')}] {_compact_json(item)}")
    return "\n".join(lines)


def _render_work_chain(result: Mapping[str, Any]) -> str:
    lines = ["[ln_context:get_work_chain_omitting_bodies_in_context]"]
    for key in (
        "node_nos", "boundary_birth", "piece_index", "item_count", "known_count", "sent_count",
        "complete_flag", "expires_time", "next_cursor_text", "unread_nos",
    ):
        val = result.get(key)
        if val not in (None, []):
            lines.append(f"{key}: {_compact_json(val) if isinstance(val, (list, dict)) else val}")
    _append_notices(lines, result.get("notices"))
    items = result.get("items")
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, Mapping):
                lines.append(str(item))
                continue
            _append_node_block(lines, item)
            extra_keys = ("body_offset", "continued_flag", "successor_no", "deleted_flag", "cited_outside_scope_nos")
            extras = {k: item[k] for k in extra_keys if item.get(k) not in (None, False, [], 0)}
            if extras:
                lines.append("Chain meta: " + _compact_json(extras))
    return "\n".join(lines)


def _render_node_revision(result: Mapping[str, Any]) -> str:
    lines = ["[ln_context:get_node_revision]"]
    for key in (
        "node_no", "revision_ordinal", "revision_count", "past_flag", "verb_tag",
        "captured_time", "reason_no", "verdict_tag", "author_text", "caller_key",
        "current_coordinate", "project_coordinate",
    ):
        val = result.get(key)
        if val is not None:
            lines.append(f"{key}: {_compact_json(val) if isinstance(val, (list, dict)) else val}")
    if result.get("summary_text"):
        lines.append(f"Summary: {result['summary_text']}")
    body = result.get("body_text")
    if isinstance(body, str) and body:
        lines.append(body)
    _append_axes(lines, result)
    _append_notices(lines, result.get("notices"))
    return "\n".join(lines)


def _missing_top_notices(surface: Mapping[str, Any], result: Mapping[str, Any]) -> list[Any]:
    top = surface.get("notices")
    if not isinstance(top, list) or not top:
        return []
    inner = result.get("notices")
    if not isinstance(inner, list) or not inner:
        return list(top)
    return [item for item in top if item not in inner]


def render_tool_response_text(tool_name: str, surface: Mapping[str, Any]) -> str:
    """Render a successful ln-context surface envelope as lossless structured text."""
    result = surface.get("result")
    if not isinstance(result, Mapping):
        return f"[ln_context:{tool_name}]\n{_compact_json(surface)}"
    if tool_name == "declare_roles":
        body = _render_declare_roles(result)
    elif tool_name == "get_nodes":
        body = _render_get_nodes(result)
    elif tool_name == "retrieve_nodes":
        body = _render_retrieve_nodes(result)
    elif tool_name == "create_draft":
        body = _render_create_draft(result)
    elif tool_name == "get_upstream_report":
        body = _render_upstream_report(result)
    elif tool_name == "get_work_chain_omitting_bodies_in_context":
        body = _render_work_chain(result)
    elif tool_name == "get_node_revision":
        body = _render_node_revision(result)
    else:
        body = f"[ln_context:{tool_name}]\n{_compact_json(result)}"
    extra_notices = _missing_top_notices(surface, result)
    if not extra_notices:
        return body
    extra_lines: list[str] = []
    _append_notices(extra_lines, extra_notices, heading="Notices")
    return body + "\n" + "\n".join(extra_lines)


def split_into_steps(text: str, max_chars: int = SPOOL_STEP_MAX_CHARS) -> tuple[str, ...]:
    """Split *text* cleanly into ``systemMessage`` chunks each within *max_chars*."""
    if max_chars <= 0:
        raise ValueError(f"max_chars must be positive, got {max_chars}")
    if len(text) <= max_chars:
        return (text,)
    # Reserve space for the "[part X/Y]\n" prefix.
    budget = max(max_chars - 24, 1)
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for line in text.splitlines(keepends=True):
        if len(line) > budget:
            if current:
                chunks.append("".join(current).rstrip("\n"))
                current, current_len = [], 0
            for start in range(0, len(line), budget):
                chunks.append(line[start : start + budget].rstrip("\n"))
            continue
        if current_len + len(line) > budget and current:
            chunks.append("".join(current).rstrip("\n"))
            current, current_len = [line], len(line)
        else:
            current.append(line)
            current_len += len(line)
    if current:
        chunks.append("".join(current).rstrip("\n"))
    total = len(chunks)
    if total == 1:
        return (chunks[0],)
    return tuple(f"[part {idx}/{total}]\n{part}" for idx, part in enumerate(chunks, start=1))


def build_slim_envelope(
    tool_name: str, surface: Mapping[str, Any], step_count: int
) -> dict[str, Any]:
    """Build a compact (<8KB) MCP surface envelope preserving key structural metadata."""
    result = surface.get("result")
    slim_result: dict[str, Any] = {}
    if isinstance(result, Mapping):
        if tool_name == "declare_roles":
            for key in (
                "role_names", "writing_stage_names", "confronting_stage_names",
                "todo_stage_names", "changed_flag", "role_policy",
            ):
                if key in result:
                    slim_result[key] = result[key]
            guides = result.get("stage_guides")
            if isinstance(guides, list):
                slim_result["stage_guides_count"] = len(guides)
            if "designer_asking_policy" in result:
                slim_result["has_designer_asking_policy"] = True
        elif tool_name == "get_nodes":
            for key in ("asked_count", "current_count", "deleted_count", "absent_count", "folded_count", "node_nos"):
                if key in result:
                    slim_result[key] = result[key]
        elif tool_name == "retrieve_nodes":
            for key in (
                "population", "above_threshold_count", "index_reach_no", "newest_no",
                "is_everything_flag", "similar_nos", "already_shown_nos",
            ):
                if key in result:
                    slim_result[key] = result[key]
        elif tool_name == "create_draft":
            for key in ("draft_no", "expires_time", "commit_calls"):
                if key in result:
                    slim_result[key] = result[key]
            report = result.get("similarity_report")
            if isinstance(report, Mapping) and "decision_fit_nos" in report:
                slim_result["decision_fit_nos"] = report["decision_fit_nos"]
        elif tool_name in ("get_upstream_report", "get_work_chain_omitting_bodies_in_context"):
            for key in (
                "report_id", "node_no", "node_nos", "piece_index", "entry_count", "item_count",
                "known_count", "sent_count", "complete_flag", "next_cursor_text", "expires_time", "unread_nos",
            ):
                if key in result:
                    slim_result[key] = result[key]
        elif tool_name == "get_node_revision":
            for key in ("node_no", "revision_ordinal", "revision_count", "past_flag", "verb_tag", "summary_text"):
                if key in result:
                    slim_result[key] = result[key]
        notices = result.get("notices")
        if isinstance(notices, list) and notices:
            slim_result["notice_kinds"] = [
                n.get("kind_tag") for n in notices if isinstance(n, Mapping) and "kind_tag" in n
            ]
    envelope: dict[str, Any] = {
        "ok": True,
        "delivered_via": DELIVERED_VIA_TAG,
        "spool_steps": step_count,
        "notice": _INLINE_NOTE,
        "result": slim_result,
    }
    top_notices = surface.get("notices")
    if isinstance(top_notices, list) and top_notices:
        envelope["notices"] = list(top_notices)
    if "client_context" in surface:
        envelope["client_context"] = surface["client_context"]
    return envelope
