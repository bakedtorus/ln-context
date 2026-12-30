"""역할의 선언과 역할 경계 — declare_roles 와 쓰기 문의 판정.

과녁:

- 문: 빈 칸은 세우고(changed_flag 참) · 같은 역할은 무변경 · 다른 역할은 경고 수준에서
  고지 없이 바뀌고 강제 수준에서 ``NOT_RECOVERABLE``
  (``role_change_needs_clear``·``/clear``)로 아무것도 안 바뀐다 · 빈 목록은 빈 칸에서
  무동작, 선 칸에서는 변경 · 모르는 이름은 ``FIX_ARGUMENT``(expected 역할의 이름).
- 판정: create_draft·확정 네 문·move_leaf_to_other_stage. 역할을 수행하려면 선언해야 한다:
  선언하지 않은 쓰기와 역할 밖 쓰기는 강도와 상관없이 ``FIX_ARGUMENT``(expected = 그 stage 를 쓰는 역할의
  이름)로 아무것도 쓰지 않는다 · 위로 올리는 길은 선언한 어느 역할에나 허용 · 새 모델 문맥(컴팩션)은
  역할을 비워, 다시 선언하면 그 역할의 안내가 다시 나온다.
- 설정: ``role_policy.json`` 이 없으면 경고 수준 · 틀렸으면 문의 사고(internal_fault).
- 호출자 단위: 서브에이전트의 역할은 부모와 갈린다.
- 모듈 경계: 판정 모듈은 seam 하나만 부르고, seam 은 조립 한 자리만 세운다.
"""

from __future__ import annotations

import ast
import json
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, Iterator

import pytest
from stage_definition_stage import lay
from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    IMPLEMENTATION,
    INTEGRATION,
    REFLECTION,
    STOREHOUSE,
    STRUCTURE,
    SurfaceStage,
)

from lncontext.body import product_stage_ids as ids
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.role_table import RoleRecord
from lncontext.interface_text import REFUSAL_CASE_CODES
from lncontextservice.surface.refusal_manual import case_paragraph
from lncontextservice.hooks import post_tool_dispatch, reminder_hook
from lncontext.interface_text import (
    REASON_ROLE_CHANGE_NEEDS_CLEAR,
    REFUSAL_FIX_ARGUMENT,
    REFUSAL_NOT_RECOVERABLE,
)
from lncontextservice.surface.call_attribution import TOOL_USE_META_KEY
from lncontextservice.surface.mcp_server import build_conversation_server, build_server, direct_attribution

SRC = Path(__file__).resolve().parents[2] / "src" / "lncontext"


@pytest.fixture()
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / ".ln_context").mkdir(parents=True)
    return root


@pytest.fixture()
def stage(project: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(project / ".ln_context" / "store.sqlite3"), declared_roles=())
    try:
        yield built
    finally:
        built.close()


DESIGNER = ["designer"]


def _laid(stage: SurfaceStage, *arguments: Any, **options: Any) -> int:
    """다른 호출자가 누운 재료 하나 — 이 시험의 호출자가 쥔 역할과 무관하다."""
    with stage.another_writer():
        return stage.number_of(*arguments, **options)


def _generation(stage: SurfaceStage) -> int:
    with stage.another_writer():
        return stage.generation()

IMPLEMENTER = ["implementer"]
REVIEWER = ["reviewer"]
POTENTIAL_PROBLEM = "potential_problem"


def _policy(project: Path, content: str) -> None:
    (project / ".ln_context" / "role_policy.json").write_text(content, encoding="utf-8")


def _set(stage: SurfaceStage, *names: str) -> Dict[str, Any]:
    return stage.write.declare_roles({"role_names": list(names)})


def _slot(answer: Dict[str, Any]) -> Dict[str, Any]:
    """The result without the stages' guides and the stage lists — checked in their own tests."""
    return {
        key: value for key, value in answer["result"].items()
        if key not in ("stage_guides", "designer_asking_policy") and not key.endswith("_stage_names")
    }


def _kinds(answer: Dict[str, Any]) -> list:
    return [one["kind_tag"] for one in answer.get("notices", ())]


