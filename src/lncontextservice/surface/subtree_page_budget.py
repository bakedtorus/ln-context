"""Subtree page overflow: explicit detail omissions, never an oversized success."""

from __future__ import annotations

import json
import logging
from typing import Any, Dict

from lncontext.interface_text import TOOL_GET_NODES, TOOL_GET_SUBTREE
from lncontextservice.surface.request_shape import argument_refusal
from lncontextservice.surface.surface_rejection import SurfaceRejection

logger = logging.getLogger(__name__)


def _size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def _omit(target: Dict[str, Any], field: str, count_key: str = "") -> None:
    value = target.pop(field)
    target.setdefault("omitted_fields", []).append(field)
    if count_key:
        target[count_key] = len(value)


def fit_page(payload: Dict[str, Any], char_max: int) -> None:
    """Fit the final wire result, including its already sealed continuation.

    Only details may be omitted; coordinates, state and closure evidence stay.
    The caller has already moved excess rows to the next page. Omissions never
    change the traversal position, row count or completion of that traversal.
    """
    if _size(payload) <= char_max:
        return
    for field, count_key in (
        ("followup_nos", "followup_count"),
        ("anomalies", "anomaly_count"),
        ("summary_text", "summary_char_count"),
    ):
        for row in payload["rows"]:
            if field in row and row[field]:
                _omit(row, field, count_key)
                row["next_tool"] = TOOL_GET_NODES
                if _size(payload) <= char_max:
                    _logged(payload, char_max)
                    return
        # Anomalies also occur at page level, including filtered-out nodes.
        if field == "anomalies" and payload.get(field):
            _omit(payload, field, "anomaly_count")
            payload["next_tool"] = TOOL_GET_SUBTREE
            if _size(payload) <= char_max:
                _logged(payload, char_max)
                return
    _logged(payload, char_max)
    required = _size(payload)
    raise SurfaceRejection(
        TOOL_GET_SUBTREE,
        argument_refusal("subtree_page_too_small", "char_max", {"min": required}, char_max),
    )


def _logged(payload: Dict[str, Any], char_max: int) -> None:
    logger.debug(
        "subtree page compacted — char_max %d, actual %d, omitted %s, "
        "row omissions %s, next cursor %r",
        char_max,
        _size(payload),
        payload.get("omitted_fields", []),
        [(row["node_no"], row.get("omitted_fields", []))
         for row in payload["rows"]],
        payload.get("next_cursor_text"),
    )
