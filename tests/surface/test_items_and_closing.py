"""Review items, decision relevance and the chain's closing.

* an open reflection's commit answers ``decision_relevance_tag``, naming a shown decision for ``decision_unmet`` and
  ``within_decision`` and none for ``outside_decision``; a verdict door does not take it;
* a chain with a verdict and an open reflection the designer set ``later`` on itself, or one answered
  ``outside_decision``, is closed and the reflection stays open; a chain with only set-aside reflections stays open; a
  ``later`` inherited from an ancestor sets nothing aside; ``normal`` holds the chain open again and no priority holds
  one for an outside reflection; the derived table and a fresh fold agree;
* ``outside_open_count`` counts the open outside reflections of a node and its subtree;
* the waiting work puts ``decision_unmet`` before ``outside_decision`` within one priority, and ``later`` on a
  ``decision_unmet`` reflection carries the notice ``unmet_decision_deferred``.
"""

from __future__ import annotations

from typing import Any, Dict, Iterator, Optional, Tuple

import pytest
from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    IMPLEMENTATION,
    INTEGRATION,
    REFLECTION,
    STRUCTURE,
    SurfaceStage,
)

from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.interface_text import NOTICE_UNMET_DECISION_DEFERRED, REFUSAL_FIX_ARGUMENT


@pytest.fixture()
def stage(tmp_path: Any) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _chain(stage: SurfaceStage, name: str = "결정") -> Tuple[int, int]:
    """concept → … → integration; the concept and the integration."""
    concept = stage.number_of(name, CONCEPT)
    structure = stage.number_of(f"{name}의 구조", STRUCTURE, concept)
    behaviour = stage.number_of(f"{name}의 동작", BEHAVIOUR, structure)
    implementation = stage.number_of(f"{name}의 구현", IMPLEMENTATION, behaviour)
    return concept, stage.number_of(f"{name}의 시험", INTEGRATION, implementation)


def _review(stage: SurfaceStage, integration: int, summary: str, *, verdict: bool = False,
            tag: Optional[str] = None, decision_no: Optional[int] = None) -> Dict[str, Any]:
    """A reflection under *integration*, every relation and fit answered, the relevance exactly as given."""
    drafted = stage.draft(summary, REFLECTION, integration)
    assert drafted["ok"], drafted
    payload: Dict[str, Any] = {
        "draft_no": drafted["result"]["draft_no"], "parent_no": integration,
        "decision_fit_by_no": {
            str(one).rstrip("ovfclt"): "fits" for one in drafted["result"]["similarity_report"].get("decision_fit_nos", ())
        },
    }
    if tag is not None:
        payload["decision_relevance_tag"] = tag
    if decision_no is not None:
        payload["relevance_decision_no"] = decision_no
    inner = stage.write._inner  # noqa: SLF001 — the relevance answer is the subject; nothing fills it in
    return inner.commit_draft_as_verdict(payload) if verdict else inner.commit_draft(payload)


def _states(stage: SurfaceStage, root: int) -> Dict[int, str]:
    rows = stage.read.get_subtree({"subtree_root_no": root})["result"]["rows"]
    return {row["node_no"]: row["state_tag"] for row in rows}