def _fault(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert answer["ok"] is False, answer
    first = answer["rejection"]["faults"][0]
    assert isinstance(first, dict)
    # 대처법 문단은 그 경우의 것이다 — 값의 비교는 문단을 뗀 나머지로 한다.
    manual = first.pop("manual_text")
    assert manual in {case_paragraph(case) for case in REFUSAL_CASE_CODES}, manual
    return first


# ------------------------------------------------------------ 문


def test_an_empty_slot_is_set_and_the_same_roles_change_nothing(stage: SurfaceStage) -> None:
    first = _set(stage, "reviewer", "designer")
    assert first["ok"], first
    assert _slot(first) == {"role_names": ["designer", "reviewer"], "changed_flag": True, "role_policy": "warn"}
    again = _set(stage, "designer", "reviewer")
    assert _slot(again) == {"role_names": ["designer", "reviewer"], "changed_flag": False, "role_policy": "warn"}
    assert "notices" not in again


def test_the_answer_lists_the_union_of_the_held_roles_stages(stage: SurfaceStage) -> None:
    one = _set(stage, *IMPLEMENTER)["result"]
    assert one["writing_stage_names"] == ["implementation", "integration"]
    assert one["todo_stage_names"] == ["behaviour", "implementation"]
    assert "idea" not in one["confronting_stage_names"] and "probe" in one["confronting_stage_names"]
    both = _set(stage, *IMPLEMENTER, *REVIEWER)["result"]
    assert both["writing_stage_names"] == [
        "idea_reflection", "probe_reflection", "implementation", "integration", "reflection", "noun_reflection",
    ]
    assert both["todo_stage_names"] == ["behaviour", "implementation", "integration"]
    designer = _set(stage, *DESIGNER)["result"]
    # idea 는 대면에 서고 할 일에는 서지 않는다.
    assert "idea" in designer["confronting_stage_names"] and "idea" not in designer["todo_stage_names"]
    assert designer["todo_stage_names"] == ["concept", "structure", "reflection"]
    assert not any(POTENTIAL_PROBLEM in one for key in designer if key.endswith("_stage_names") for one in designer[key])


def test_an_empty_list_is_a_no_op_on_an_empty_slot(stage: SurfaceStage) -> None:
    answer = _set(stage)
    assert _slot(answer) == {"role_names": [], "changed_flag": False, "role_policy": "warn"}


def test_a_change_takes_effect_under_warn_without_a_notice(stage: SurfaceStage) -> None:
    _set(stage, "implementer")
    changed = _set(stage, "reviewer")
    assert _slot(changed) == {"role_names": ["reviewer"], "changed_flag": True, "role_policy": "warn"}
    # 역할을 바꾸는 것은 다른 역할의 일을 하는 정상의 길이다 — 고지가 없다.
    assert "notices" not in changed
    # 선 칸을 비우는 것도 변경이다.
    cleared = _set(stage)
    assert _slot(cleared) == {"role_names": [], "changed_flag": True, "role_policy": "warn"}
    assert "notices" not in cleared


def test_a_change_is_refused_under_refuse_and_nothing_changes(
    project: Path, stage: SurfaceStage,
) -> None:
    _policy(project, json.dumps({"boundary": "refuse"}))
    assert _set(stage, "implementer")["result"]["changed_flag"] is True
    fault = _fault(_set(stage, "implementer", "reviewer"))
    assert fault == {
        "code": REFUSAL_NOT_RECOVERABLE,
        "reason_tag": REASON_ROLE_CHANGE_NEEDS_CLEAR,
        "remedy_command": "/clear",
        # 이 세션에 적힌 역할 — 그것은 /clear 없이 다시 선언한다.
        "previous_role_names": ["implementer"],
    }
    assert _slot(_set(stage, "implementer")) == {
        "role_names": ["implementer"], "changed_flag": False, "role_policy": "refuse",
    }


@pytest.mark.parametrize("names, case, expected", [
    (["designer", "nope"], "role_name_unknown", ["designer", "implementer", "reviewer"]),
    (["concept"], "role_name_unknown", ["designer", "implementer", "reviewer"]),
    # 거절이 받은 글을 그대로 되돌리므로 식별자 꼴이 응답에 선다.
    pytest.param(
        ["role_skmsmb8zgz"], "role_name_is_an_id", ["designer", "implementer", "reviewer"],
        marks=pytest.mark.ids_in_text,
    ),
])
def test_a_name_that_is_no_role_is_refused_at_the_entrance(
    stage: SurfaceStage, names: list, case: str, expected: list,
) -> None:
    raw = _set(stage, *names)
    assert raw["rejection"]["faults"][0]["manual_text"] == case_paragraph(case)
    fault = _fault(raw)
    assert (fault["code"], fault["argument_name"], fault["expected"]) == (REFUSAL_FIX_ARGUMENT, "role_names", expected)
    assert fault["actual"] == [names[-1]]
    assert stage.read.get_unresolved_leaves({})["result"]["role_names"] is None


def test_a_malformed_policy_is_an_internal_fault_not_a_default(
    project: Path, stage: SurfaceStage,
) -> None:
    server = build_server(stage.assembly)
    for content in ('{"boundary": "sometimes"}', '{"strength": "warn"}', "{broken"):
        _policy(project, content)
        answered = server.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "declare_roles", "arguments": {"role_names": ["designer"]}},
        })
        assert answered is not None
        surface = json.loads(answered["result"]["content"][0]["text"])
        assert surface["ok"] is False and "fault" in surface, surface


