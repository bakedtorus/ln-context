"""The request vocabulary the store's owner process and its clients both read."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

REQUEST_META = "ln-context/request"
# The key of a tool answer that names the caller's context.
CLIENT_CONTEXT_KEY = "client_context"
# The first send of a repeated request is older than the time a repetition is accepted; nothing was run.
ERROR_OPERATION_EXPIRED = "operation_expired"
RECEIPT_TOOLS = frozenset({
    "create_draft", "discard_draft", "commit_draft", "modify_and_commit_draft",
    "commit_draft_as_verdict", "modify_and_commit_draft_as_verdict",
    "move_subtree_if_none_resolved", "move_leaf_to_other_stage",
    "move_concept_subtree", "supersede_node_by_newer_leaf",
    "split_node_by_chunks",
    "mark_citation_as_reflection_followup",
    # 일의 판단 원장을 쓰는 문 넷.
    "claim_parent_coverage", "set_node_priority", "defer_node_until",
    "cancel_node_deferral",
    # 처분의 문 둘.
    "close_node_as_legacy", "mark_citation_as_takeover",
    # 프로젝트 사이 메시지 보내기 — 보낸 함에 한 줄을 쓴다.
    "send_project_message",
    # 명사·컨셉의 전용 문 넷 — 초안을 열거나 확정한다.
    "create_noun_draft", "modify_and_commit_noun_draft", "create_concept_draft", "modify_and_commit_concept_draft",
})
# 호출 하나를 오래 붙드는 문 — 이름 → 그 문이 붙드는 가장 긴 초. 표면 목록은 이 문을 호출 경계로 감싸지
# 않는다.
WAITING_TOOL_CEILING_SECONDS: Mapping[str, int] = {
    # 프로젝트 메시지의 기다림 — Codex의 도구 기본 시한 60초 아래.
    "wait_for_project_message": 50,
}


def request_digest(method: str, arguments: Mapping[str, Any]) -> str:
    data = json.dumps({"method": method, "arguments": dict(arguments)},
                      ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()

