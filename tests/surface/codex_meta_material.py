"""The ``_meta`` a real Codex app server (codex-cli 0.159.3) sent with ``tools/call`` — the material of the call
attribution tests: one call of the parent thread and one of a thread it spawned, as the server received them.
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List

RECORDED = Path(__file__).resolve().parents[1] / "fixtures" / "host_events" / "codex_mcp_meta" / "requests.jsonl"


@dataclass(frozen=True)
class CodexMeta:
    """한 실행의 부모 호출 ``_meta`` 와 자식 호출 ``_meta``."""

    parent: Dict[str, Any]
    child: Dict[str, Any]

    @property
    def session(self) -> str:
        return str(self.parent["sessionId"])

    @property
    def child_thread(self) -> str:
        return str(self.child["threadId"])

    def parent_key(self) -> str:
        return f"codex:{self.session}"

    def child_key(self) -> str:
        return f"codex:{self.session}/agent:{self.child_thread}"

    def parent_meta(self) -> Dict[str, Any]:
        return copy.deepcopy(self.parent)

    def child_meta(self) -> Dict[str, Any]:
        return copy.deepcopy(self.child)


def recorded_codex_meta() -> CodexMeta:
    """원자료의 ``tools/call`` ``_meta`` 둘 — 부모(threadId == sessionId)와 자식."""
    calls: List[Dict[str, Any]] = []
    for line in RECORDED.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        if record.get("method") == "tools/call":
            calls.append(record["msg"]["params"]["_meta"])
    parents = [one for one in calls if one["threadId"] == one["sessionId"]]
    children = [one for one in calls if one["threadId"] != one["sessionId"]]
    assert len(parents) == 1 and len(children) == 1, (len(parents), len(children))
    meta = CodexMeta(parents[0], children[0])
    assert meta.child["sessionId"] == meta.session
    return meta


__all__ = ["CodexMeta", "RECORDED", "recorded_codex_meta"]