# ------------------------------------------------------------ 판정


@pytest.mark.parametrize("policy", ["warn", "refuse"])
def test_writes_outside_the_set_are_refused_under_either_policy(
    project: Path, stage: SurfaceStage, policy: str,
) -> None:
    concept = _laid(stage, "컨셉", CONCEPT)
    _set(stage, *IMPLEMENTER)
    _policy(project, json.dumps({"boundary": policy}))

    fault = _fault(stage.draft("구조", STRUCTURE, concept))
    # 거절은 다음 문을 이름하고, refuse 에서는 이 세션에 적힌 역할을 함께 싣는다.
    previous = {"previous_role_names": IMPLEMENTER} if policy == "refuse" else {}
    assert fault == {"code": REFUSAL_FIX_ARGUMENT, "argument_name": "stage_name",
                     "expected": DESIGNER, "actual": STRUCTURE, "next_tool": "declare_roles", **previous}
    if policy == "warn":
        # 거절은 역할을 바꾸라고 안내하고, 그 역할을 선언하면 같은 쓰기가 선다.
        assert _set(stage, *fault["expected"])["ok"]
        assert stage.draft("구조", STRUCTURE, concept)["ok"]


def test_an_undeclared_write_is_refused_and_declaring_opens_it_with_the_roles_guidance(
    stage: SurfaceStage,
) -> None:
    refused = stage.draft("기본 세대", "generation", 0)
    assert "declare_roles" in refused["rejection"]["faults"][0]["manual_text"]
    fault = _fault(refused)
    assert fault == {"code": REFUSAL_FIX_ARGUMENT, "argument_name": "stage_name",
                     "expected": DESIGNER, "actual": "generation", "next_tool": "declare_roles"}
    declared = _set(stage, *fault["expected"])
    assert declared["ok"] and any(one["text"].startswith("**Designer**") for one in declared["result"]["stage_guides"])
    assert stage.draft("기본 세대", "generation", 0)["ok"]


def test_a_new_model_context_unsets_the_roles_and_the_guidance_comes_again(project: Path) -> None:
    from lncontext.interface_text import ROOT_NODE_NO
    from lncontextservice.surface.compaction_mark import CompactionMark

    database = str(project / ".ln_context" / "store.sqlite3")
    stage = SurfaceStage(database, declared_roles=())
    try:
        assert _set(stage, *DESIGNER)["result"]["stage_guides"]
        generation = _laid(stage, "세대", "generation", ROOT_NODE_NO)
        CompactionMark.beside(database).stamp(2_000_000_000.0)
        # 새 문맥의 첫 문이 장부를 소비하지 않는 문이어도 역할은 미선언이다 — 지도도 우선순위 문도 그렇게 읽는다.
        assert stage.read.get_unresolved_leaves({})["result"]["role_names"] is None
        unset = _fault(stage.write.work_ledger_doors().set_node_priority({"node_no": generation, "priority_tag": "now"}))
        assert unset["expected"] == DESIGNER and unset["actual"] == []
        # 역할만 재는 초안은 뿌리 아래 idea 다 — concept 의 초안은 그 전용 문으로만 열린다.
        fault = _fault(stage.draft("착상", "idea", ROOT_NODE_NO))
        assert fault["expected"] == DESIGNER
        assert stage.read.get_unresolved_leaves({})["result"]["role_names"] is None
        again = _set(stage, *DESIGNER)
        assert again["result"]["changed_flag"] is True and again["result"]["stage_guides"]
        assert stage.draft("착상", "idea", ROOT_NODE_NO)["ok"]
    finally:
        stage.close()


