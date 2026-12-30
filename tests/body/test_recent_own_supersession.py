"""방금 쓴 제 node를 물리는 길의 판정 — 조건마다 거절 하나.

잎 모듈의 공개 함수 하나를 명시 인자로만 민다. 저장소는 세우지 않는다.
"""

from __future__ import annotations

from dataclasses import replace
from typing import List

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
    STRUCTURE_ID,
)
from lncontext.body.recent_own_supersession import (
    RECENT_OWN_SUPERSEDE_ARGUMENT,
    RECENT_OWN_SUPERSEDE_SECONDS,
    SupersededCandidate,
    SupersedingCommit,
    recent_own_supersession_refusals,
)
from lncontext.interface_text import (
    REASON_CALLER_UNKNOWN,
    REASON_CITATION_ABSENT,
    REASON_HAS_CHILDREN,
    REASON_NODE_NOT_CURRENT,
    REASON_NOT_SAME_SESSION,
    REASON_PAST_RECENT_WINDOW,
    REASON_STAGE_DIFFERS,
    REASON_SUCCESSOR_NOT_NEWER,
    REFUSAL_FIX_ARGUMENT,
)

SESSION = "claude:s1"
WRITTEN_AT = 10_000.0


def _session_of(key: str) -> str:
    return key.split("/agent:", 1)[0]


CANDIDATE = SupersededCandidate(
    node_no=40,
    is_current=True,
    stage_tag=CONCEPT_ID,
    child_count=0,
    first_caller_key=SESSION,
    first_captured_at=WRITTEN_AT,
)
COMMIT = SupersedingCommit(
    node_no=42,
    parent_no=7,
    stage_tag=CONCEPT_ID,
    caller_key=SESSION,
    cited_nos=(40,),
    now=WRITTEN_AT + 120.0,
)


def _reasons(candidate: SupersededCandidate, commit: SupersedingCommit) -> List[str]:
    refusals = recent_own_supersession_refusals(candidate, commit, _session_of)
    for one in refusals:
        assert one.code == REFUSAL_FIX_ARGUMENT
        assert one.values["argument_name"] == RECENT_OWN_SUPERSEDE_ARGUMENT
        assert one.values["node_no"] == candidate.node_no
    return [str(one.values["reason_tag"]) for one in refusals]


def test_all_five_conditions_pass() -> None:
    assert _reasons(CANDIDATE, COMMIT) == []


def test_a_subagent_of_the_same_session_is_the_same_session() -> None:
    commit = replace(COMMIT, caller_key=f"{SESSION}/agent:a1")
    assert _reasons(CANDIDATE, commit) == []


def test_a_node_that_is_not_current_is_the_only_refusal() -> None:
    gone = SupersededCandidate(node_no=40, is_current=False)
    assert _reasons(gone, replace(COMMIT, stage_tag=STRUCTURE_ID, cited_nos=())) == [
        REASON_NODE_NOT_CURRENT
    ]


def test_another_stage_is_refused_with_both_stages() -> None:
    refusals = recent_own_supersession_refusals(
        CANDIDATE, replace(COMMIT, stage_tag=STRUCTURE_ID), _session_of
    )
    assert [one.values["reason_tag"] for one in refusals] == [REASON_STAGE_DIFFERS]
    assert refusals[0].values["actual"] == CONCEPT_ID
    assert refusals[0].values["expected"] == STRUCTURE_ID


def test_a_node_with_children_is_refused_with_the_count() -> None:
    refusals = recent_own_supersession_refusals(
        replace(CANDIDATE, child_count=2), COMMIT, _session_of
    )
    assert [one.values["reason_tag"] for one in refusals] == [REASON_HAS_CHILDREN]
    assert refusals[0].values["actual"] == 2


def test_a_commit_under_the_node_counts_as_its_child() -> None:
    assert _reasons(CANDIDATE, replace(COMMIT, parent_no=40)) == [REASON_HAS_CHILDREN]


def test_an_unknown_caller_on_either_side_is_refused() -> None:
    assert _reasons(replace(CANDIDATE, first_caller_key=None), COMMIT) == [
        REASON_CALLER_UNKNOWN
    ]
    assert _reasons(replace(CANDIDATE, first_caller_key=""), COMMIT) == [
        REASON_CALLER_UNKNOWN
    ]
    assert _reasons(CANDIDATE, replace(COMMIT, caller_key=None)) == [REASON_CALLER_UNKNOWN]


def test_another_session_is_refused() -> None:
    commit = replace(COMMIT, caller_key="claude:s2/agent:a1")
    assert _reasons(CANDIDATE, commit) == [REASON_NOT_SAME_SESSION]


def test_the_window_holds_up_to_an_hour() -> None:
    at_edge = replace(COMMIT, now=WRITTEN_AT + RECENT_OWN_SUPERSEDE_SECONDS)
    assert _reasons(CANDIDATE, at_edge) == []
    past = replace(COMMIT, now=WRITTEN_AT + RECENT_OWN_SUPERSEDE_SECONDS + 1.0)
    refusals = recent_own_supersession_refusals(CANDIDATE, past, _session_of)
    assert [one.values["reason_tag"] for one in refusals] == [REASON_PAST_RECENT_WINDOW]
    assert refusals[0].values["actual"] == RECENT_OWN_SUPERSEDE_SECONDS + 1.0


def test_a_node_not_cited_is_refused() -> None:
    assert _reasons(CANDIDATE, replace(COMMIT, cited_nos=(5,))) == [REASON_CITATION_ABSENT]


def test_a_commit_numbered_before_the_node_is_refused() -> None:
    refusals = recent_own_supersession_refusals(
        CANDIDATE, replace(COMMIT, node_no=39), _session_of
    )
    assert [one.values["reason_tag"] for one in refusals] == [REASON_SUCCESSOR_NOT_NEWER]
    assert refusals[0].values["expected"] == {"min": 41}


def test_every_broken_condition_is_reported_together() -> None:
    commit = SupersedingCommit(
        node_no=39,
        parent_no=40,
        stage_tag=STRUCTURE_ID,
        caller_key="claude:s2",
        cited_nos=(),
        now=WRITTEN_AT + 2 * RECENT_OWN_SUPERSEDE_SECONDS,
    )
    assert _reasons(CANDIDATE, commit) == [
        REASON_SUCCESSOR_NOT_NEWER,
        REASON_STAGE_DIFFERS,
        REASON_HAS_CHILDREN,
        REASON_NOT_SAME_SESSION,
        REASON_PAST_RECENT_WINDOW,
        REASON_CITATION_ABSENT,
    ]
