"""문마다의 접근 태그 — 읽기 열여섯 · 쓰기 스물셋이 카탈로그의 정본이다."""

from __future__ import annotations

import pytest

from lncontext.interface_text import SCOPE_READ, SCOPE_TOKENS, SCOPE_WRITE
from lncontextservice.surface.tool_catalog import ToolSpec, default_catalog, tool_access_tags

READ_TOOLS = frozenset({
    "retrieve_nodes", "get_nodes", "get_subtree", "get_unresolved_leaves",
    "get_changelog_of_node", "get_node_revision", "get_links_around_nodes",
    "get_changelog_during_period", "get_recovery_merge", "get_recovery_origin", "get_upstream_report",
    "get_work_chain_omitting_bodies_in_context",
    "rehearse_recovery_merge",
    # 쓰기 집합은 node 를 안 바꾸는 제 세션의 운용 상태다.
    "declare_roles",
    # 밀린 일 조회.
    "get_waiting_work",
    # 프로젝트 사이 메시지 읽기 — 상대를 읽기 전용으로 읽는다.
    "get_project_messages",
    # 프로젝트 사이 메시지 기다림 — 상대를 읽기 전용으로 읽는다.
    "wait_for_project_message",
    # 안 읽은 프로젝트 메시지 — 우편함과 자기 읽음 표시를 읽는다.
    "get_unread_project_messages",
})
WRITE_TOOLS = frozenset({
    "create_draft", "discard_draft", "commit_draft", "commit_draft_as_verdict",
    "modify_and_commit_draft", "modify_and_commit_draft_as_verdict",
    "supersede_node_by_newer_leaf", "split_node_by_chunks", "move_leaf_to_other_stage",
    "move_subtree_if_none_resolved", "mark_citation_as_reflection_followup",
    "move_concept_subtree",
    "export_to_backup", "plan_recovery_merge",
    "decide_recovery_bundle", "apply_recovery_merge",
    "claim_parent_coverage", "set_node_priority", "defer_node_until",
    "cancel_node_deferral",
    "close_node_as_legacy", "mark_citation_as_takeover",
    # 프로젝트 사이 메시지 보내기 — 자기 보낸 함에 쓴다.
    "send_project_message",
    # 명사·컨셉의 전용 문 넷.
    "create_noun_draft", "modify_and_commit_noun_draft", "create_concept_draft", "modify_and_commit_concept_draft",
})


def test_every_catalog_tool_carries_an_access_tag_in_the_vocabulary() -> None:
    catalog = default_catalog()
    assert len(catalog) == 45
    for spec in catalog:
        assert spec.access_tag in SCOPE_TOKENS, spec.name


def test_the_read_and_write_sets_are_exactly_the_decided_ones() -> None:
    tags = tool_access_tags()
    assert frozenset(name for name, tag in tags.items() if tag == SCOPE_READ) == READ_TOOLS
    assert frozenset(name for name, tag in tags.items() if tag == SCOPE_WRITE) == WRITE_TOOLS
    assert len(READ_TOOLS) == 18 and len(WRITE_TOOLS) == 27


def test_a_tool_without_a_valid_access_tag_does_not_stand() -> None:
    spec = default_catalog()[0]
    with pytest.raises(TypeError):
        ToolSpec(spec.name, spec.description, spec.shape, spec.call)  # type: ignore[call-arg]
    with pytest.raises(ValueError):
        ToolSpec(spec.name, spec.description, spec.shape, spec.call, access_tag="admin")


def test_the_access_tag_is_not_advertised() -> None:
    for spec in default_catalog():
        assert "access_tag" not in spec.advertised()