def test_roles_declared_before_required_roles_read_as_undeclared(project: Path, stage: SurfaceStage) -> None:
    """역할 필수 앞의 옛 칸(표시 없는 칸)은 미선언이다 — 그 문맥은 지금 역할의 지침을 받지 않았다."""
    from lncontextservice.surface.session_state import (
        ROLES_RULE, ROLES_RULE_VERSION, ROLE_IDS, SessionStateFile,
    )

    state = SessionStateFile.beside(str(project / ".ln_context" / "store.sqlite3"))
    assert state is not None
    state.set_role_ids_for("claude:sess-old", (ids.REVIEWER_ID,))
    assert state.role_ids_for("claude:sess-old") == (ids.REVIEWER_ID,)
    raw = json.loads(state.path.read_text(encoding="utf-8"))
    assert raw["sessions"]["claude:sess-old"][ROLES_RULE] == ROLES_RULE_VERSION
    del raw["sessions"]["claude:sess-old"][ROLES_RULE]
    state.path.write_text(json.dumps(raw), encoding="utf-8")
    assert raw["sessions"]["claude:sess-old"][ROLE_IDS] == [ids.REVIEWER_ID]
    assert state.role_ids_for("claude:sess-old") == ()
    state.set_role_ids_for("claude:sess-old", ())
    assert ROLES_RULE not in json.loads(state.path.read_text(encoding="utf-8"))["sessions"]["claude:sess-old"]


def test_writes_inside_the_set_and_the_reproduction_are_quiet(
    project: Path, stage: SurfaceStage,
) -> None:
    concept = _laid(stage, "컨셉", CONCEPT)
    structure = _laid(stage, "구조", STRUCTURE, concept)
    behaviour = _laid(stage, "동작", BEHAVIOUR, structure)
    _set(stage, *IMPLEMENTER)
    _policy(project, json.dumps({"boundary": "refuse"}))

    implementation = stage.plant("구현", IMPLEMENTATION, behaviour)
    assert implementation["ok"] and not _kinds(implementation)
    integration = stage.plant("재현", INTEGRATION, implementation["result"]["node_no"])
    assert integration["ok"] and not _kinds(integration)
    # 위로 올리는 길(재현 integration)은 설계자에게도 열려 있다.
    _set(stage, *DESIGNER)
    assert stage.plant("설계자의 재현", INTEGRATION, implementation["result"]["node_no"])["ok"]
    _set(stage, *IMPLEMENTER)
    # reflection 은 리뷰어가 쓴다 — verdict 없는 reflection 도 역할 밖이라 초안부터
    # 거절되고, 그러니 verdict 를 달 자리도 서지 않는다.
    fault = _fault(stage.draft("verdict 없는 반성", REFLECTION, integration["result"]["node_no"]))
    assert fault == {"code": REFUSAL_FIX_ARGUMENT, "argument_name": "stage_name",
                     "expected": REVIEWER, "actual": REFLECTION, "next_tool": "declare_roles",
                     "previous_role_names": IMPLEMENTER}


def test_a_reflection_without_verdict_outside_the_set_is_refused_under_warn(
    stage: SurfaceStage,
) -> None:
    concept = _laid(stage, "컨셉", CONCEPT)
    structure = _laid(stage, "구조", STRUCTURE, concept)
    behaviour = _laid(stage, "동작", BEHAVIOUR, structure)
    _set(stage, *IMPLEMENTER)

    implementation = stage.plant("구현", IMPLEMENTATION, behaviour)
    integration = stage.plant("재현", INTEGRATION, implementation["result"]["node_no"])
    fault = _fault(stage.draft("verdict 없는 반성", REFLECTION, integration["result"]["node_no"]))
    assert fault["expected"] == REVIEWER and fault["actual"] == REFLECTION


