"""일의 문 — 확정의 덮임 신고, 새 문 넷, 밀린 일 조회, node의 일 상태 칸.

무대는 실 표면(:mod:`surface_stage`)이다. 문마다 정상·무변경·거절의 왕복을 보고:

- 확정 문 넷이 ``covers_parent_tag`` 로 신고를 같은 트랜잭션에 남기고, 어긋난 신고는 확정
  전체를 거절하며 node를 남기지 않는다 · ``next_work_rows`` 는 신고 있는 integration에만 선다.
- ``claim_parent_coverage`` · ``set_node_priority`` · ``defer_node_until`` ·
  ``cancel_node_deferral`` 의 정상·무변경·거절(순환의 길).
- 역할 경계 — 신고는 그 stage를 쓰는 호출자, 우선순위·미룸은 설계 stage를 가진 호출자만:
  허용·거절(정책과 상관없이).
- ``get_waiting_work`` 의 묶음·행·기점과, 대기 1000개 합성 답이 예산 안이고 생략 수가 맞음.
- ``get_nodes``·``get_subtree`` 의 ``work_state_tag`` 와 그 곁 칸.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, Iterator, Tuple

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

from lncontext.body.waiting_work_view import WaitingWorkReport
from lncontext.body.work_queries import ReadyRow, WaitingGroup
from lncontext.interface_text import (
    REASON_DEFERRAL_CYCLE,
    REASON_REMAINING_NOT_SIBLING,
    REASON_SCOPE_REMAINING_MISMATCH,
    REFUSAL_FIX_ARGUMENT,
)
from lncontextservice.surface.response_wire import waiting_work_dict


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / ".ln_context").mkdir(parents=True)
    return root


@pytest.fixture()
def stage(project: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(project / ".ln_context" / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _doors(stage: SurfaceStage) -> Any:
    return stage.write.work_ledger_doors()


def _commit(stage: SurfaceStage, summary: str, stage_tag: str, parent: int,
            **extra: Any) -> Dict[str, Any]:
    opened = stage.draft(summary, stage_tag, parent)
    assert opened["ok"], opened
    return stage.write.commit_draft(
        {"draft_no": opened["result"]["draft_no"], "parent_no": parent, **extra}
    )


def _fault(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert answer["ok"] is False, answer
    first = answer["rejection"]["faults"][0]
    assert first["code"] == REFUSAL_FIX_ARGUMENT
    return first


def _kinds(answer: Dict[str, Any]) -> list:
    return [one["kind_tag"] for one in answer.get("notices", ())]


def _chain(stage: SurfaceStage) -> Tuple[int, int, int, int]:
    """concept → structure → behaviour → implementation, 신고 없이."""
    concept = stage.number_of("일의 컨셉", CONCEPT)
    structure = stage.number_of("일의 구조", STRUCTURE, concept)
    behaviour = stage.number_of("일의 동작", BEHAVIOUR, structure)
    implementation = stage.number_of("일의 구현", IMPLEMENTATION, behaviour)
    return concept, structure, behaviour, implementation


# ------------------------------------------------------------ 확정의 덮임 신고


def test_an_integration_report_answers_with_next_work_and_others_do_not(stage: SurfaceStage) -> None:
    concept, structure, behaviour, implementation = _chain(stage)
    other = stage.number_of("다른 컨셉", CONCEPT)

    plain = _commit(stage, "시험 하나", INTEGRATION, implementation)
    assert plain["ok"] and "next_work_rows" not in plain["result"]
    # 쓰기 집합이 없으면 몫을 거르지 않는다 — 리뷰를 기다리는 integration도 다음 일이다.
    unowned = _commit(stage, "시험 둘", INTEGRATION, implementation, covers_parent_tag="full")
    assert plain["result"]["node_no"] in [row["node_no"] for row in unowned["result"]["next_work_rows"]]
    # 설계자이자 구현자의 몫에는 리뷰 대기가 들지 않는다.
    stage.write.declare_roles(
        {"role_names": ["designer", "implementer"]}
    )
    claimed = _commit(stage, "시험 셋", INTEGRATION, implementation, covers_parent_tag="full")
    assert claimed["ok"], claimed
    rows = claimed["result"]["next_work_rows"]
    assert [row["node_no"] for row in rows] == [behaviour, structure, concept]
    assert rows[0] == {
        "node_no": behaviour, "summary_text": "일의 동작", "stage_tag": BEHAVIOUR,
        "priority_tag": "normal", "distance_count": 1,
    }
    assert other not in [row["node_no"] for row in rows], "nearer work comes first"
    design = _commit(stage, "또 하나의 구조", STRUCTURE, concept, covers_parent_tag="full")
    assert design["ok"] and "next_work_rows" not in design["result"]


def test_a_refused_report_refuses_the_whole_commit(stage: SurfaceStage) -> None:
    concept = stage.number_of("컨셉", CONCEPT)
    first = stage.number_of("구조 하나", STRUCTURE, concept)
    opened = stage.draft("구조 둘", STRUCTURE, concept)
    draft_no = opened["result"]["draft_no"]
    for extra, reason in (
        ({"covers_parent_tag": "partial"}, REASON_SCOPE_REMAINING_MISMATCH),
        ({"remaining_sibling_nos": [first]}, REASON_SCOPE_REMAINING_MISMATCH),
        ({"covers_parent_tag": "partial", "remaining_sibling_nos": [concept]},
         REASON_REMAINING_NOT_SIBLING),
    ):
        refused = stage.write.commit_draft({"draft_no": draft_no, "parent_no": concept, **extra})
        assert _fault(refused)["reason_tag"] == reason
    assert stage.read.get_nodes({"node_nos": [draft_no]})["result"]["absent_count"] == 1
    laid = stage.write.commit_draft({"draft_no": draft_no, "parent_no": concept,
                                     "covers_parent_tag": "partial",
                                     "remaining_sibling_nos": [first]})
    assert laid["ok"], laid
    state = stage.read.get_nodes({"node_nos": [concept]})["result"]["entries"][0]["item"]["node_state"]
    assert state["work_state_tag"] == "partially_covered"
    assert state["coverage_claim"] == {"claimant_no": draft_no, "scope_tag": "partial",
                                       "remaining_nos": [first]}


# ------------------------------------------------------------ 새 문 넷


def test_claim_parent_coverage_lays_once_and_refuses_off_the_axis(stage: SurfaceStage) -> None:
    concept, structure, _, _ = _chain(stage)
    first = _doors(stage).claim_parent_coverage({"node_no": structure, "covers_parent_tag": "full"})
    assert first["result"] == {"node_no": structure, "covered_no": concept,
                               "already_claimed_flag": False}
    again = _doors(stage).claim_parent_coverage({"node_no": structure, "covers_parent_tag": "full"})
    assert again["result"]["already_claimed_flag"] is True
    absent = _doors(stage).claim_parent_coverage({"node_no": 999_999, "covers_parent_tag": "full"})
    assert _fault(absent)["reason_tag"] == "node_not_current"
    wrong = _doors(stage).claim_parent_coverage({"node_no": structure, "covers_parent_tag": "most"})
    assert _fault(wrong)["argument_name"] == "covers_parent_tag"


def test_priority_and_deferral_doors_round_trip(stage: SurfaceStage) -> None:
    concept, structure, behaviour, implementation = _chain(stage)
    other = stage.number_of("다른 컨셉", CONCEPT)
    priority = _doors(stage).set_node_priority({"node_no": other, "priority_tag": "now"})
    assert priority["result"] == {"node_no": other, "priority_tag": "now"}
    deferred = _doors(stage).defer_node_until({"node_no": other, "first_nos": [concept]})
    assert deferred["result"] == {"node_no": other, "changed_first_nos": [concept], "changed_flag": True}
    same = _doors(stage).defer_node_until({"node_no": other, "first_nos": [concept]})
    assert same["result"]["changed_flag"] is False
    cycle = _doors(stage).defer_node_until({"node_no": concept, "first_nos": [other]})
    fault = _fault(cycle)
    assert (fault["reason_tag"], fault["actual"]) == (REASON_DEFERRAL_CYCLE, [other, concept])
    tree = _doors(stage).defer_node_until({"node_no": structure, "first_nos": [implementation]})
    assert _fault(tree)["actual"] == [implementation, structure]
    state = stage.read.get_nodes({"node_nos": [other]})["result"]["entries"][0]["item"]["node_state"]
    assert state["work_state_tag"] == "blocked" and state["blocking_nos"] == [concept]
    assert state["priority_tag"] == "now"
    lifted = _doors(stage).cancel_node_deferral({"node_no": other, "first_nos": [concept]})
    assert lifted["result"] == {"node_no": other, "changed_first_nos": [concept], "changed_flag": True}
    nothing = _doors(stage).cancel_node_deferral({"node_no": other, "first_nos": [concept]})
    assert nothing["result"]["changed_flag"] is False
    bad = _doors(stage).set_node_priority({"node_no": other, "priority_tag": "urgent"})
    assert _fault(bad)["argument_name"] == "priority_tag"


# ------------------------------------------------------------ 역할 경계


def test_ordering_acts_belong_to_a_role_that_orders_work(
    stage: SurfaceStage, project: Path
) -> None:
    concept = stage.number_of("컨셉", CONCEPT)
    stage.write.declare_roles({"role_names": ["designer"]})
    assert _doors(stage).set_node_priority({"node_no": concept, "priority_tag": "later"})["ok"]
    # 역할 밖이면 정책과 상관없이 거절이다 — 미루는 일은 설계자의 것이다.
    stage.write.declare_roles({"role_names": ["implementer"]})
    fault = _fault(_doors(stage).set_node_priority({"node_no": concept, "priority_tag": "now"}))
    assert (fault["argument_name"], fault["expected"], fault["actual"]) == (
        "node_no", ["designer"], ["implementer"],
    )
    stage.write.declare_roles({"role_names": ["reviewer"]})
    refused = _doors(stage).defer_node_until({"node_no": concept, "first_nos": [concept]})
    fault = _fault(refused)
    assert (fault["argument_name"], fault["expected"]) == ("node_no", ["designer"])


def test_a_coverage_report_belongs_to_the_writer_of_that_stage(
    stage: SurfaceStage, project: Path
) -> None:
    concept = stage.number_of("컨셉", CONCEPT)
    structure = stage.number_of("구조", STRUCTURE, concept)
    other = stage.number_of("다른 컨셉", CONCEPT)
    sibling = stage.number_of("다른 구조", STRUCTURE, other)
    stage.write.declare_roles({"role_names": ["designer"]})
    allowed = _doors(stage).claim_parent_coverage({"node_no": structure, "covers_parent_tag": "full"})
    assert allowed["ok"] and not _kinds(allowed)
    (project / ".ln_context" / "role_policy.json").write_text('{"boundary": "refuse"}', encoding="utf-8")
    stage.close()  # the designer's server ends: one assembly owns a store in a process
    implementer = SurfaceStage(str(project / ".ln_context" / "store.sqlite3"), declared_roles=["implementer"])
    try:
        refused = implementer.write.work_ledger_doors().claim_parent_coverage(
            {"node_no": sibling, "covers_parent_tag": "full"}
        )
        fault = _fault(refused)
        assert (fault["argument_name"], fault["actual"]) == ("node_no", STRUCTURE)
    finally:
        implementer.close()


# ------------------------------------------------------------ 밀린 일 조회


def test_waiting_work_groups_rows_and_origin(stage: SurfaceStage) -> None:
    concept, structure, behaviour, implementation = _chain(stage)
    other = stage.number_of("다른 컨셉", CONCEPT)
    answer = stage.read.get_waiting_work({})
    assert answer["ok"], answer
    result = answer["result"]
    groups = {group["node_no"]: group for group in result["groups"]}
    assert groups[concept]["waiting_count"] == 4 and groups[concept]["oldest_waiting_no"] == concept
    assert groups[other]["waiting_count"] == 1
    assert [row["node_no"] for row in result["ready_rows"]] == [
        concept, structure, behaviour, implementation, other]
    assert result["ready_rows"][0]["ancestor_concept_no"] == concept
    under = stage.read.get_waiting_work({"origin_no": structure})["result"]
    assert [row["node_no"] for row in under["ready_rows"]] == [structure, behaviour, implementation]
    assert [group["node_no"] for group in under["groups"]] == [concept]
    assert _counts(under) == {concept: (3, 3, 0, structure)}
    absent = stage.read.get_waiting_work({"origin_no": 999_999})
    assert _fault(absent)["argument_name"] == "origin_no"


def _counts(result: Dict[str, Any]) -> Dict[int, Tuple[int, int, int, int]]:
    return {
        group["node_no"]: (
            group["waiting_count"], group["ready_count"], group["blocked_count"], group["oldest_waiting_no"],
        )
        for group in result["groups"]
    }


def test_the_counts_of_a_concept_origin_are_of_what_waits_at_or_under_it(stage: SurfaceStage) -> None:
    """묶음은 맨 위 concept 그대로이고 네 수만 기점과 그 아래의 대기다."""
    top = stage.number_of("모듈 컨셉", CONCEPT)
    first = stage.number_of("첫 부분", CONCEPT, top)
    second = stage.number_of("둘째 부분", CONCEPT, top)
    blocked = stage.number_of("둘째의 구조 하나", STRUCTURE, second)
    other_structure = stage.number_of("둘째의 구조 둘", STRUCTURE, second)
    behaviour = stage.number_of("둘째의 동작", BEHAVIOUR, other_structure)
    beside = stage.number_of("곁의 컨셉", CONCEPT)
    deferred = stage.write.work_ledger_doors().defer_node_until({"node_no": blocked, "first_nos": [first]})
    assert deferred["ok"], deferred

    def asked(**payload: Any) -> Dict[str, Any]:
        answer = stage.read.get_waiting_work(payload)
        assert answer["ok"], answer
        return dict(answer["result"])

    whole = asked()
    assert _counts(whole) == {top: (6, 5, 1, top), beside: (1, 1, 0, beside)}
    assert _counts(asked(origin_no=second)) == {top: (4, 3, 1, second)}
    assert _counts(asked(origin_no=first)) == {top: (1, 1, 0, first)}
    assert _counts(asked(origin_no=blocked)) == {top: (1, 0, 1, blocked)}
    assert asked(origin_no=blocked)["ready_rows"] == []
    # 맨 위 concept 과 세대는 지금과 같은 답이다.
    assert _counts(asked(origin_no=top)) == {top: (6, 5, 1, top)}
    assert asked(origin_no=stage.generation()) == whole

    # 역할의 거름과 기점의 거름이 함께 선다.
    stage.declare("designer")
    assert _counts(asked(origin_no=second)) == {top: (3, 2, 1, second)}
    stage.declare("implementer")
    assert _counts(asked(origin_no=second)) == {top: (1, 1, 0, behaviour)}
    assert asked(origin_no=first)["groups"] == []
    stage.declare("reviewer")
    assert asked(origin_no=second)["groups"] == []


def test_a_thousand_waiting_nodes_answer_within_the_budget() -> None:
    groups = tuple(
        WaitingGroup(node_no=10_000 + one, summary_text=f"concept {one}", waiting_count=10,
                      ready_count=7, blocked_count=3, oldest_waiting_no=10_000 + one)
        for one in range(100)
    )
    rows = tuple(
        ReadyRow(node_no=20_000 + one, summary_text=f"work {one}", stage_tag=STRUCTURE,
                 priority_tag="normal", ancestor_concept_no=10_000 + one // 10)
        for one in range(1000)
    )
    report = WaitingWorkReport(scope_generation_nos=(1,), groups=groups, ready_rows=rows)
    for budget in (500, 4000, 40_000, 400_000):
        answer = waiting_work_dict(report, budget)
        carried = len(json.dumps(answer["groups"], ensure_ascii=False)) + len(
            json.dumps(answer["ready_rows"], ensure_ascii=False))
        assert carried <= budget, (budget, carried)
        assert len(answer["groups"]) + answer.get("omitted_group_count", 0) == 100
        assert len(answer["ready_rows"]) + answer.get("omitted_ready_row_count", 0) == 1000
    small = waiting_work_dict(report, 500)
    assert small["omitted_group_count"] > 0
    # 묶음이 넘쳐도 다음에 할 일 앞 세 행은 먼저 자리를 잡는다.
    assert [row["node_no"] for row in small["ready_rows"]] == [20_000, 20_001, 20_002]


# ------------------------------------------------------------ node의 일 상태


def test_nodes_and_subtree_rows_carry_their_work_state(stage: SurfaceStage) -> None:
    concept, structure, behaviour, implementation = _chain(stage)
    _doors(stage).claim_parent_coverage({"node_no": structure, "covers_parent_tag": "full"})
    entries = stage.read.get_nodes({"node_nos": [concept, structure]})["result"]["entries"]
    states = [entry["item"]["node_state"] for entry in entries]
    assert states[0]["work_state_tag"] == "covered"
    assert states[0]["coverage_claim"] == {"claimant_no": structure, "scope_tag": "full"}
    assert states[1]["work_state_tag"] == "waiting"
    integration = _commit(stage, "시험", INTEGRATION, implementation)["result"]["node_no"]
    rows = {row["node_no"]: row for row in stage.read.get_subtree({"subtree_root_no": concept})["result"]["rows"]}
    assert rows[concept]["work_state_tag"] == "covered"
    assert rows[implementation]["work_state_tag"] == "waiting"
    assert rows[integration]["work_state_tag"] == "waiting", "an integration waits for its review"
    record = stage.number_of("빠진 것이 있다", REFLECTION, integration)
    rows = {row["node_no"]: row for row in stage.read.get_subtree({"subtree_root_no": concept})["result"]["rows"]}
    assert rows[integration]["work_state_tag"] == "covered", "a reflection without a verdict covers it too"
    assert rows[integration]["coverage_claim"] == {"claimant_no": record}
    assert rows[record]["work_state_tag"] == "waiting", "an open reflection waits for a follow-up"


# ------------------------------------------------------------ 역할의 몫


def _one_waiting_per_role(stage: SurfaceStage) -> Dict[str, int]:
    """설계·구현·리뷰·재설계의 대기를 하나씩 세운다 — 나머지는 다 덮었다."""
    bare = stage.number_of("구조를 기다리는 컨셉", CONCEPT)
    concept, structure, behaviour, implementation = _chain(stage)
    for node_no in (structure, behaviour, implementation):
        _doors(stage).claim_parent_coverage({"node_no": node_no, "covers_parent_tag": "full"})
    unreviewed = _commit(stage, "리뷰를 기다리는 시험", INTEGRATION, implementation,
                         covers_parent_tag="full")["result"]["node_no"]
    reviewed = _commit(stage, "리뷰된 시험", INTEGRATION, implementation)["result"]["node_no"]
    open_record = stage.number_of("빠진 것이 있다", REFLECTION, reviewed)
    lone_behaviour = stage.number_of("구현을 기다리는 동작", BEHAVIOUR, structure)
    return {
        CONCEPT: bare,
        INTEGRATION: unreviewed,
        REFLECTION: open_record,
        BEHAVIOUR: lone_behaviour,
    }


@pytest.mark.parametrize(
    "roles, owed",
    [
        (("implementer",), {BEHAVIOUR}),
        (("reviewer",), {INTEGRATION}),
        (("designer",), {CONCEPT, REFLECTION}),
        (("designer", "implementer"), {CONCEPT, REFLECTION, BEHAVIOUR}),
    ],
)
def test_waiting_work_counts_only_the_todo_stages_of_the_roles(
    stage: SurfaceStage, roles: Tuple[str, ...], owed: set
) -> None:
    waiting = _one_waiting_per_role(stage)
    assert stage.write.declare_roles({"role_names": []})["ok"]
    everything = stage.read.get_waiting_work({})["result"]
    assert {row["node_no"] for row in everything["ready_rows"]} >= set(waiting.values())
    assert "role_names" not in everything

    declared = stage.write.declare_roles({"role_names": list(roles)})["result"]
    answer = stage.read.get_waiting_work({})["result"]

    shown = {row["node_no"] for row in answer["ready_rows"]}
    assert shown == {waiting[tag] for tag in owed}
    assert answer["role_names"] == list(roles)
    assert sum(group["waiting_count"] for group in answer["groups"]) == len(owed)
    # 남은 일 지도도 같은 TODO stage 로 거른다.
    assert owed <= set(declared["todo_stage_names"])
    leaves = stage.read.get_unresolved_leaves({})["result"]
    assert {entry["stage_tag"] for entry in leaves["entries"]} <= set(declared["todo_stage_names"])
    assert "on_other_chains" not in leaves.get("extras", {})

