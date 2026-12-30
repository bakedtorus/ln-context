"""Every write door judges the caller's role, or stands by name in the list of doors that do not.

* supersede_node_by_newer_leaf, split_node_by_chunks, move_subtree_if_none_resolved, move_concept_subtree and
  mark_citation_as_reflection_followup judge the stage of the node they change: undeclared is ``role_unset``, a role
  without that stage is ``role_stage_outside``, nothing changes on either refusal, and the role that writes the
  stage passes the role judgement (what the door's own op says after that is not this test's subject);
* a write door of the catalogue is either judged or named, with its reason, in ``_UNJUDGED``;
* an integration that stands already is the implementer's: the way up is open only to a new
  reproduction, so no other role moves, divides, replaces or reports on one;
* HOW_TO_USE and README say what the doors do now: no ``outside_role_write`` notice is left, and HOW_TO_USE 2.8 names
  the refusal of a design act.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Tuple

import pytest
from surface_stage import CONCEPT, INTEGRATION, IMPLEMENTATION, REFLECTION, STRUCTURE, BEHAVIOUR, SurfaceStage

from lncontext.interface_text import (
    TOOL_CREATE_CONCEPT_DRAFT,
    TOOL_CREATE_NOUN_DRAFT,
    TOOL_MODIFY_AND_COMMIT_CONCEPT_DRAFT,
    TOOL_MODIFY_AND_COMMIT_NOUN_DRAFT,
    REFUSAL_FIX_ARGUMENT,
    ROOT_NODE_NO,
    TOOL_APPLY_RECOVERY_MERGE,
    TOOL_CANCEL_NODE_DEFERRAL,
    TOOL_CLAIM_PARENT_COVERAGE,
    TOOL_CLOSE_NODE_AS_LEGACY,
    TOOL_COMMIT_DRAFT,
    TOOL_COMMIT_DRAFT_AS_VERDICT,
    TOOL_CREATE_DRAFT,
    TOOL_DECIDE_RECOVERY_BUNDLE,
    TOOL_DEFER_NODE_UNTIL,
    TOOL_DISCARD_DRAFT,
    TOOL_EXPORT_TO_BACKUP,
    TOOL_MARK_CITATION_AS_REFLECTION_FOLLOWUP,
    TOOL_MARK_CITATION_AS_TAKEOVER,
    TOOL_MODIFY_AND_COMMIT_DRAFT,
    TOOL_MODIFY_AND_COMMIT_DRAFT_AS_VERDICT,
    TOOL_MOVE_CONCEPT_SUBTREE,
    TOOL_MOVE_LEAF_TO_OTHER_STAGE,
    TOOL_MOVE_SUBTREE_IF_NONE_RESOLVED,
    TOOL_PLAN_RECOVERY_MERGE,
    TOOL_SET_NODE_PRIORITY,
    TOOL_DECLARE_ROLES,
    TOOL_SPLIT_NODE_BY_CHUNKS,
    TOOL_SUPERSEDE_NODE_BY_NEWER_LEAF,
)
from lncontextservice.surface.project_message_doors import SEND_PROJECT_MESSAGE
from lncontextservice.surface.refusal_manual import case_paragraph
from lncontextservice.surface.tool_catalog import tool_access_tags

DESIGNER = ["designer"]
IMPLEMENTER = ["implementer"]

# The write doors that judge the caller's role.
_JUDGED = frozenset({
    TOOL_CREATE_DRAFT, TOOL_COMMIT_DRAFT, TOOL_MODIFY_AND_COMMIT_DRAFT, TOOL_COMMIT_DRAFT_AS_VERDICT,
    TOOL_MODIFY_AND_COMMIT_DRAFT_AS_VERDICT, TOOL_MOVE_LEAF_TO_OTHER_STAGE, TOOL_MOVE_SUBTREE_IF_NONE_RESOLVED,
    TOOL_MOVE_CONCEPT_SUBTREE, TOOL_SUPERSEDE_NODE_BY_NEWER_LEAF, TOOL_SPLIT_NODE_BY_CHUNKS,
    TOOL_MARK_CITATION_AS_REFLECTION_FOLLOWUP, TOOL_CLAIM_PARENT_COVERAGE, TOOL_SET_NODE_PRIORITY,
    TOOL_DEFER_NODE_UNTIL, TOOL_CANCEL_NODE_DEFERRAL, TOOL_CLOSE_NODE_AS_LEGACY, TOOL_MARK_CITATION_AS_TAKEOVER,
    # the noun and concept doors are judged on their kind's stage.
    TOOL_CREATE_NOUN_DRAFT, TOOL_MODIFY_AND_COMMIT_NOUN_DRAFT, TOOL_CREATE_CONCEPT_DRAFT,
    TOOL_MODIFY_AND_COMMIT_CONCEPT_DRAFT,
})
# The write doors that do not, each with its reason.
_UNJUDGED = {
    TOOL_DECLARE_ROLES: "it declares the role itself",
    TOOL_EXPORT_TO_BACKUP: "it copies what is recorded and writes no judgement",
    TOOL_PLAN_RECOVERY_MERGE: "a recovery merge moves revisions already written and writes no judgement",
    TOOL_APPLY_RECOVERY_MERGE: "a recovery merge moves revisions already written and writes no judgement",
    TOOL_DECIDE_RECOVERY_BUNDLE: "a recovery merge moves revisions already written and writes no judgement",
    TOOL_DISCARD_DRAFT: "it closes a draft, which was judged when it opened, and writes no node",
    SEND_PROJECT_MESSAGE: "a message to another project's agent is not a record of this store",
}


def test_every_write_door_is_judged_or_named_as_not_judged() -> None:
    writes = {name for name, tag in tool_access_tags().items() if tag != "read"} | {TOOL_DECLARE_ROLES}
    assert _JUDGED.isdisjoint(_UNJUDGED)
    assert writes - _JUDGED - set(_UNJUDGED) == set(), "a write door is neither judged nor named as not judged"
    assert (_JUDGED | set(_UNJUDGED)) - writes == set(), "a door named here is not a write door of the catalogue"


@pytest.fixture()
def stage(tmp_path: Any) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _scene(stage: SurfaceStage) -> Dict[str, int]:
    concept = stage.number_of("결정", CONCEPT)
    other = stage.number_of("다른 결정", CONCEPT)
    structure = stage.number_of("구조", STRUCTURE, concept)
    newer = stage.number_of("새 구조", STRUCTURE, concept, body="저장은 파일이다. 읽기는 캐시를 거친다.")
    behaviour = stage.number_of("동작", BEHAVIOUR, structure)
    implementation = stage.number_of("구현", IMPLEMENTATION, behaviour)
    integration = stage.number_of("시험", INTEGRATION, implementation)
    reflection = stage.number_of("반성", REFLECTION, integration)
    return {"concept": concept, "other": other, "structure": structure, "newer": newer, "reflection": reflection}


def _calls(stage: SurfaceStage, scene: Dict[str, int]) -> List[Tuple[str, str, Callable[[], Dict[str, Any]]]]:
    """(door, the node argument it is judged by, the call) — each call well formed for its door."""
    write = stage.write
    body = stage.body_of
    return [
        (TOOL_SUPERSEDE_NODE_BY_NEWER_LEAF, "node_no", lambda: write.supersede_node_by_newer_leaf({
            "node_no": scene["structure"], "leaf_no": scene["newer"], "reason_no": scene["reflection"],
            "target_expected_body_text": body(scene["structure"]),
            "successor_expected_body_text": body(scene["newer"]),
        })),
        (TOOL_SPLIT_NODE_BY_CHUNKS, "node_no", lambda: write.split_node_by_chunks({
            "node_no": scene["newer"], "expected_body_text": body(scene["newer"]),
            "successor_summary_text": "앞", "successor_addition_text": "앞이다.",
            "successor_chunk_texts": ["저장은 파일이다."],
            "sibling_summary_text": "뒤", "sibling_addition_text": "뒤다.", "sibling_chunk_texts": ["읽기는 캐시를 거친다."],
        })),
        (TOOL_MOVE_SUBTREE_IF_NONE_RESOLVED, "node_no", lambda: write.move_subtree_if_none_resolved({
            "node_no": scene["newer"], "new_parent_no": scene["other"],
            "expected_body_text": body(scene["newer"]), "reason_text": "옮긴다",
        })),
        (TOOL_MOVE_CONCEPT_SUBTREE, "concept_no", lambda: write.move_concept_subtree({
            "concept_no": scene["other"], "new_parent_no": scene["concept"],
            "expected_body_text": body(scene["other"]), "reason_text": "옮긴다",
        })),
        (TOOL_MARK_CITATION_AS_REFLECTION_FOLLOWUP, "followup_no", lambda: write.mark_citation_as_reflection_followup({
            "reflection_no": scene["reflection"], "followup_no": scene["newer"],
            "reflection_expected_body_text": body(scene["reflection"]),
            "followup_expected_body_text": body(scene["newer"]),
        })),
    ]


def _tree(stage: SurfaceStage) -> List[Tuple[Any, ...]]:
    rows = stage.read.get_subtree({"subtree_root_no": ROOT_NODE_NO})["result"]["rows"]
    return sorted((row["node_no"], row.get("current_parent_no"), row["state_tag"], row.get("successor_no")) for row in rows)


def _role_fault(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert answer["ok"] is False, answer
    fault = dict(answer["rejection"]["faults"][0])
    fault["manual_text"] = fault.get("manual_text")
    return fault


def test_the_five_doors_refuse_an_undeclared_caller_and_change_nothing(stage: SurfaceStage) -> None:
    stage.write.declare_roles({"role_names": DESIGNER + IMPLEMENTER + ["reviewer"]})
    scene = _scene(stage)
    stage.write.declare_roles({"role_names": []})
    before = _tree(stage)
    for door, argument, call in _calls(stage, scene):
        fault = _role_fault(call())
        assert (fault["code"], fault["argument_name"]) == (REFUSAL_FIX_ARGUMENT, argument), (door, fault)
        assert fault["manual_text"] == case_paragraph("role_unset"), door
        assert fault["expected"] == DESIGNER and fault["next_tool"] == TOOL_DECLARE_ROLES, (door, fault)
        assert _tree(stage) == before, door


def test_the_five_doors_refuse_a_role_without_the_stage_and_pass_the_role_that_writes_it(stage: SurfaceStage) -> None:
    stage.write.declare_roles({"role_names": DESIGNER + IMPLEMENTER + ["reviewer"]})
    scene = _scene(stage)
    stage.write.declare_roles({"role_names": IMPLEMENTER})
    before = _tree(stage)
    for door, argument, call in _calls(stage, scene):
        fault = _role_fault(call())
        assert fault["manual_text"] == case_paragraph("role_stage_outside"), (door, fault)
        assert fault["argument_name"] == argument and fault["expected"] == DESIGNER, (door, fault)
        assert _tree(stage) == before, door
    stage.write.declare_roles({"role_names": DESIGNER})
    role_cases = {case_paragraph(case) for case in ("role_unset", "role_stage_outside")}
    for door, _, call in _calls(stage, scene):
        answer = call()
        faults = [] if answer["ok"] else answer["rejection"]["faults"]
        assert not any(one.get("manual_text") in role_cases for one in faults), (door, answer)


def _integration_scene(stage: SurfaceStage) -> Dict[str, int]:
    concept = stage.number_of("결정", CONCEPT)
    structure = stage.number_of("구조", STRUCTURE, concept)
    behaviour = stage.number_of("동작", BEHAVIOUR, structure)
    implementation = stage.number_of("구현", IMPLEMENTATION, behaviour)
    other = stage.number_of("다른 구현", IMPLEMENTATION, behaviour)
    integration = stage.number_of("시험", INTEGRATION, implementation, body="저장은 파일이다. 읽기는 캐시를 거친다.")
    newer = stage.number_of("새 시험", INTEGRATION, implementation)
    reflection = stage.number_of("반성", REFLECTION, integration)
    return {"concept": concept, "implementation": implementation, "other": other, "integration": integration,
            "newer": newer, "reflection": reflection}


def _integration_calls(stage: SurfaceStage, scene: Dict[str, int]) -> List[Tuple[str, str, Callable[[], Dict[str, Any]]]]:
    write, body = stage.write, stage.body_of
    integration, newer = scene["integration"], scene["newer"]
    return [
        (TOOL_SUPERSEDE_NODE_BY_NEWER_LEAF, "node_no", lambda: write.supersede_node_by_newer_leaf({
            "node_no": integration, "leaf_no": newer, "reason_no": scene["reflection"],
            "target_expected_body_text": body(integration), "successor_expected_body_text": body(newer),
        })),
        (TOOL_SPLIT_NODE_BY_CHUNKS, "node_no", lambda: write.split_node_by_chunks({
            "node_no": integration, "expected_body_text": body(integration),
            "successor_summary_text": "앞", "successor_addition_text": "앞이다.", "successor_chunk_texts": ["저장은 파일이다."],
            "sibling_summary_text": "뒤", "sibling_addition_text": "뒤다.", "sibling_chunk_texts": ["읽기는 캐시를 거친다."],
        })),
        (TOOL_MOVE_SUBTREE_IF_NONE_RESOLVED, "node_no", lambda: write.move_subtree_if_none_resolved({
            "node_no": newer, "new_parent_no": scene["other"], "expected_body_text": body(newer), "reason_text": "옮긴다",
        })),
        (TOOL_MOVE_LEAF_TO_OTHER_STAGE, "node_no", lambda: write.move_leaf_to_other_stage({
            "node_no": newer, "new_parent_no": scene["other"], "expected_body_text": body(newer), "reason_text": "옮긴다",
            "new_stage_name": INTEGRATION,
        })),
        (TOOL_MARK_CITATION_AS_REFLECTION_FOLLOWUP, "followup_no", lambda: write.mark_citation_as_reflection_followup({
            "reflection_no": scene["reflection"], "followup_no": newer,
            "reflection_expected_body_text": body(scene["reflection"]), "followup_expected_body_text": body(newer),
        })),
        (TOOL_CLAIM_PARENT_COVERAGE, "node_no", lambda: write.work_ledger_doors().claim_parent_coverage(
            {"node_no": newer, "covers_parent_tag": "full"})),
    ]


@pytest.mark.parametrize("role", [DESIGNER, ["reviewer"]])
def test_no_role_without_integration_changes_one_that_stands(stage: SurfaceStage, role: List[str]) -> None:
    stage.write.declare_roles({"role_names": DESIGNER + IMPLEMENTER + ["reviewer"]})
    scene = _integration_scene(stage)
    stage.write.declare_roles({"role_names": role})
    before = _tree(stage)
    for door, argument, call in _integration_calls(stage, scene):
        fault = _role_fault(call())
        assert fault["manual_text"] == case_paragraph("role_stage_outside"), (door, fault)
        assert (fault["argument_name"], fault["expected"]) == (argument, IMPLEMENTER), (door, fault)
        assert _tree(stage) == before, door


def test_the_implementer_is_not_refused_by_role_on_an_integration(stage: SurfaceStage) -> None:
    stage.write.declare_roles({"role_names": DESIGNER + IMPLEMENTER + ["reviewer"]})
    scene = _integration_scene(stage)
    stage.write.declare_roles({"role_names": IMPLEMENTER})
    role_cases = {case_paragraph(case) for case in ("role_unset", "role_stage_outside")}
    for door, _, call in _integration_calls(stage, scene):
        answer = call()
        faults = [] if answer["ok"] else answer["rejection"]["faults"]
        assert not any(one.get("manual_text") in role_cases for one in faults), (door, answer)


@pytest.mark.parametrize("role", [DESIGNER, ["reviewer"]])
def test_a_new_reproduction_stands_and_one_that_replaces_or_reports_does_not(stage: SurfaceStage, role: List[str]) -> None:
    stage.write.declare_roles({"role_names": DESIGNER + IMPLEMENTER + ["reviewer"]})
    scene = _integration_scene(stage)
    stage.write.declare_roles({"role_names": role})
    before = _tree(stage)
    draft = {"summary_text": "재현", "body_text": "재현의 본문", "stage_name": INTEGRATION, "parent_no": scene["implementation"]}
    outside = case_paragraph("role_stage_outside")
    assert _role_fault(stage.write.create_draft({**draft, "replaces_no": scene["integration"]}))["manual_text"] == outside
    drafted = stage.write.create_draft(draft)
    assert drafted["ok"], drafted
    commit = {"draft_no": drafted["result"]["draft_no"], "parent_no": scene["implementation"]}
    for extra in ({"covers_parent_tag": "full"}, {"replacement_reason_no": scene["reflection"]}):
        assert _role_fault(stage.write.commit_draft({**commit, **extra}))["manual_text"] == outside, extra
    assert _tree(stage) == before
    committed = stage.write.commit_draft(commit)
    assert committed["ok"], committed


def test_the_stage_move_judges_the_stage_the_node_leaves(stage: SurfaceStage) -> None:
    stage.write.declare_roles({"role_names": DESIGNER + IMPLEMENTER + ["reviewer"]})
    scene = _integration_scene(stage)
    leaf = stage.number_of("잎 결정", CONCEPT, scene["concept"])
    stage.write.declare_roles({"role_names": IMPLEMENTER})
    before = _tree(stage)
    fault = _role_fault(stage.write.move_leaf_to_other_stage({
        "node_no": leaf, "new_parent_no": scene["implementation"], "expected_body_text": stage.body_of(leaf),
        "reason_text": "구현이었다", "new_stage_name": INTEGRATION,
    }))
    assert (fault["argument_name"], fault["actual"], fault["expected"]) == ("node_no", CONCEPT, DESIGNER)
    assert _tree(stage) == before


ROOT = Path(__file__).resolve().parents[2]


def test_the_manuals_say_what_the_doors_do_now() -> None:
    # The manuals are README, the installer's help topics and the skill's topic files; the ordering refusal
    # is said by its own case paragraph, which the refusal carries as manual_text.
    from lncontextservice.surface.refusal_manual import case_paragraph

    places = [ROOT / "README.md", *sorted((ROOT / "src/lninstallbase/help_topics").glob("*.txt")),
              *sorted((ROOT / "src/lncontext/skills/software-design/ln-context-plugin/references").glob("*.md"))]
    for place in places:
        assert "outside_role_write" not in place.read_text(encoding="utf-8"), place.name
    assert case_paragraph("role_order_outside").strip()