def test_a_verdict_needs_the_reviewer(stage: SurfaceStage) -> None:
    concept = _laid(stage, "컨셉", CONCEPT)
    structure = _laid(stage, "구조", STRUCTURE, concept)
    behaviour = _laid(stage, "동작", BEHAVIOUR, structure)
    implementation = _laid(stage, "구현", IMPLEMENTATION, behaviour)
    integration = _laid(stage, "시험", INTEGRATION, implementation)
    drafted = stage.draft("반성", REFLECTION, integration)
    assert drafted["ok"]
    _set(stage, *IMPLEMENTER)
    fault = _fault(stage.write.commit_draft_as_verdict(
        {"draft_no": drafted["result"]["draft_no"], "parent_no": integration}
    ))
    assert fault["expected"] == REVIEWER and fault["actual"] == REFLECTION


def test_refuse_writes_nothing_and_asks_for_a_stage_in_the_set(
    project: Path, stage: SurfaceStage,
) -> None:
    concept = _laid(stage, "컨셉", CONCEPT)
    _set(stage, *IMPLEMENTER)
    _policy(project, json.dumps({"boundary": "refuse"}))

    fault = _fault(stage.draft("구조", STRUCTURE, concept))
    assert fault == {"code": REFUSAL_FIX_ARGUMENT, "argument_name": "stage_name",
                     "expected": DESIGNER, "actual": STRUCTURE, "next_tool": "declare_roles",
                     "previous_role_names": IMPLEMENTER}
    # idea 는 설계자의 역할이 쓴다.
    assert _fault(stage.draft("구상", STOREHOUSE, 0))["expected"] == DESIGNER


def test_a_stage_no_role_writes_is_refused_with_no_role_to_take(project: Path) -> None:
    """쓰는 역할이 없는 stage — expected 가 비고 문단이 정의를 고치라고 말한다."""
    unwritten = replace(PRODUCT_DEFINITION, roles=tuple(
        replace(one, writes=tuple(stage for stage in one.writes if stage != ids.PROBE_ID), orders_work=False)
        for one in PRODUCT_DEFINITION.roles
    ))
    stage = SurfaceStage(str(project / ".ln_context" / "other.sqlite3"), initial_definition=unwritten)
    try:
        generation = _generation(stage)
        _set(stage, *DESIGNER)
        raw = stage.draft("관측", "probe", 0)
        assert raw["rejection"]["faults"][0]["manual_text"] == case_paragraph("role_stage_unwritten")
        assert _fault(raw)["expected"] == []
        ordered = stage.write.work_ledger_doors().set_node_priority({"node_no": generation, "priority_tag": "now"})
        assert ordered["rejection"]["faults"][0]["manual_text"] == case_paragraph("role_order_unheld")
    finally:
        stage.close()


def test_ordering_work_needs_a_role_that_orders_work(stage: SurfaceStage) -> None:
    generation = _generation(stage)
    _set(stage, *IMPLEMENTER)
    raw = stage.write.work_ledger_doors().set_node_priority({"node_no": generation, "priority_tag": "now"})
    assert raw["rejection"]["faults"][0]["manual_text"] == case_paragraph("role_order_outside")
    fault = _fault(raw)
    assert (fault["expected"], fault["actual"], fault["next_tool"]) == (DESIGNER, IMPLEMENTER, "declare_roles")


def test_a_role_gone_from_the_definition_reads_as_undeclared(project: Path, stage: SurfaceStage) -> None:
    """판에서 사라진 역할 — 칸은 남고 미선언으로 읽힌다."""
    concept = _laid(stage, "컨셉", CONCEPT)
    assert _set(stage, *IMPLEMENTER)["ok"]
    lay(str(project / ".ln_context" / "store.sqlite3"), lambda standing: replace(standing, roles=tuple(
        one for one in standing.roles if one.role_id != ids.IMPLEMENTER_ID
    )))
    answer = stage.read.get_unresolved_leaves({})["result"]
    assert answer["role_names"] is None
    assert concept in [row["node_no"] for row in answer["entries"]]


