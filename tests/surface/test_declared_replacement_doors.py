"""초안이 밝힌 대체 — 끝나는 조건 열하나.

실 조립(표면·라이터 큐·색인)으로 잰다. 상한은 여덟이고, 상한에 닿은 부모 아래에서도 자식
하나를 제자리에서 고쳐 쓸 수 있어야 한다.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing, nullcontext
from typing import Any, ContextManager, Dict, List, Optional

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

from lncontext.body import child_cap
from lncontext.body.child_cap import SAME_STAGE_CHILDREN_MAX
from lncontext.interface_text import (
    REASON_CHILDREN_AT_CAP,
    REASON_REPLACED_NOT_CURRENT,
    REASON_REPLACED_NOT_SIBLING,
    REASON_REPLACEMENT_MISMATCH,
    REASON_REPLACEMENT_NOT_RETIRED,
    REASON_REPLACEMENT_PATHS_BOTH,
    REASON_REPLACEMENT_UNDECLARED,
    REFUSAL_COMMIT_FIRST,
    REFUSAL_EXPLANATION_KEY,
    REFUSAL_FIX_ARGUMENT,
    REFUSAL_START_OVER,
)
from lncontextservice.surface.call_attribution import CallerResolution, attributed_as
from lncontextservice.surface.refusal_manual import case_paragraph
from lncontextservice.surface.tool_catalog import build_catalog

SESSION = "claude:s1"


def _as(caller: Optional[str]) -> ContextManager[None]:
    if caller is None:
        return nullcontext()
    return attributed_as(CallerResolution(caller_key=caller))


def _full_structure(stage: SurfaceStage) -> Dict[str, Any]:
    """behaviour 여덟을 가진 structure — 같은 세션이 썼다(가벼운 길의 재료)."""
    with _as(SESSION):
        concept = stage.number_of("대체 컨셉", CONCEPT)
        structure = stage.number_of("대체 구조", STRUCTURE, concept)
        children = [
            stage.number_of(f"동작 {i}", BEHAVIOUR, structure)
            for i in range(SAME_STAGE_CHILDREN_MAX)
        ]
    return {"concept": concept, "structure": structure, "children": children}


def _with_reflection(stage: SurfaceStage, node_no: int) -> Dict[str, int]:
    """node 아래 구현·시험·reflection 사슬 — reflection이 대체의 근거다."""
    implementation, integration = stage.ladder(
        node_no, (IMPLEMENTATION, INTEGRATION), prefix=f"사슬 {node_no}"
    )
    reflection = stage.number_of(f"고칠 까닭 {node_no}", REFLECTION, integration)
    return {
        "implementation": implementation,
        "integration": integration,
        "reflection": reflection,
    }


def _draft(
    stage: SurfaceStage,
    summary: str,
    stage_tag: str,
    parent: int,
    replaces_no: Optional[int],
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "summary_text": summary,
        "body_text": f"{summary}의 본문",
        "stage_name": stage_tag,
        "parent_no": parent,
        "author_text": "시험",
    }
    if replaces_no is not None:
        payload["replaces_no"] = replaces_no
    with _as(SESSION):
        return stage.write.create_draft(payload)


def _open(
    stage: SurfaceStage, summary: str, parent: int, replaces_no: Optional[int]
) -> int:
    opened = _draft(stage, summary, BEHAVIOUR, parent, replaces_no)
    assert opened["ok"], opened
    return int(opened["result"]["draft_no"])


def _commit(stage: SurfaceStage, draft_no: int, parent: int, **extra: Any) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"draft_no": draft_no, "parent_no": parent, **extra}
    with _as(SESSION):
        return stage.write.commit_draft(payload)


def _fault(answer: Dict[str, Any], reason_tag: str) -> Dict[str, Any]:
    assert not answer["ok"], answer
    faults: List[Dict[str, Any]] = answer["rejection"]["faults"]
    found = [one for one in faults if one.get("reason_tag") == reason_tag]
    assert len(found) == 1, answer
    return found[0]


def _current_children(stage: SurfaceStage, parent: int, stage_tag: str) -> List[int]:
    tree = stage.read.get_subtree(
        {"subtree_root_no": parent, "depth_max": 1, "state_tags": ["open", "resolved"]}
    )
    assert tree["ok"], tree
    return sorted(
        row["node_no"]
        for row in tree["result"]["rows"]
        if row["depth"] == 1 and row["stage_tag"] == stage_tag
    )


def _is_superseded(stage: SurfaceStage, node_no: int) -> bool:
    entry = stage.read.get_nodes({"node_nos": [node_no]})["result"]["entries"][0]
    return bool(entry["item"]["node_state"].get("superseded_flag"))


def _opened_payload(stage: SurfaceStage, draft_no: int) -> Dict[str, Any]:
    database_path = stage.assembly.database_path()
    assert database_path is not None
    with closing(sqlite3.connect(database_path)) as connection:
        row = connection.execute(
            "SELECT payload FROM reservation_event WHERE res_no = ? AND kind = 'opened'",
            (draft_no,),
        ).fetchone()
    loaded: Dict[str, Any] = json.loads(row[0])
    return loaded


def test_a_draft_naming_a_child_of_a_full_parent_opens_and_keeps_the_declaration(
    stage: SurfaceStage,
) -> None:
    """첫째 — 상한에 닿은 부모의 자식을 replaces_no로 밝힌 초안이 열리고 장부에 남는다."""
    tree = _full_structure(stage)

    draft_no = _open(stage, "고친 동작", tree["structure"], tree["children"][0])

    assert _opened_payload(stage, draft_no)["replaces_no"] == tree["children"][0]


def test_a_draft_naming_a_node_that_is_not_its_sibling_is_refused(stage: SurfaceStage) -> None:
    """둘째 — 다른 부모의 자식이거나 다른 stage면 replaced_not_sibling이고 번호가 없다."""
    tree = _full_structure(stage)
    other = stage.number_of("다른 구조", STRUCTURE, tree["concept"])
    stranger = stage.number_of("남의 동작", BEHAVIOUR, other)

    elsewhere = _draft(stage, "고친 동작", BEHAVIOUR, tree["structure"], stranger)
    wrong_stage = _draft(stage, "고친 구조", STRUCTURE, tree["concept"], tree["structure"] + 1)

    fault = _fault(elsewhere, REASON_REPLACED_NOT_SIBLING)
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "replaces_no"
    assert fault["expected"] == {"parent_no": other, "stage_name": BEHAVIOUR}
    assert "result" not in elsewhere
    assert _fault(wrong_stage, REASON_REPLACED_NOT_SIBLING)["node_no"] == tree["structure"] + 1


def test_the_light_path_rewrites_a_child_of_a_full_parent_in_place(stage: SurfaceStage) -> None:
    """셋째 — 같은 세션이 쓴 X를 replaces_no와 supersedes_own_recent_no로 물리면 자리 그대로 여덟이다."""
    tree = _full_structure(stage)
    target = tree["children"][0]
    draft_no = _open(stage, "고친 동작", tree["structure"], target)

    committed = _commit(
        stage, draft_no, tree["structure"], cited_nos=[target], supersedes_own_recent_no=target
    )

    assert committed["ok"], committed
    assert committed["result"]["superseded_no"] == target
    assert "migrated_children" not in committed["result"]
    current = _current_children(stage, tree["structure"], BEHAVIOUR)
    assert len(current) == SAME_STAGE_CHILDREN_MAX
    assert draft_no in current and target not in current


def test_the_reason_path_moves_the_children_and_keeps_the_count(stage: SurfaceStage) -> None:
    """넷째 — reflection R로 물리면 X의 자식이 새 node 아래로 옮겨지고 X가 물러나며 수가 그대로다.

    근거를 품은 가지(R의 사슬)는 X 아래 남는다 — 옮겨 가는 것은 그 밖의
    자식이고, 남은 가지는 응답의 kept_child_no가 말한다.
    """
    tree = _full_structure(stage)
    target = tree["children"][0]
    chain = _with_reflection(stage, target)
    with _as(SESSION):
        other = stage.number_of("다른 구현", IMPLEMENTATION, target)
    draft_no = _open(stage, "고친 동작", tree["structure"], target)

    committed = _commit(
        stage, draft_no, tree["structure"], replacement_reason_no=chain["reflection"]
    )

    assert committed["ok"], committed
    assert committed["result"]["superseded_no"] == target
    assert committed["result"]["migrated_children"] == 1
    assert committed["result"]["kept_child_no"] == chain["implementation"]
    assert _is_superseded(stage, target)
    moved = stage.read.get_nodes({"node_nos": [other, chain["implementation"]]})
    entries = moved["result"]["entries"]
    assert entries[0]["item"]["current_parent_no"] == draft_no
    assert entries[1]["item"]["current_parent_no"] == target
    assert len(_current_children(stage, tree["structure"], BEHAVIOUR)) == SAME_STAGE_CHILDREN_MAX


def test_a_declared_draft_cannot_commit_without_retiring_its_node(stage: SurfaceStage) -> None:
    """다섯째 — 물림 없이 확정하면 replacement_not_retired이고 초안은 열려 있어 R로 다시 선다."""
    tree = _full_structure(stage)
    target = tree["children"][0]
    chain = _with_reflection(stage, target)
    draft_no = _open(stage, "고친 동작", tree["structure"], target)

    refused = _commit(stage, draft_no, tree["structure"])
    again = _commit(stage, draft_no, tree["structure"], replacement_reason_no=chain["reflection"])

    fault = _fault(refused, REASON_REPLACEMENT_NOT_RETIRED)
    assert fault["argument_name"] == "replacement_reason_no"
    assert fault["node_no"] == target
    assert again["ok"], again


def test_the_light_path_must_name_the_declared_node(stage: SurfaceStage) -> None:
    """여섯째 — supersedes_own_recent_no가 밝힌 X가 아니면 replacement_mismatch다."""
    tree = _full_structure(stage)
    target, other = tree["children"][0], tree["children"][1]
    draft_no = _open(stage, "고친 동작", tree["structure"], target)

    refused = _commit(
        stage, draft_no, tree["structure"], cited_nos=[other], supersedes_own_recent_no=other
    )

    fault = _fault(refused, REASON_REPLACEMENT_MISMATCH)
    assert fault["argument_name"] == "supersedes_own_recent_no"
    assert fault["expected"] == target


def test_both_paths_together_are_refused(stage: SurfaceStage) -> None:
    """여섯째 곁 — 두 길이 함께 오면 replacement_paths_both다."""
    tree = _full_structure(stage)
    target = tree["children"][0]
    chain = _with_reflection(stage, target)
    draft_no = _open(stage, "고친 동작", tree["structure"], target)

    refused = _commit(
        stage,
        draft_no,
        tree["structure"],
        cited_nos=[target],
        supersedes_own_recent_no=target,
        replacement_reason_no=chain["reflection"],
    )

    assert _fault(refused, REASON_REPLACEMENT_PATHS_BOTH)["argument_name"] == "replacement_reason_no"


def test_a_reason_without_a_declaration_is_refused(stage: SurfaceStage) -> None:
    """일곱째 — 선언 없이 replacement_reason_no만 오면 replacement_undeclared다."""
    concept = stage.number_of("선언 없는 컨셉", CONCEPT)
    structure = stage.number_of("선언 없는 구조", STRUCTURE, concept)
    target = stage.number_of("옛 동작", BEHAVIOUR, structure)
    chain = _with_reflection(stage, target)
    draft_no = _open(stage, "새 동작", structure, None)

    refused = _commit(stage, draft_no, structure, replacement_reason_no=chain["reflection"])

    assert _fault(refused, REASON_REPLACEMENT_UNDECLARED)["argument_name"] == "replacement_reason_no"


def test_a_declared_node_retired_meanwhile_starts_the_draft_over(stage: SurfaceStage) -> None:
    """여덟째 — 초안 뒤 X가 다른 문으로 물러나면 확정이 START_OVER replaced_not_current다."""
    tree = _full_structure(stage)
    target = tree["children"][0]
    chain = _with_reflection(stage, target)
    first = _open(stage, "먼저 연 고침", tree["structure"], target)
    second = _open(stage, "나중 연 고침", tree["structure"], target)
    assert _commit(stage, second, tree["structure"], replacement_reason_no=chain["reflection"])["ok"]

    refused = _commit(stage, first, tree["structure"], replacement_reason_no=chain["reflection"])

    fault = _fault(refused, REASON_REPLACED_NOT_CURRENT)
    assert fault["code"] == REFUSAL_START_OVER
    assert fault["node_no"] == target


def test_a_reason_that_does_not_qualify_gets_the_supersede_refusal(stage: SurfaceStage) -> None:
    """아홉째 — R이 결론 stage가 아니면 대체 근거 거절이 replacement_reason_no로 난다.

    integration은 결론 stage라 근거가 된다 — 자격이 없는 것은 그 앞 층이다.
    """
    tree = _full_structure(stage)
    target = tree["children"][0]
    chain = _with_reflection(stage, target)
    draft_no = _open(stage, "고친 동작", tree["structure"], target)

    refused = _commit(stage, draft_no, tree["structure"], replacement_reason_no=chain["implementation"])

    assert not refused["ok"], refused
    faults = refused["rejection"]["faults"]
    assert [one["code"] for one in faults] == [REFUSAL_COMMIT_FIRST]
    assert faults[0]["argument_name"] == "replacement_reason_no"
    assert faults[0]["reason_no"] == chain["implementation"]
    assert REFUSAL_EXPLANATION_KEY not in faults[0]


def test_an_integration_under_the_declared_node_grounds_the_replacement(
    stage: SurfaceStage,
) -> None:
    """리뷰 없이 쓴 integration도 밝힌 대체를 물린다; 그 사슬은 X 아래 남는다."""
    tree = _full_structure(stage)
    target = tree["children"][0]
    chain = _with_reflection(stage, target)
    draft_no = _open(stage, "고친 동작", tree["structure"], target)

    committed = _commit(
        stage, draft_no, tree["structure"], replacement_reason_no=chain["integration"]
    )

    assert committed["ok"], committed
    assert committed["result"]["superseded_no"] == target
    assert committed["result"]["migrated_children"] == 0
    assert committed["result"]["kept_child_no"] == chain["implementation"]
    assert _is_superseded(stage, target)


def test_an_integration_outside_the_declared_node_is_refused(stage: SurfaceStage) -> None:
    """X 밖의 integration은 근거가 못 된다; X 밖의 reflection은 된다."""
    tree = _full_structure(stage)
    target, other = tree["children"][0], tree["children"][1]
    elsewhere = _with_reflection(stage, other)
    draft_no = _open(stage, "고친 동작", tree["structure"], target)

    refused = _commit(
        stage, draft_no, tree["structure"], replacement_reason_no=elsewhere["integration"]
    )
    fault = _fault(refused, "reason_not_under_target")
    assert fault["argument_name"] == "replacement_reason_no"
    assert fault["requirements"] == {"stage_name": IMPLEMENTATION, "parent_no": target}

    committed = _commit(
        stage, draft_no, tree["structure"], replacement_reason_no=elsewhere["reflection"]
    )
    assert committed["ok"], committed
    assert "kept_child_no" not in committed["result"]


def test_a_parent_already_over_the_cap_still_takes_a_replacement(
    stage: SurfaceStage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """열째 — 이미 상한을 넘은 부모(심은 뒤 상한을 낮춘다)에서도 밝힌 대체가 선다."""
    tree = _full_structure(stage)
    target = tree["children"][0]
    chain = _with_reflection(stage, target)
    monkeypatch.setattr(child_cap, "SAME_STAGE_CHILDREN_MAX", SAME_STAGE_CHILDREN_MAX - 2)

    plain = _draft(stage, "새 동작", BEHAVIOUR, tree["structure"], None)
    draft_no = _open(stage, "고친 동작", tree["structure"], target)
    committed = _commit(stage, draft_no, tree["structure"], replacement_reason_no=chain["reflection"])

    assert _fault(plain, REASON_CHILDREN_AT_CAP)["code"] == REFUSAL_COMMIT_FIRST
    assert committed["ok"], committed
    assert len(_current_children(stage, tree["structure"], BEHAVIOUR)) == SAME_STAGE_CHILDREN_MAX


def test_the_descriptions_carry_the_two_arguments_and_six_reasons(stage: SurfaceStage) -> None:
    """열한째 — create_draft와 확정 네 문의 설명에 두 인자와 사유 여섯이 선다."""
    descriptions = {spec.name: spec.description for spec in build_catalog(stage.assembly)}
    commits = (
        "commit_draft",
        "modify_and_commit_draft",
        "commit_draft_as_verdict",
        "modify_and_commit_draft_as_verdict",
    )

    assert "replaces_no" in descriptions["create_draft"]
    for name in commits:
        assert "replacement_reason_no" in descriptions[name], name
    # 사유 여섯의 대처법은 설명이 아니라 그 경우의 문단에 선다.
    for case, word in (
        ("replaced_not_sibling_at_draft", REASON_REPLACED_NOT_SIBLING),
        ("replaced_not_sibling_at_commit", REASON_REPLACED_NOT_SIBLING),
        ("replaced_not_current", REASON_REPLACED_NOT_CURRENT),
        ("replacement_paths_both", REASON_REPLACEMENT_PATHS_BOTH),
        ("replacement_mismatch", REASON_REPLACEMENT_MISMATCH),
        ("replacement_not_retired", REASON_REPLACEMENT_NOT_RETIRED),
        ("replacement_undeclared", REASON_REPLACEMENT_UNDECLARED),
    ):
        assert word in case_paragraph(case), (case, word)