def _fault(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert answer["ok"] is False, answer
    fault = dict(answer["rejection"]["faults"][0])
    fault.pop("manual_text", None)
    return fault


# ------------------------------------------------------------ the relevance answer


def test_an_open_reflection_answers_its_relevance_and_the_answer_must_be_in_place(stage: SurfaceStage) -> None:
    concept, integration = _chain(stage)
    missing = _fault(_review(stage, integration, "관련도 없는 문제"))
    assert (missing["code"], missing["argument_name"], missing["reason_tag"]) == (
        REFUSAL_FIX_ARGUMENT, "decision_relevance_tag", "relevance_unanswered",
    )
    assert missing["expected"] == ["decision_unmet", "within_decision", "outside_decision"]
    unnamed = _fault(_review(stage, integration, "결정 없는 미충족", tag="decision_unmet"))
    assert (unnamed["argument_name"], unnamed["reason_tag"], unnamed["expected"]) == (
        "relevance_decision_no", "relevance_decision_unshown", [concept],
    )
    stranger = _fault(_review(stage, integration, "남의 결정", tag="within_decision", decision_no=integration))
    assert stranger["reason_tag"] == "relevance_decision_unshown" and stranger["actual"] == integration
    misplaced = _fault(_review(stage, integration, "밖인데 번호", tag="outside_decision", decision_no=concept))
    assert (misplaced["argument_name"], misplaced["reason_tag"]) == ("relevance_decision_no", "relevance_misplaced")
    # 거절 뒤에 같은 쓰기가 바른 답으로 선다 — 거절은 아무것도 쓰지 않았다.
    committed = _review(stage, integration, "결정 미충족", tag="decision_unmet", decision_no=concept)
    assert committed["ok"], committed
    row = stage.read.get_nodes({"node_nos": [committed["result"]["node_no"]]})["result"]["entries"][0]
    assert row["item"]["node_state"]["decision_relevance"] == {"tag": "decision_unmet", "decision_no": concept}


def test_a_verdict_door_does_not_take_a_relevance(stage: SurfaceStage) -> None:
    _, integration = _chain(stage)
    refused = _fault(_review(stage, integration, "판정에 관련도", verdict=True, tag="outside_decision"))
    assert refused["argument_name"] == "decision_relevance_tag"
    assert _review(stage, integration, "판정", verdict=True)["ok"]


# ------------------------------------------------------------ the closing


def test_a_verdict_beside_a_later_reflection_closes_the_chain_and_the_reflection_stays_open(
    stage: SurfaceStage,
) -> None:
    concept, integration = _chain(stage)
    assert _review(stage, integration, "통과", verdict=True)["ok"]
    extra = _review(stage, integration, "범위 안의 문제", tag="within_decision", decision_no=concept)["result"]["node_no"]
    assert _states(stage, concept)[concept] == "open"
    doors = stage.write.work_ledger_doors()
    assert doors.set_node_priority({"node_no": extra, "priority_tag": "later"})["ok"]
    states = _states(stage, concept)
    assert states[concept] == "resolved" and states[integration] == "resolved" and states[extra] == "open"
    leaves = [row["node_no"] for row in stage.read.get_unresolved_leaves({})["result"]["entries"]]
    assert extra in leaves
    # normal 로 되돌리면 그 문제가 다시 사슬을 붙잡는다.
    assert doors.set_node_priority({"node_no": extra, "priority_tag": "normal"})["ok"]
    assert _states(stage, concept)[concept] == "open"


def test_only_set_aside_reflections_keep_the_chain_open(stage: SurfaceStage) -> None:
    concept, integration = _chain(stage)
    extra = _review(stage, integration, "+α 문제만", tag="outside_decision")["result"]["node_no"]
    assert stage.write.work_ledger_doors().set_node_priority({"node_no": extra, "priority_tag": "later"})["ok"]
    assert _states(stage, concept)[concept] == "open" and _states(stage, concept)[integration] == "open"


def test_a_later_on_an_ancestor_sets_nothing_aside(stage: SurfaceStage) -> None:
    concept, integration = _chain(stage)
    assert _review(stage, integration, "통과", verdict=True)["ok"]
    _review(stage, integration, "범위 안의 문제", tag="within_decision", decision_no=concept)
    assert stage.write.work_ledger_doors().set_node_priority({"node_no": concept, "priority_tag": "later"})["ok"]
    assert _states(stage, concept)[concept] == "open"


def test_the_table_and_a_fresh_fold_agree_after_priorities(stage: SurfaceStage) -> None:
    concept, integration = _chain(stage)
    assert _review(stage, integration, "통과", verdict=True)["ok"]
    extra = _review(stage, integration, "범위 안", tag="within_decision", decision_no=concept)["result"]["node_no"]
    _review(stage, integration, "+α 문제", tag="outside_decision")
    doors = stage.write.work_ledger_doors()
    for value in ("later", "now", "later"):
        assert doors.set_node_priority({"node_no": extra, "priority_tag": value})["ok"]
    ctx = stage.assembly._parts.read_ctx  # noqa: SLF001 — the table and the fold are read side by side
    table = {row.item_no: (row.state, row.close_no, row.close_basis) for row in ctx.tree_state().each()}
    fold = {one.item_no: (one.state, one.close_no, one.close_basis)
            for one in ctx.projection().tree_survey(ROOT_ITEM_NO).each()}
    assert table == fold and table[concept][0] == "resolved"


# ------------------------------------------------------------ the outside reflection


def _node(stage: SurfaceStage, node_no: int) -> Dict[str, Any]:
    return stage.read.get_nodes({"node_nos": [node_no]})["result"]["entries"][0]["item"]


def _followup(stage: SurfaceStage, parent: int, reflection: int) -> int:
    """A structure under *parent* that takes over the whole conclusion of *reflection*."""
    drafted = stage.draft("인수한 설계", STRUCTURE, parent)
    answer = stage.write.commit_draft({
        "draft_no": drafted["result"]["draft_no"], "parent_no": parent, "cited_nos": [reflection],
        "followed_up_reflection_nos": [reflection]})
    assert answer["ok"], answer
    return int(answer["result"]["node_no"])


def test_an_outside_reflection_does_not_hold_the_chain_and_its_count_stands_on_every_closed_ancestor(
    stage: SurfaceStage,
) -> None:
    concept, integration = _chain(stage)
    extra = _review(stage, integration, "+α 문제", tag="outside_decision")["result"]["node_no"]
    assert _states(stage, concept)[integration] == "open", "an integration with outside reflections alone is open"
    assert _review(stage, integration, "통과", verdict=True)["ok"]
    states = _states(stage, concept)
    assert states[concept] == "resolved" and states[integration] == "resolved" and states[extra] == "open"
    for one in (concept, integration, extra):
        assert _node(stage, one)["node_state"]["outside_open_count"] == 1
    rows = {row["node_no"]: row for row in stage.read.get_subtree({"subtree_root_no": concept})["result"]["rows"]}
    assert rows[concept]["outside_open_count"] == 1
    assert extra in [row["node_no"] for row in stage.read.get_unresolved_leaves({})["result"]["entries"]]
    stage.write.declare_roles({"role_names": ["designer"]})
    waiting = stage.read.get_waiting_work({})["result"]
    assert extra in [row["node_no"] for row in waiting["ready_rows"]]


def test_a_priority_moves_an_outside_reflection_in_the_order_and_not_into_the_closing(stage: SurfaceStage) -> None:
    concept, integration = _chain(stage)
    extra = _review(stage, integration, "+α 문제", tag="outside_decision")["result"]["node_no"]
    assert _review(stage, integration, "통과", verdict=True)["ok"]
    for value in ("now", "later", "normal"):
        assert stage.write.work_ledger_doors().set_node_priority({"node_no": extra, "priority_tag": value})["ok"]
        assert _states(stage, concept)[concept] == "resolved"


def test_an_outside_reflection_beside_a_within_one_leaves_the_chain_to_the_within_one(stage: SurfaceStage) -> None:
    concept, integration = _chain(stage)
    _review(stage, integration, "+α 문제", tag="outside_decision")
    inside = _review(stage, integration, "범위 안의 결함", tag="within_decision", decision_no=concept)["result"]["node_no"]
    assert _review(stage, integration, "통과", verdict=True)["ok"]
    assert _states(stage, concept)[concept] == "open"
    _followup(stage, stage.number_of("다른 결정", CONCEPT), inside)
    assert _states(stage, concept)[concept] == "resolved"


def test_an_outside_reflection_taken_over_is_an_ordinary_closed_branch_and_is_not_counted(stage: SurfaceStage) -> None:
    concept, integration = _chain(stage)
    extra = _review(stage, integration, "+α 문제", tag="outside_decision")["result"]["node_no"]
    _followup(stage, stage.number_of("다른 결정", CONCEPT), extra)
    states = _states(stage, concept)
    assert states[extra] == "resolved" and states[concept] == "resolved"
    assert "outside_open_count" not in _node(stage, concept)["node_state"]


def test_the_reason_of_a_set_aside_branch_is_outside_before_deferred(stage: SurfaceStage) -> None:
    concept, integration = _chain(stage)
    outside = _review(stage, integration, "+α 문제", tag="outside_decision")["result"]["node_no"]
    inside = _review(stage, integration, "범위 안", tag="within_decision", decision_no=concept)["result"]["node_no"]
    reason = stage.assembly._parts.read_ctx.projection().set_aside_reason  # noqa: SLF001 — the one predicate
    assert (reason(outside), reason(inside), reason(integration)) == ("outside", None, None)
    for one in (outside, inside):
        assert stage.write.work_ledger_doors().set_node_priority({"node_no": one, "priority_tag": "later"})["ok"]
    assert (reason(outside), reason(inside)) == ("outside", "deferred")


# ------------------------------------------------------------ the order and the notice


def test_the_waiting_work_puts_an_unmet_decision_before_what_is_outside(stage: SurfaceStage) -> None:
    concept, integration = _chain(stage)
    outside = _review(stage, integration, "밖의 문제", tag="outside_decision")["result"]["node_no"]
    unmet = _review(stage, integration, "빠진 결정", tag="decision_unmet", decision_no=concept)["result"]["node_no"]
    stage.write.declare_roles({"role_names": ["designer"]})
    rows = [row["node_no"] for row in stage.read.get_waiting_work({})["result"]["ready_rows"]]
    assert rows.index(unmet) < rows.index(outside)


def test_the_waiting_work_orders_the_four_relevance_places(stage: SurfaceStage) -> None:
    """unmet, within, no answer, outside within one priority — numbers run the other way round."""
    concept, integration = _chain(stage)
    outside = _review(stage, integration, "밖의 문제", tag="outside_decision")["result"]["node_no"]
    other = stage.number_of("다른 결정", CONCEPT)
    unanswered = stage.number_of("다른 결정의 구조", STRUCTURE, other)
    within = _review(stage, integration, "범위 안의 결함", tag="within_decision", decision_no=concept)["result"]["node_no"]
    unmet = _review(stage, integration, "빠진 결정", tag="decision_unmet", decision_no=concept)["result"]["node_no"]
    assert outside < unanswered < within < unmet
    stage.write.declare_roles({"role_names": ["designer"]})
    rows = [row["node_no"] for row in stage.read.get_waiting_work({})["result"]["ready_rows"]]
    places = [rows.index(one) for one in (unmet, within, unanswered, outside)]
    assert places == sorted(places), rows


def test_a_later_on_an_unmet_decision_carries_the_notice(stage: SurfaceStage) -> None:
    concept, integration = _chain(stage)
    unmet = _review(stage, integration, "빠진 결정", tag="decision_unmet", decision_no=concept)["result"]["node_no"]
    outside = _review(stage, integration, "밖의 문제", tag="outside_decision")["result"]["node_no"]
    doors = stage.write.work_ledger_doors()
    deferred = doors.set_node_priority({"node_no": unmet, "priority_tag": "later"})
    notice = next(one for one in deferred["notices"] if one["kind_tag"] == NOTICE_UNMET_DECISION_DEFERRED)
    assert (notice["node_no"], notice["decision_no"]) == (unmet, concept)
    quiet = doors.set_node_priority({"node_no": outside, "priority_tag": "later"})
    assert NOTICE_UNMET_DECISION_DEFERRED not in [one["kind_tag"] for one in quiet.get("notices", ())]
    now = doors.set_node_priority({"node_no": unmet, "priority_tag": "now"})
    assert NOTICE_UNMET_DECISION_DEFERRED not in [one["kind_tag"] for one in now.get("notices", ())]