def test_a_renamed_role_stays_declared_under_its_new_name(project: Path, stage: SurfaceStage) -> None:
    """칸은 식별자를 쥔다 — 이름이 바뀌어도 그 역할이고, 옛 이름의 선언은 지금 이름을 싣고 거절된다."""
    assert _set(stage, *IMPLEMENTER)["ok"]
    lay(str(project / ".ln_context" / "store.sqlite3"), lambda standing: replace(standing, roles=tuple(
        replace(one, name="구현자") if one.role_id == ids.IMPLEMENTER_ID else one for one in standing.roles
    )))
    assert stage.read.get_unresolved_leaves({})["result"]["role_names"] == ["구현자"]
    raw = _set(stage, *IMPLEMENTER)
    assert raw["rejection"]["faults"][0]["manual_text"] == case_paragraph("role_name_changed")
    assert _fault(raw)["expected"] == ["구현자"]
    assert _slot(_set(stage, "구현자"))["changed_flag"] is False


def test_commit_doors_judge_again(project: Path, stage: SurfaceStage) -> None:
    """초안 뒤에 역할이 섰으면 확정 문이 다시 판정한다 — 초안 그대로의 stage 도."""
    concept = _laid(stage, "컨셉", CONCEPT)
    drafted = stage.draft("구조", STRUCTURE, concept)
    assert drafted["ok"], drafted
    _set(stage, *IMPLEMENTER)
    _policy(project, json.dumps({"boundary": "refuse"}))

    fault = _fault(stage.write.commit_draft(
        {"draft_no": drafted["result"]["draft_no"], "parent_no": concept}
    ))
    assert fault["argument_name"] == "stage_name" and fault["actual"] == STRUCTURE
    assert fault["expected"] == DESIGNER


def test_the_stage_move_judges_the_new_stage(project: Path, stage: SurfaceStage) -> None:
    concept = _laid(stage, "컨셉", CONCEPT, body="컨셉의 본문")
    leaf = _laid(stage, "잎 컨셉", CONCEPT, concept, body="잎의 본문")
    lay(str(project / ".ln_context" / "store.sqlite3"), lambda standing: replace(standing, roles=(
        *standing.roles, RoleRecord("role_decider000", "decider", (ids.CONCEPT_ID,), (), ()),
    )))
    _set(stage, "decider")
    _policy(project, json.dumps({"boundary": "refuse"}))

    fault = _fault(stage.write.move_leaf_to_other_stage({
        "node_no": leaf, "new_parent_no": concept, "expected_body_text": "잎의 본문",
        "reason_text": "구조였다", "new_stage_name": STRUCTURE,
    }))
    assert fault["argument_name"] == "new_stage_name"
    assert fault["expected"] == DESIGNER


# ------------------------------------------------------------ 호출자 단위


def test_a_subagent_has_its_own_roles(project: Path, stage: SurfaceStage) -> None:
    server = build_conversation_server(
        stage.assembly, "ctx-a", attribution=direct_attribution(stage.assembly, "ctx-a"),
    )

    def call(arguments: Dict[str, Any], tool_use: str, agent: str = "") -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "hook_event_name": "PreToolUse", "cwd": str(project), "session_id": "sess-a",
            "tool_name": "mcp__ln-context__declare_roles", "tool_input": {},
            "tool_use_id": tool_use,
        }
        if agent:
            payload["agent_id"] = agent
        assert reminder_hook.main("claude", json.dumps(payload)) == 0
        answered = server.handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "declare_roles", "arguments": arguments,
                       "_meta": {TOOL_USE_META_KEY: tool_use}},
        })
        assert answered is not None
        return json.loads(answered["result"]["content"][0]["text"])

    probe = server.handle({"jsonrpc": "2.0", "id": 9, "method": "tools/call",
                           "params": {"name": "get_subtree", "arguments": {}}})
    assert probe is not None
    assert post_tool_dispatch.dispatch("claude", json.dumps({
        "hook_event_name": "PostToolUse", "cwd": str(project), "session_id": "sess-a",
        "tool_name": "mcp__ln-context__get_subtree", "tool_input": {},
        "tool_response": probe["result"], "tool_use_id": "bind",
    })) == 0

    assert call({"role_names": ["designer"]}, "t1")["result"]["changed_flag"] is True
    child = call({"role_names": ["implementer"]}, "t2", agent="ag-1")
    # 서브에이전트는 빈 칸으로 시작한다 — 부모의 역할을 바꾸지도 물려받지도 않는다.
    assert _slot(child) == {"role_names": ["implementer"], "changed_flag": True, "role_policy": "warn"}
    parent = call({"role_names": ["designer"]}, "t3")
    assert _slot(parent) == {"role_names": ["designer"], "changed_flag": False, "role_policy": "warn"}


