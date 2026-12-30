"""A direct write runs the write op without a request: no receipt row, no request_recovery.

The direct conversation server (the stdio entry point's and Hermes' direct doors) calls the receipt tools without a
request; a response it lost is confirmed by reading the nodes again. Nothing is written under a profile home either,
and an MCP host that sends the old request metadata is refused with request_recovery_unsupported instead of being
keyed by a journal that no longer exists.
"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Dict

from surface_stage import SurfaceStage

from lncontextservice.surface.refusal_manual import case_paragraph
from lncontextservice.access.request_wire import REQUEST_META
from lncontextservice.surface.mcp_server import build_conversation_server


def _call(server: Any, name: str, arguments: Dict[str, Any], meta: Dict[str, Any] | None = None) -> Dict[str, Any]:
    params: Dict[str, Any] = {"name": name, "arguments": arguments}
    if meta is not None:
        params["_meta"] = meta
    answer = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})
    return json.loads(answer["result"]["content"][0]["text"])


def _receipts(path: str) -> int:
    with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as connection:
        return int(connection.execute("SELECT COUNT(*) FROM request_outcome").fetchone()[0])


def _draft() -> Dict[str, Any]:
    return {"summary_text": "direct write", "body_text": "a direct write without a receipt.",
            "stage_name": "generation", "parent_no": 0}


def test_a_direct_create_and_commit_leave_no_receipt_and_no_request_recovery(tmp_path: Path) -> None:
    path = str(tmp_path / "store.sqlite3")
    stage = SurfaceStage(path)
    home_before = sorted(os.listdir(Path.home()))
    try:
        server = build_conversation_server(stage.assembly, "session-direct")
        assert _call(server, "declare_roles", {"role_names": ["designer"]})["ok"]
        drafted = _call(server, "create_draft", _draft())
        assert drafted["ok"], drafted
        assert "request_recovery" not in drafted
        commit = drafted["result"]["commit_calls"]["commit_draft"]["arguments"]
        committed = _call(server, "commit_draft", commit)
        assert committed["ok"], committed
        assert "request_recovery" not in committed
        assert _receipts(path) == 0
    finally:
        stage.close()
    assert sorted(os.listdir(Path.home())) == home_before


def test_the_old_request_metadata_is_refused_on_a_direct_store(tmp_path: Path) -> None:
    path = str(tmp_path / "store.sqlite3")
    stage = SurfaceStage(path)
    try:
        server = build_conversation_server(stage.assembly, "session-direct")
        refused = _call(server, "create_draft", _draft(), meta={REQUEST_META: {"request_id": "old-client"}})
        assert refused["ok"] is False
        # 요청 증거의 거절도 거절 값객체로 선다 — 그 증거 코드는 경우 이름이자 reason_tag다.
        (fault,) = refused["rejection"]["faults"]
        assert fault["code"] == "NOT_RECOVERABLE"
        assert fault["reason_tag"] == "request_recovery_unsupported"
        assert fault["manual_text"] == case_paragraph("request_recovery_unsupported")
        assert _receipts(path) == 0
    finally:
        stage.close()
