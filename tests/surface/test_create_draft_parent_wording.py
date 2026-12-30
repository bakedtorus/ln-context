"""create_draft 의 parent_no 설명 문면.

부모를 고르는 순간에 에이전트가 읽는 자리는 이 인자 설명이다. 설명은 부모를 «이 node 가
specifies·tests·reviews 하는 node» 로 말하고, 함께 쓰는 초안이 걸린 자리가 아니라고 적는다.
옛 구절 «the node this one derives from» 은 create_draft 설명에 남지 않는다(확정 문들의
parent_no 줄은 초안이 이미 고른 부모를 다시 받는 자리라 그대로다).
"""

from __future__ import annotations

from lncontextservice.surface.tool_catalog import default_catalog

NEW_PHRASE = (
    "the node this one specifies, tests or reviews — not the node where drafts written "
    "alongside it hang"
)
OLD_PHRASE = "the node this one derives from"


def _description(name: str) -> str:
    return next(spec.description for spec in default_catalog() if spec.name == name)


def test_create_draft_names_the_parent_as_what_the_node_specifies_tests_or_reviews() -> None:
    description = _description("create_draft")
    assert description.count(NEW_PHRASE) == 1
    assert OLD_PHRASE not in description
    line = next(one for one in description.split("\n") if NEW_PHRASE in one)
    assert line.startswith("  parent_no (int, required)")
    # 루트와 세대에 관한 구절은 그대로다.
    assert line.endswith(
        "node number 0 is the root of this project, and drafting directly under it starts a new generation"
    )


def test_the_commit_tools_keep_their_parent_line() -> None:
    for name in ("commit_draft", "modify_and_commit_draft"):
        assert OLD_PHRASE in _description(name), name