# ------------------------------------------------------------ 모듈 경계


def _importers_of(module: str) -> set:
    found = set()
    for path in SRC.parent.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == module:
                found.add(path.relative_to(SRC.parent).as_posix())
    return found


def test_the_boundary_is_one_module_behind_one_seam() -> None:
    """판정을 빼면 seam 하나와 조립 한 줄만 함께 빠진다 — 쓰기 문은 꼴(Protocol)만 안다."""
    assert _importers_of("lncontext.body.role_boundary") == {"lncontextservice/surface/role_gate.py"}
    assert _importers_of("lncontextservice.surface.role_gate") == {"lncontextservice/surface/service_assembly.py"}
    assert "lncontext.body.role_boundary" not in (SRC / "body" / "stage_work.py").read_text(encoding="utf-8")


# ------------------------------------------------------------ 지도와 공급


def test_the_map_takes_the_callers_roles_without_an_argument(stage: SurfaceStage) -> None:
    concept = _laid(stage, "컨셉", CONCEPT)
    structure = _laid(stage, "구조", STRUCTURE, concept)
    behaviour = _laid(stage, "동작", BEHAVIOUR, structure)
    _set(stage)
    unset = stage.read.get_unresolved_leaves({})["result"]
    assert unset["role_names"] is None

    _set(stage, *IMPLEMENTER)
    mine = stage.read.get_unresolved_leaves({})["result"]
    assert mine["role_names"] == ["implementer"]
    assert [row["node_no"] for row in mine["entries"]] == [behaviour]
    assert mine["entries"][0]["next_stage_tags"] == ["implementation"]
    given = stage.read.get_unresolved_leaves({"subtree_root_no": _generation(stage)})["result"]
    assert [row["node_no"] for row in given["entries"]] == [behaviour]


def test_the_supply_carries_the_roles_as_one_data_line(
    project: Path, stage: SurfaceStage,
) -> None:
    from lncontextservice.hooks.hook_site import HookSite
    from lncontextservice.hooks.session_supply_notice import SessionSupplyNotice
    from lncontextservice.surface.session_state import SessionKey, SessionStateFile

    concept = _laid(stage, "컨셉", CONCEPT)
    structure = _laid(stage, "구조", STRUCTURE, concept)
    behaviour = _laid(stage, "동작", BEHAVIOUR, structure)
    other = _laid(stage, "다른 컨셉", CONCEPT)
    database = str(project / ".ln_context" / "store.sqlite3")
    state = SessionStateFile.beside(database)
    assert state is not None
    state.set_role_ids_for("claude:sess-a", (ids.IMPLEMENTER_ID,))

    site = HookSite(database, SessionKey("claude", "sess-a"))
    journal = site.journal("supply_test")
    first = site.supply(journal, site.supply_request("startup"))
    assert first.role_line == "roles: unset"
    assert f"[{other}]" in first.open_work
    rendered = SessionSupplyNotice(first).text()
    assert "roles: unset" in rendered

    resupplied = site.supply(journal, site.supply_request("compact"))
    # 컴팩션 뒤에는 역할을 다시 선언한다 — 지도는 앞의 역할의 일을 그대로 싣는다.
    assert resupplied.role_line.startswith("roles: unset in this new context")
    assert resupplied.role_line.endswith("(they were implementer)")
    assert f"[{behaviour}]" in resupplied.open_work
    assert f"[{other}]" not in resupplied.open_work

    cleared = site.supply(journal, site.supply_request("clear"))
    assert cleared.role_line == "roles: unset"

    # 역할 필수 앞에 선언한 옛 칸(표시 없음)도 그 세션이 하던 역할이다 — 판정은 미선언이지만 재공급은 그 역할을 알린다.
    from lncontextservice.surface.session_state import ROLES_RULE

    raw = json.loads(state.path.read_text(encoding="utf-8"))
    raw["sessions"]["claude:sess-a"].pop(ROLES_RULE)
    state.path.write_text(json.dumps(raw), encoding="utf-8")
    assert state.role_ids_for("claude:sess-a") == ()
    old = site.supply(journal, site.supply_request("compact"))
    assert old.role_line.endswith("(they were implementer)")
