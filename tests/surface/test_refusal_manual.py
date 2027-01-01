"""거절은 고칠 값과 그 경우의 대처법 문단을 싣는다.

* 경우 표와 경우 문단은 일대일이고, 표 밖 코드·문단 없는 경우·경우 없는 문단은 표를 읽을 때 죽는다.
* Refusal은 표의 경우 이름으로만 생성되고 코드는 표가 준다; 표 밖의 이름은 생성에서 죽는다.
* 거절을 짓는 자리는 전부 표의 경우를 이름한다(정적 시험) — 표의 경우는 전부 어딘가에서 이름된다.
* 응답 출구는 fault마다 제 경우의 문단 하나를 manual_text로 싣는다(943자 본문 거절은 길이 문단 하나).
* 경우 문단은 500자 안이고, 도구 설명의 REFUSED WHEN 절은 그 문 → 코드 표의 코드 줄 그대로다.
* 문마다 설명은 이 설계 이전보다 길지 않다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, Iterator

import pytest
from surface_stage import CONCEPT, SurfaceStage

from lncontext.body.refusal import Refusal
from lncontext.interface_text import (
    REFUSAL_CASE_CODES,
    REFUSAL_CODE_TOKENS,
    REFUSAL_FIX_ARGUMENT,
    TOOL_REFUSAL_CODES,
    _ENGLISH_TEMPLATES,
    checked_refusal_cases,
    refusal_case_key,
    refusal_code_key,
    text,
)
from lncontextservice.surface.mcp_server import McpServer
from lncontextservice.surface.refusal_manual import MANUAL_KEY, case_paragraph
from lncontextservice.surface.surface_rejection import SurfaceRejection
from lncontext.body.write_thresholds import BODY_MAX_CHARS_DEFAULT
from lncontextservice.surface.tool_catalog import build_catalog, default_catalog
from lncontextservice.surface.write_shapes import draft_text_shapes

# 문단 상한.
_PARAGRAPH_MAX_CHARS = 500
# 이 설계 이전(설계의 설명)의 문마다 설명 길이 — 설명이 이보다 길어지지 않는다.
_DESCRIPTION_CHARS_BEFORE: Dict[str, int] = {
    # 표와 산문에 noun·noun_reflection 독립 chain 이 더해졌다. concept 의 산문이 전용 문의
    # 한 문장(주어·동사·목적어·이유)으로 바뀌고 USE_OTHER_TOOL 한 줄이 더해졌다.
    # structure 의 산문이 부모의 너비를 소스 파일 하나로 적는다.
    "create_draft": 21541,
    "commit_draft": 11218, "modify_and_commit_draft": 11668,
    "commit_draft_as_verdict": 11504, "modify_and_commit_draft_as_verdict": 11972, "discard_draft": 1701,
    "move_subtree_if_none_resolved": 3801, "move_leaf_to_other_stage": 5023, "move_concept_subtree": 3855,
    "supersede_node_by_newer_leaf": 4113, "split_node_by_chunks": 4836,
    "mark_citation_as_reflection_followup": 4311, "claim_parent_coverage": 2372, "set_node_priority": 1442,
    "defer_node_until": 1806, "cancel_node_deferral": 1053, "close_node_as_legacy": 2049,
    "mark_citation_as_takeover": 2498, "send_project_message": 2667, "get_project_messages": 2111,
    "wait_for_project_message": 1939,
    # 함수에 넣는 chain 의 문.
    "get_work_chain_omitting_bodies_in_context": 3044,
    # 설계자가 사람에게 올리는 법의 칸이 더해졌다. 역할 표에 noun chain 이 더해졌다.
    "declare_roles": 2941,
    # 축과 함께 읽는 닫음 node 의 칸과 고지가 더해졌다. index_behind_newest 의 뜻과 할 일이
    # incomplete_parts 줄에 더해졌다. get_nodes 는 outside_open_count 한 줄.
    # retrieve 는 문턱 인자 하나와 고정된 수의 문장, 응답 칸 넷·고지 둘이 더해지고 축어 계수가 걷혔다.
    "retrieve_nodes": 10076, "get_nodes": 8224,
    "get_changelog_of_node": 2567, "get_node_revision": 2236, "get_subtree": 6621,
    "get_unresolved_leaves": 5187, "get_links_around_nodes": 3290,
    # 베스트 프랙티스 예시의 절이 더해졌다.
    "get_waiting_work": 3413,
    "get_changelog_during_period": 3892, "get_upstream_report": 4132, "export_to_backup": 3299,
    # 인자 하나와 응답 칸 셋이 더해졌다.
    "plan_recovery_merge": 3476, "get_recovery_merge": 2169, "decide_recovery_bundle": 2878,
    "apply_recovery_merge": 3016, "rehearse_recovery_merge": 2361, "get_recovery_origin": 975,
    # The door reads the registered projects' stores itself and names the ones it could not read.
    "get_unread_project_messages": 1168,
    # 명사·컨셉의 전용 문 넷 — 처음 선 길이가 상한이다.
    "create_noun_draft": 1601, "modify_and_commit_noun_draft": 1922,
    # 두 컨셉 문은 결정 세탁 금지 문장과 한 단어 동사의 한도가 더해졌다.
    # 구조로 이어지는 컨셉의 너비가 소스 파일 하나라는 문장이 더해졌다.
    "create_concept_draft": 2700, "modify_and_commit_concept_draft": 2980,
}


# ------------------------------------------------------------------ 표와 문단


def test_the_case_table_and_its_paragraphs_are_one_to_one() -> None:
    prefix = refusal_case_key("")
    paragraphs = {key[len(prefix):] for key in _ENGLISH_TEMPLATES if key.startswith(prefix)}
    assert paragraphs == set(REFUSAL_CASE_CODES)
    assert set(REFUSAL_CASE_CODES.values()) <= set(REFUSAL_CODE_TOKENS)
    for code in REFUSAL_CODE_TOKENS:
        assert text(refusal_code_key(code)).startswith(f"{code} — ")


def test_a_table_row_without_a_paragraph_dies_when_the_table_is_read() -> None:
    templates = dict(_ENGLISH_TEMPLATES)
    del templates[refusal_case_key("arg_too_long")]
    with pytest.raises(ValueError, match="cases without a paragraph: \\['arg_too_long'\\]"):
        checked_refusal_cases(REFUSAL_CASE_CODES, templates)
    with pytest.raises(ValueError, match="code outside the seven"):
        checked_refusal_cases({**REFUSAL_CASE_CODES, "arg_too_long": "TRY_HARDER"}, _ENGLISH_TEMPLATES)
    with pytest.raises(ValueError, match="paragraphs without a case: \\['arg_too_long'\\]"):
        checked_refusal_cases(
            {case: code for case, code in REFUSAL_CASE_CODES.items() if case != "arg_too_long"},
            _ENGLISH_TEMPLATES,
        )


def test_every_case_paragraph_stays_within_its_cap() -> None:
    over = {case: len(case_paragraph(case)) for case in REFUSAL_CASE_CODES
            if len(case_paragraph(case)) > _PARAGRAPH_MAX_CHARS}
    assert over == {}


# ------------------------------------------------------------------ 생성


def test_a_refusal_takes_its_code_from_the_table_and_an_unknown_case_dies() -> None:
    refusal = Refusal(case="arg_missing", values={"argument_name": "x", "expected": "required"})
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert "case" not in refusal.as_dict()
    with pytest.raises(ValueError, match="outside the case table"):
        Refusal(case="no_such_case", values={"argument_name": "x", "expected": "required"})


def test_fix_argument_without_expected_or_node_state_cannot_stand() -> None:
    with pytest.raises(ValueError, match="required key sets"):
        Refusal(case="node_absent", values={"argument_name": "node_no", "node_no": 3})
    Refusal(case="node_absent", values={"argument_name": "node_no", "node_state": "absent"})


# ------------------------------------------------------------------ 출구


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def test_a_943_character_body_carries_the_body_length_paragraph_alone(stage: SurfaceStage) -> None:
    specs = {spec.name: spec for spec in build_catalog(stage.assembly)}
    answer = specs["create_draft"].call({
        "summary_text": "넘는 본문", "body_text": "가" * 943, "stage_name": CONCEPT,
        "parent_no": stage.generation(),
    })
    assert answer["ok"] is False, answer
    (fault,) = answer["rejection"]["faults"]
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["expected"] == {"max_chars": 900} and fault["actual"] == 943
    assert fault[MANUAL_KEY] == case_paragraph("body_too_long")
    assert "REFUSED WHEN" not in fault[MANUAL_KEY] and "COMMIT_FIRST" not in fault[MANUAL_KEY]


def test_the_mcp_answer_carries_the_case_paragraph_too(stage: SurfaceStage) -> None:
    server = McpServer(build_catalog(stage.assembly))
    reply = server.handle({
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "get_upstream_report", "arguments": {}},
    })
    assert reply is not None
    payload = reply["result"]["content"][0]["text"]
    assert case_paragraph("upstream_target_missing").split(" ")[0] in payload
    assert "REFUSED WHEN" not in payload


# ------------------------------------------------------------------ 설명


def _refused_when(description: str) -> str:
    body = description.split("\nREFUSED WHEN\n", 1)[1]
    return body.split("\n\n", 1)[0]


def test_every_refused_when_section_is_its_door_s_code_lines() -> None:
    specs = {spec.name: spec for spec in default_catalog()}
    assert sorted(specs) == sorted(TOOL_REFUSAL_CODES)
    for name, spec in specs.items():
        expected = "\n".join(
            f"  {text(refusal_code_key(code))}" for code in REFUSAL_CODE_TOKENS if code in TOOL_REFUSAL_CODES[name]
        )
        assert _refused_when(spec.description) == expected, name


def test_no_door_s_description_grew() -> None:
    grown = {
        spec.name: (len(spec.description), _DESCRIPTION_CHARS_BEFORE[spec.name])
        for spec in default_catalog()
        if len(spec.description) > _DESCRIPTION_CHARS_BEFORE[spec.name]
    }
    assert grown == {}


# ------------------------------------------------------------ 본문의 넘침


_SHORTEN = (
    "Shorten it to max_chars or fewer; for body_text the limit does not count summary_text, so move a second point into "
    "its own node.")
_DOORS_THAT_TAKE_A_BODY = ("create_draft", "modify_and_commit_draft", "modify_and_commit_draft_as_verdict")


def test_the_two_paragraphs_of_a_text_over_its_limit() -> None:
    """설계에는 나누기만, 그 밖에는 그 결정 전의 글 — 줄이는 길과 나누는 길을 둘 다 말한다."""
    said = case_paragraph("body_too_long")
    assert said.endswith(
        "Divide it: give each item a node of its own under the same parent and join them with sibling_complement_nos or "
        "cited_nos.")
    assert "horten" not in said and "holds more than one item" not in said
    assert case_paragraph("arg_too_long").endswith(_SHORTEN)


@pytest.mark.parametrize("tool", _DOORS_THAT_TAKE_A_BODY)
@pytest.mark.parametrize("stage_name, case", [
    (CONCEPT, "body_too_long"), ("structure", "body_too_long"), ("behaviour", "body_too_long"),
    ("implementation", "arg_too_long"), ("integration", "arg_too_long"), ("reflection", "arg_too_long"),
    ("generation", "arg_too_long"), ("idea", "arg_too_long"),
])
def test_an_over_long_body_is_refused_by_the_stage_it_is_written_to_and_changes_nothing(
    stage: SurfaceStage, tool: str, stage_name: str, case: str,
) -> None:
    specs = {spec.name: spec for spec in build_catalog(stage.assembly)}
    arguments = {"summary_text": "넘는 본문", "body_text": "가" * 901, "stage_name": stage_name,
                 "parent_no": stage.generation()}
    # 열린 초안은 concept 아래 structure 다 — concept 의 초안은 그 전용 문으로만 열린다.
    concept = int(stage.plant("열린 초안의 컨셉", CONCEPT)["result"]["node_no"])
    draft = stage.draft("열린 초안", "structure", concept)["result"]["draft_no"]
    if tool != "create_draft":
        # 초안의 stage 는 structure 이고 판정은 이 호출이 주는 stage 로 한다.
        arguments["draft_no"] = draft
    answer = specs[tool].call(arguments)
    [fault] = answer["rejection"]["faults"]
    assert (fault["code"], fault["argument_name"]) == (REFUSAL_FIX_ARGUMENT, "body_text")
    assert fault["expected"] == {"max_chars": 900} and fault["actual"] == 901
    assert fault[MANUAL_KEY] == case_paragraph(case)
    # 열린 초안은 그대로이고 900자는 통과한다(글이 크게 달라 한 번 다시 대면한 뒤다).
    final = {**arguments, "draft_no": draft, "body_text": "가" * 900, "stage_name": "structure", "parent_no": concept}
    assert specs["modify_and_commit_draft"].call(final)["rejection"]["faults"][0]["code"] == "RETRY_SAME"
    kept = specs["modify_and_commit_draft"].call(final)
    assert kept["ok"], kept


@pytest.mark.parametrize("tool", _DOORS_THAT_TAKE_A_BODY)
def test_where_no_definition_is_known_no_stage_is_a_design(tool: str) -> None:
    """정의를 모르는 꼴 검증은 넘친 본문을 여느 글로 거절한다.

    저장소 전의 광고(default_catalog)는 본문 상한을 싣지 않아 꼴이 본문 길이를 보지 않는다 — 상한을
    아는 같은 한 벌의 꼴을 설계 stage 목록 없이 부른다.
    """
    shape = getattr(draft_text_shapes(BODY_MAX_CHARS_DEFAULT), tool)
    arguments = {"summary_text": "넘는 본문", "body_text": "가" * 901, "stage_name": CONCEPT, "parent_no": 1}
    if tool != "create_draft":
        arguments["draft_no"] = 2
    with pytest.raises(SurfaceRejection) as caught:
        shape.accept(arguments)
    assert caught.value.refusal().case == "arg_too_long"


def test_a_summary_over_its_limit_is_still_shortened(stage: SurfaceStage) -> None:
    specs = {spec.name: spec for spec in build_catalog(stage.assembly)}
    answer = specs["create_draft"].call({
        "summary_text": "가" * 121, "body_text": "본문", "stage_name": CONCEPT, "parent_no": stage.generation(),
    })
    [fault] = answer["rejection"]["faults"]
    assert fault["argument_name"] == "summary_text" and fault[MANUAL_KEY] == case_paragraph("arg_too_long")


def test_only_the_body_of_a_node_is_declared_so(stage: SurfaceStage) -> None:
    """글의 상한을 가진 다른 인자는 줄이는 쪽이다 — 새 인자가 이 경우를 밝히면 여기서 보인다."""
    found = {
        (spec.name, field.name) for spec in build_catalog(stage.assembly) for field in spec.shape.fields()
        if field.divided_when_over
    }
    assert found == {(tool, "body_text") for tool in (
        "create_draft", "modify_and_commit_draft", "modify_and_commit_draft_as_verdict")}
