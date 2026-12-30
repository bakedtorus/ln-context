"""거절의 값만으로 **실제로 고쳐진다** — 응대 패턴 일곱의 왕복.

과녁 하나: 거절 응답의 ``faults[0]`` **값만 읽고** 그 코드가 말하는 응대를 하면
같은 일이 그 자리에서 성립한다. 문장이 사라진 뒤 거절이 여전히 «복구 경로»인지는
이 파일이 증명한다 — 코드마다 고침이 다르므로 :data:`_REPAIRS` 가 «코드 → 고침
함수»의 표이고, 각 시험은 (도구, 코드, 조건) 하나를 그 표로 지난다.

코드별 응대:

- ``FIX_ARGUMENT`` — ``argument_name`` 이 가리키는 인자를 고쳐 **같은 문**으로.
- ``COMMIT_FIRST`` — ``requirements`` 가 말하는 항목을 먼저 눕히고 그 번호로.
- ``HANDLE_NODES_FIRST`` — ``node_nos`` 를 ``action_tag`` 대로 먼저 처리하고.
- ``USE_OTHER_TOOL`` — ``tool`` 을 ``arguments`` 로 부른다(그 문이 답이다).
- ``RETRY_SAME`` — 같은 호출을 그대로 다시.
- ``START_OVER`` — 처음부터 다시 연다.
- ``NOT_RECOVERABLE`` — 못 고친다. ``reason_tag`` 와 동반 값이 원인을 식별한다.

★**survey_faults.md 92행의 대응**(이 파일이 덮는 것 · 다른 파일이 덮는 것 · 사라진
것). 행 번호는 그 표의 것이다.

| 행 | 자리 | 지금 |
|---|---|---|
| 1·18 | 근거 인자 결손 | 사라짐 — 선언 required가 먼저 잡는다 |
| 2 | 예약의 층 어휘 | 이 파일 ``stage_tag_outside_vocabulary`` |
| 3·4·5 | 요지·본문의 공백·상한 | 이 파일 ``blank_summary`` · ``summary_over_cap`` |
| 6·7 | 파생 상위 부재 | 이 파일 ``absent_parent`` |
| 8 | 후계 부재 | 이 파일 ``absent_successor`` |
| 9 | 취소 사유 대상 부재 | 이 파일 ``absent_duplicate_target`` |
| 10 | 부모 태그 못 읽음 | 저장 위배 — 요청으로 못 만든다(본체의 자리) |
| 11 | 전이 표 | 이 파일 ``transition_not_allowed`` |
| 12·13 | 병립 대상·조건 | 이 파일 ``absent_complement`` · ``complement_elsewhere`` |
| 14 | 근거 번호 부재 | 이 파일 ``absent_reason`` |
| 15·51 | 근거가 처분 층의 node가 아니다 · 후계가 근거보다 앞선다 | 이 파일 ``reason_is_not_a_reflection`` · ``successor_older_than_its_reason`` |
| 16·17·47 | CAS | 이 파일 ``body_not_current`` |
| 19·20·21 | 삭제의 근거 매듭 덮음 | 문이 내려왔다 |
| 22 | 히트 응답 어휘 | 사라짐 — 확정이 관계 답을 받지 않는다; 그 인자는 이 파일 ``relation_argument_retired`` |
| 23·58 | 예약이 안 열려 있다 | 이 파일 ``discarded_draft`` · ``committed_draft`` |
| 24 | 초안이 이 수명에 없다 | 이 파일 ``draft_body_absent`` |
| 25·26 | 뿌리 선언 정합 | 사라짐 — 뿌리 특례가 걷혔다 |
| 27 | 인용 대상 부재 | 이 파일 ``absent_citation`` |
| 28 | 제시 안 된 번호에 응답 | 표면에서 사라짐 — 본체의 판정은 ``tests/body/test_register_op.py`` |
| 29·56 | 표류 계량 미실림 | 사라짐 — 표면이 늘 잰다 |
| 30 | 등록 표류 문턱 초과 | 이 파일 ``registration_drift`` |
| 31 | 표류 기준 소실 | ``tests/surface/test_write_surface.py`` (재기동 무대) |
| 32 | 처분 값 인자(값 칸이 걷혔다) | 이 파일 ``verdict_argument_undeclared`` |
| 33 | 처분 못 다는 층 | 이 파일 ``verdict_on_a_stage_that_cannot_close`` |
| 34 | 루트 아래 처분 | 이 파일 ``verdict_under_the_root`` |
| 35·44 | 이사·대체의 대상 부재 | 이 파일 ``absent_relocation_target`` · ``absent_supersession_target`` |
| 36·45·53·65·67 | 삭제된 번호 | 삭제 판을 눕히는 문이 없다 — 본체의 자리 |
| 37 | 이사의 새 층 어휘 | 이 파일 ``new_stage_tag_outside_vocabulary`` |
| 38·43 | 제자리 이사 | 사라짐 — 무기록 성공(``tests/body/test_relocate_op.py``) |
| 39 | 재분류인데 자식이 있다 | 이 파일 ``retag_with_children`` |
| 40 | 서브트리에 매듭 | 이 파일 ``subtree_has_verdict`` |
| 41·42 | 새 부모가 제 서브트리 안 | 이 파일 ``parent_in_own_subtree`` |
| 46·50 | 후계가 대상보다 나중이 아니다 | 이 파일 ``successor_not_newer`` |
| 48 | 이미 물러난 끝점 | 이 파일 ``already_superseded`` |
| 49 | 후계에 자식이 있다 | 이 파일 ``successor_has_children`` |
| 52·54·55·57 | 정정의 문 | 문이 내려왔다 |
| 59 | «이미 다룸»에 대상 번호 결손 | 이 파일 ``duplicate_without_target`` |
| 60·63·71 | 빈 배열 | 이 파일 ``empty_stage_scope`` · ``empty_state_filter`` · ``empty_seeds`` |
| 61 | 검색 스코프의 층 어휘 | 이 파일 ``scope_outside_vocabulary`` |
| 62 | 상태 필터 어휘 | 이 파일 ``state_outside_vocabulary`` |
| 64·66 | 기점 부재 | 이 파일 ``absent_subtree_origin`` · ``absent_todo_origin`` |
| 68·69 | 이력의 번호 부재 | 이 파일 ``absent_changelog_node`` · ``absent_revision_node`` |
| 70 | 판 서수 범위 밖 | 이 파일 ``revision_ordinal_out_of_range`` |
| 72 | seed 부재 | 이 파일 ``absent_seed`` |
| 73 | 번호 묶음 상한 | 이 파일 ``bundle_over_the_cap`` |
| 74·79 | 예산·줄 수 범위 밖 | 이 파일 ``row_max_out_of_range`` · ``node_max_over_ceiling`` · 하한 ``depth_max_below_zero`` · ``radius_max_below_zero`` |
| 75 | 선언 밖 키 | 이 파일 ``undeclared_argument`` |
| 76 | 필수 결손 | 이 파일 ``missing_required_argument`` |
| 77 | 문자열 상한 | 이 파일 ``summary_over_cap`` |
| 78 | 꼴 불일치 | 이 파일 ``wrong_kind`` |
| 80 | 시각 형식 | 이 파일 ``unreadable_time`` |
| 81·82 | 사유가 공백뿐 | 이 파일 ``blank_discard_reason`` · ``blank_move_reason`` |
| 83 | 잠긴 삭제 | 문이 내려왔다 |
| 84 | 쓰기 자원이 안 섰다 | 이 파일 ``test_a_writer_out_of_service_is_not_recoverable`` |
| 85·86 | 큐 드롭·잠금 경합 | 이 파일 ``test_a_dropped_write_asks_for_the_same_call_again`` |
| 87 | 임베더 사망 | ``tests/surface/test_write_surface.py`` |
| 88 | arguments가 객체 아님 | ``tests/surface/test_mcp_server.py`` |
| 89·90 | 저장소 부재 | ``tests/surface/test_mcp_server.py`` · ``test_store_discovery.py`` |
| 91 | 이름이 계약 밖 | ``tests/surface/test_mcp_server.py`` |
| 92 | 사고 | ``tests/surface/test_mcp_server.py`` |
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Set, Tuple

import pytest
from stage_definition_stage import definition_of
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

from lncontext.body.write_thresholds import REGISTRATION_DRIFT_THRESHOLD
from lncontext.interface_text import REFUSAL_CASE_CODES, TOOL_REFUSAL_CODES, refusal_case_key, text

from lncontext.interface_text import (
    ACTION_MOVE,
    EXPECTED_ISO8601,
    EXPECTED_NON_BLANK,
    EXPECTED_NON_ROOT,
    EXPECTED_OUTSIDE_SUBTREE,
    EXPECTED_REQUIRED,
    KIND_BOOLEAN,
    KIND_INTEGER,
    KIND_INTEGER_ARRAY,
    KIND_OBJECT,
    KIND_STRING,
    KIND_STRING_ARRAY,
    DRAFT_STATE_COMMITTED,
    DRAFT_STATE_DISCARDED,
    DRAFT_STATE_OPEN,
    REASON_EMBEDDER_UNAVAILABLE,
    REASON_STORE_NOT_WRITABLE,
    REASON_SUBTREE_HAS_VERDICT,
    REFUSAL_COMMIT_FIRST,
    REFUSAL_FIX_ARGUMENT,
    REFUSAL_HANDLE_NODES_FIRST,
    REFUSAL_NOT_RECOVERABLE,
    REFUSAL_RETRY_SAME,
    REFUSAL_START_OVER,
    REFUSAL_USE_OTHER_TOOL,
    ROOT_NODE_NO,
)

Payload = Dict[str, Any]
Answer = Dict[str, Any]

# 코드 → 그 코드인 경우들의 대처법 문단 — fault가 싣는 manual_text 가 제 경우의 문단인지 본다.
_CASE_PARAGRAPHS_BY_CODE: Dict[str, Set[str]] = {}
for _case, _code in REFUSAL_CASE_CODES.items():
    _CASE_PARAGRAPHS_BY_CODE.setdefault(_code, set()).add(text(refusal_case_key(_case)))

# 컨셉 아래 매듭까지의 사다리 — 근거 매듭을 세우는 자리가 여럿이라 한 벌로 둔다.
_FULL_LADDER: Tuple[str, ...] = (
    STRUCTURE,
    BEHAVIOUR,
    IMPLEMENTATION,
    INTEGRATION,
)


# ------------------------------------------------------------------ 잔손


def _door(stage: SurfaceStage, tool: str) -> Callable[[Payload], Answer]:
    """이름 하나 → 그 문 — 부르는 쪽이 이름으로만 고른다(응답의 ``tool`` 그대로)."""
    surface = stage.write if hasattr(stage.write, tool) else stage.read
    door = getattr(surface, tool)
    assert callable(door), tool
    return door  # type: ignore[no-any-return]


def _refused(stage: SurfaceStage, tool: str, payload: Payload) -> Payload:
    """거절 하나를 받아 첫 결함을 돌려준다 — 성공하면 그 자리에서 실패한다."""
    answer = _door(stage, tool)(payload)
    assert answer["ok"] is False, answer
    faults = answer["rejection"]["faults"]
    assert faults, answer
    assert answer["rejection"]["tool"] == tool
    first = faults[0]
    assert isinstance(first, dict)
    for fault in faults:
        # 모든 fault는 제 경우의 대처법 문단을 싣는다 — 그 코드의 경우 문단 가운데 하나다.
        assert fault.get("manual_text") in _CASE_PARAGRAPHS_BY_CODE[fault["code"]], fault
        # 이 무대가 만난 코드는 도구 설명이 문서화한 표 안이다 — 표를 넘어서면 설명이 말하지 않는 답이 나가고 있다는
        # 뜻이다. 설명이 그 표와 같은지는 test_tool_catalog 가 본다.
        assert fault["code"] in TOOL_REFUSAL_CODES[tool], (tool, fault["code"])
    return first


def _ok(stage: SurfaceStage, tool: str, payload: Payload) -> Answer:
    answer = _door(stage, tool)(payload)
    assert answer["ok"] is True, answer
    return answer


# ------------------------------------------------------- 코드 → 고침 함수


# ``expected`` 가 **값**이 아니라 조건의 이름·꼴의 이름으로 서는 자리들 — 그때는
# 고칠 값을 거절에서 못 읽으므로 부르는 쪽이 제 내용을 넣는다.
_CONDITION_NAMES = frozenset(
    {
        EXPECTED_REQUIRED,
        EXPECTED_NON_BLANK,
        EXPECTED_NON_ROOT,
        EXPECTED_OUTSIDE_SUBTREE,
        EXPECTED_ISO8601,
        KIND_STRING,
        KIND_INTEGER,
        KIND_BOOLEAN,
        KIND_OBJECT,
        KIND_INTEGER_ARRAY,
        KIND_STRING_ARRAY,
    }
)


def _derived(payload: Payload, fault: Payload) -> Payload:
    """거절이 실은 값에서 **직접 읽히는** 고침 — 없으면 빈 묶음.

    허용 목록이면 그 첫 원소(인자가 목록·객체면 그 꼴로) · 범위면 그 하한 ·
    상한이 든 묶음이면 그만큼만 · 자리를 말하는 묶음이면 그 자리 · 번호나 본문이
    통째로 실렸으면 그것 그대로.
    """
    name = fault["argument_name"]
    expected = fault.get("expected")
    current = payload.get(name)
    if isinstance(expected, list) and expected:
        if isinstance(current, list):
            return {name: [expected[0]]}
        if isinstance(current, dict):
            return {name: {key: expected[0] for key in current}}
        return {name: expected[0]}
    if isinstance(expected, dict):
        if "min" in expected:
            return {name: expected["min"]}
        if "max_items" in expected:
            return {name: list(current or ())[: expected["max_items"]]}
        if "stage_tag" in expected and "parent_no" in expected:
            # 병립은 «같은 층·같은 부모»가 조건이라 대상의 자리가 곧 고칠 자리다.
            return {
                "stage_name": expected["stage_tag"],
                "parent_no": expected["parent_no"],
            }
    if isinstance(expected, bool):
        return {}
    if isinstance(expected, int):
        # 지금 그 자리에 선 번호가 통째로 실린 자리(물러난 끝점).
        return {name: expected}
    if isinstance(expected, str) and expected not in _CONDITION_NAMES:
        # CAS — 현행 본문이 통째로 실려 온다(그대로 다시 보내면 지난다).
        return {name: expected}
    return {}


def _fix_argument(
    stage: SurfaceStage, payload: Payload, fault: Payload, supply: Payload
) -> Payload:
    """``argument_name`` 이 가리키는 인자를 고친다 — **값이 먼저, 내용이 나중**.

    고칠 값은 거절이 실은 것에서 나오고(:func:`_derived`), 값으로는 지을 수 없는
    것(빈 자리에 넣을 내용·실재하는 다른 번호)만 *supply* 가 준다.
    """
    del stage
    fixed = dict(payload)
    if "drop" in supply:
        for key in fault.get("actual", ()):
            fixed.pop(key, None)
        return fixed
    fixed.update(_derived(payload, fault))
    fixed.update(supply)
    return fixed


def _commit_first(
    stage: SurfaceStage, payload: Payload, fault: Payload, supply: Payload
) -> Payload:
    """``requirements`` 가 말하는 항목을 먼저 눕히고 그 번호를 인자에 넣는다."""
    requirements = fault["requirements"]
    stage_tag = requirements["stage_name"]
    if "parent_no" not in requirements:
        # 자리 없이 층만 요구하면(작업 축의 근거 reflection) 그 층이
        # 설 사다리를 새로 놓고 끝에 세운다 — verdict는 근거의 조건이 아니다.
        parent = stage.number_of("먼저 눕힐 컨셉", CONCEPT)
        rungs = stage.ladder(parent, _FULL_LADDER, prefix="선행")
        planted = stage.number_of("먼저 눕힐 근거", stage_tag, rungs[-1])
    else:
        planted = stage.number_of(
            "먼저 눕힐 잎",
            stage_tag,
            requirements["parent_no"],
            body=supply["body_text"],
        )
        stage.number_of  # 무대가 본문을 들고 있어 CAS를 다시 읽을 수 있다.
    fixed = dict(payload)
    fixed[fault["argument_name"]] = planted
    for name, value in supply.items():
        if name != "body_text":
            fixed[name] = value
    if fault["argument_name"] == "leaf_no":
        fixed["successor_expected_body_text"] = stage.body_of(planted)
    return fixed


def _handle_nodes_first(
    stage: SurfaceStage, payload: Payload, fault: Payload, supply: Payload
) -> Payload:
    """``node_nos`` 를 ``action_tag`` 대로 먼저 처리한 뒤 같은 호출로."""
    assert fault["action_tag"] == ACTION_MOVE
    for node_no in fault["node_nos"]:
        moved = _ok(
            stage,
            "move_subtree_if_none_resolved",
            {
                "node_no": node_no,
                "new_parent_no": supply["new_parent_no"],
                "expected_body_text": stage.body_of(node_no),
                "reason_text": "재분류에 앞서 자식을 먼저 옮긴다",
            },
        )
        assert moved["result"]["moved_flag"] is True
    return dict(payload)


def _use_other_tool(
    stage: SurfaceStage, payload: Payload, fault: Payload, supply: Payload
) -> Payload:
    """가리킨 문을 그 ``arguments`` 로 부른다 — **그 문이 답이다**."""
    del payload
    fixed = dict(fault["arguments"])
    fixed.update(supply)
    _ok(stage, fault["tool"], fixed)
    return {}


def _retry_same(
    stage: SurfaceStage, payload: Payload, fault: Payload, supply: Payload
) -> Payload:
    """같은 호출을 그대로 — 값은 왜 그래도 되는지를 말할 뿐이다."""
    del stage, fault, supply
    return dict(payload)


def _start_over(
    stage: SurfaceStage, payload: Payload, fault: Payload, supply: Payload
) -> Payload:
    """새 초안을 열고 그 번호로 — 그 번호로는 아무것도 못 한다."""
    assert fault["draft_no"] == payload["draft_no"]
    opened = _ok(stage, "create_draft", supply)
    fixed = dict(payload)
    fixed["draft_no"] = opened["result"]["draft_no"]
    return fixed


_REPAIRS: Mapping[str, Callable[..., Payload]] = {
    REFUSAL_FIX_ARGUMENT: _fix_argument,
    REFUSAL_COMMIT_FIRST: _commit_first,
    REFUSAL_HANDLE_NODES_FIRST: _handle_nodes_first,
    REFUSAL_USE_OTHER_TOOL: _use_other_tool,
    REFUSAL_RETRY_SAME: _retry_same,
    REFUSAL_START_OVER: _start_over,
}


@dataclass(frozen=True)
class Remedy:
    """(도구, 코드, 조건) 하나 — 거절을 일으키는 호출과 그 뒤의 고침."""

    name: str
    code: str
    setup: Callable[[SurfaceStage], Tuple[str, Payload, Payload]]

    def run(self, stage: SurfaceStage) -> None:
        tool, payload, supply = self.setup(stage)
        fault = _refused(stage, tool, payload)
        assert fault["code"] == self.code, fault
        fixed = _REPAIRS[self.code](stage, payload, fault, supply)
        if not fixed:  # USE_OTHER_TOOL — 가리킨 문이 이미 성립했다.
            return
        _ok(stage, tool, fixed)


# --------------------------------------------------------------- 무대 잔손


# 문의 계약만 재는 초안은 뿌리 아래 idea 다 — concept 의 초안은 그 전용 문으로만 열린다.
_PLAIN = "idea"


def _draft_payload(
    stage: SurfaceStage, stage_tag: str = _PLAIN, **extra: Any
) -> Payload:
    payload: Payload = {
        "summary_text": "무엇이든",
        "body_text": "무엇이든의 본문",
        "stage_name": stage_tag,
        "parent_no": ROOT_NODE_NO if stage_tag == _PLAIN else stage.generation(),
        "author_text": "시험",
    }
    payload.update(extra)
    return payload


def _open_draft(stage: SurfaceStage, parent: int, tag: str) -> int:
    opened = _ok(
        stage,
        "create_draft",
        _draft_payload(stage, tag, parent_no=parent),
    )
    number = opened["result"]["draft_no"]
    assert isinstance(number, int)
    return number


def _commit_payload(draft_no: int, parent: int, tag: str) -> Payload:
    return {
        "draft_no": draft_no,
        "summary_text": "무엇이든",
        "body_text": "무엇이든의 본문",
        "stage_name": tag,
        "parent_no": parent,
    }


# ------------------------------------------------------------ FIX_ARGUMENT


def _undeclared_argument(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    return (
        "create_draft",
        _draft_payload(stage, parnet_no=3),
        {"drop": True},
    )


def _missing_required_argument(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    payload = _draft_payload(stage)
    del payload["body_text"]
    return "create_draft", payload, {"body_text": "채워 넣은 본문"}


def _summary_over_cap(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    return (
        "create_draft",
        _draft_payload(stage, summary_text="가" * 121),
        {"summary_text": "줄인 요지"},
    )


def _blank_summary(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    return (
        "create_draft",
        _draft_payload(stage, summary_text="   "),
        {"summary_text": "채워 넣은 요지"},
    )


def _wrong_kind(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    return (
        "create_draft",
        _draft_payload(stage, parent_no="3"),
        {"parent_no": ROOT_NODE_NO},
    )


def _stage_tag_outside_vocabulary(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    return (
        "create_draft",
        _draft_payload(stage, stage_tag="없는층", parent_no=ROOT_NODE_NO),
        {"stage_name": _PLAIN},
    )


def _transition_not_allowed(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    concept = stage.number_of("전이 컨셉", CONCEPT)
    # 컨셉 아래 매듭 직행 — 허용 전이 전량이 값으로 실리고, 그 첫 칸이 답이다.
    return (
        "create_draft",
        _draft_payload(stage, REFLECTION, parent_no=concept),
        {},
    )


def _absent_parent(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    return (
        "create_draft",
        _draft_payload(stage, parent_no=9_999),
        {"parent_no": ROOT_NODE_NO},
    )


def _blank_discard_reason(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    draft_no = _open_draft(stage, ROOT_NODE_NO, _PLAIN)
    return (
        "discard_draft",
        {"draft_no": draft_no, "reason_text": "   "},
        {"reason_text": "생각이 바뀌었다"},
    )


def _duplicate_without_target(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    covering = stage.number_of("이미 덮는 것", CONCEPT)
    draft_no = _open_draft(stage, ROOT_NODE_NO, _PLAIN)
    return (
        "discard_draft",
        {"draft_no": draft_no, "reason_text": "already_covered"},
        {"duplicate_of_no": covering},
    )


def _absent_duplicate_target(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    covering = stage.number_of("이미 덮는 것", CONCEPT)
    draft_no = _open_draft(stage, ROOT_NODE_NO, _PLAIN)
    return (
        "discard_draft",
        {
            "draft_no": draft_no,
            "reason_text": "already_covered",
            "duplicate_of_no": 9_999,
        },
        {"duplicate_of_no": covering},
    )


def _blank_move_reason(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    here = stage.number_of("컨셉 하나", CONCEPT)
    there = stage.number_of("컨셉 둘", CONCEPT)
    design = stage.number_of("설계", STRUCTURE, here, body="설계의 본문")
    return (
        "move_subtree_if_none_resolved",
        {
            "node_no": design,
            "new_parent_no": there,
            "expected_body_text": "설계의 본문",
            "reason_text": " ",
        },
        {"reason_text": "다른 갈래의 논의였다"},
    )


def _body_not_current(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    here = stage.number_of("컨셉 하나", CONCEPT)
    there = stage.number_of("컨셉 둘", CONCEPT)
    design = stage.number_of("설계", STRUCTURE, here, body="설계의 본문")
    return (
        "move_subtree_if_none_resolved",
        {
            "node_no": design,
            "new_parent_no": there,
            "expected_body_text": "읽지 않고 지어낸 본문",
            "reason_text": "다른 갈래의 논의였다",
        },
        {},
    )


def _absent_relocation_target(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    here = stage.number_of("컨셉 하나", CONCEPT)
    there = stage.number_of("컨셉 둘", CONCEPT)
    design = stage.number_of("설계", STRUCTURE, here, body="설계의 본문")
    return (
        "move_subtree_if_none_resolved",
        {
            "node_no": 9_999,
            "new_parent_no": there,
            "expected_body_text": "설계의 본문",
            "reason_text": "없는 번호를 옮기려 한다",
        },
        {"node_no": design},
    )


def _parent_in_own_subtree(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    here = stage.number_of("컨셉 하나", CONCEPT)
    there = stage.number_of("컨셉 둘", CONCEPT)
    design = stage.number_of("설계", STRUCTURE, here, body="설계의 본문")
    child = stage.number_of("동작", BEHAVIOUR, design)
    del child
    return (
        "move_subtree_if_none_resolved",
        {
            "node_no": design,
            "new_parent_no": design,
            "expected_body_text": "설계의 본문",
            "reason_text": "자기 아래로 옮기려 한다",
        },
        {"new_parent_no": there},
    )


def _new_stage_tag_outside_vocabulary(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    about = stage.number_of("항목 N", CONCEPT)
    stray = stage.number_of("자리 모름", CONCEPT, body="자리 모를 때의 본문")
    return (
        "move_leaf_to_other_stage",
        {
            "node_no": stray,
            "new_parent_no": about,
            "expected_body_text": "자리 모를 때의 본문",
            "new_stage_name": "구조 설계",
            "reason_text": "오타로 보냈다",
        },
        {"new_stage_name": STRUCTURE},
    )


def _absent_citation(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    concept = stage.number_of("인용 컨셉", CONCEPT)
    cited = stage.number_of("인용될 설계", STRUCTURE, concept)
    draft_no = _open_draft(stage, concept, STRUCTURE)
    payload = _commit_payload(draft_no, concept, STRUCTURE)
    payload["cited_nos"] = [9_999]
    return "modify_and_commit_draft", payload, {"cited_nos": [cited]}


def _absent_complement(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    concept = stage.number_of("병립 컨셉", CONCEPT)
    sibling = stage.number_of("형제 설계", STRUCTURE, concept)
    draft_no = _open_draft(stage, concept, STRUCTURE)
    payload = _commit_payload(draft_no, concept, STRUCTURE)
    payload["sibling_complement_nos"] = [9_999]
    return (
        "modify_and_commit_draft",
        payload,
        {"sibling_complement_nos": [sibling]},
    )


def _complement_elsewhere(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    """대상의 자리가 값으로 실린다 — 이 요청을 그 자리로 옮기면 성립한다."""
    here = stage.number_of("컨셉 하나", CONCEPT)
    there = stage.number_of("컨셉 둘", CONCEPT)
    elsewhere = stage.number_of("남의 설계", STRUCTURE, there)
    draft_no = _open_draft(stage, here, STRUCTURE)
    payload = _commit_payload(draft_no, here, STRUCTURE)
    payload["sibling_complement_nos"] = [elsewhere]
    return "modify_and_commit_draft", payload, {}


def _relation_argument_retired(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    """확정은 관계 답을 받지 않는다 — 보낸 관계 답 키를 빼면 선다."""
    concept = stage.number_of("응답 컨셉", CONCEPT)
    sibling = stage.number_of("형제 설계", STRUCTURE, concept)
    draft_no = _open_draft(stage, concept, STRUCTURE)
    payload = _commit_payload(draft_no, concept, STRUCTURE)
    payload["relation_tag_by_no"] = {str(sibling): "related"}
    return "modify_and_commit_draft", payload, {"drop": True}


def _verdict_argument_undeclared(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    """판정 문에 값 칸이 없다 — 보낸 키를 빼면 done 으로 닫힌다."""
    concept = stage.number_of("판정 컨셉", CONCEPT)
    rungs = stage.ladder(concept, _FULL_LADDER)
    draft_no = _open_draft(stage, rungs[-1], REFLECTION)
    payload = _commit_payload(draft_no, rungs[-1], REFLECTION)
    payload["verdict_tag"] = "changed"
    return "modify_and_commit_draft_as_verdict", payload, {"drop": True}


def _absent_supersession_target(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    verdict = _reason_reflection(stage)  # 후계보다 먼저 선다.
    concept = stage.number_of("대체 컨셉", CONCEPT)
    design = stage.number_of("설계 A", STRUCTURE, concept, body="A의 본문")
    heir = stage.number_of("설계 A′", STRUCTURE, concept, body="A′의 본문")
    return (
        "supersede_node_by_newer_leaf",
        {
            "node_no": 9_999,
            "leaf_no": heir,
            "target_expected_body_text": "A의 본문",
            "successor_expected_body_text": "A′의 본문",
            "reason_no": verdict,
        },
        {"node_no": design},
    )


def _absent_successor(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    verdict = _reason_reflection(stage)  # 후계보다 먼저 선다.
    concept = stage.number_of("대체 컨셉", CONCEPT)
    design = stage.number_of("설계 A", STRUCTURE, concept, body="A의 본문")
    heir = stage.number_of("설계 A′", STRUCTURE, concept, body="A′의 본문")
    return (
        "supersede_node_by_newer_leaf",
        {
            "node_no": design,
            "leaf_no": 9_999,
            "target_expected_body_text": "A의 본문",
            "successor_expected_body_text": "A′의 본문",
            "reason_no": verdict,
        },
        {"leaf_no": heir},
    )


def _absent_reason(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    verdict = _reason_reflection(stage)  # 후계보다 먼저 선다.
    concept = stage.number_of("대체 컨셉", CONCEPT)
    design = stage.number_of("설계 A", STRUCTURE, concept, body="A의 본문")
    heir = stage.number_of("설계 A′", STRUCTURE, concept, body="A′의 본문")
    return (
        "supersede_node_by_newer_leaf",
        {
            "node_no": design,
            "leaf_no": heir,
            "target_expected_body_text": "A의 본문",
            "successor_expected_body_text": "A′의 본문",
            "reason_no": 9_999,
        },
        {"reason_no": verdict},
    )


def _successor_not_newer(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    verdict = _reason_reflection(stage)  # 후계보다 먼저 선다.
    concept = stage.number_of("차례 컨셉", CONCEPT)
    older = stage.number_of("설계 A", STRUCTURE, concept, body="A의 본문")
    newer = stage.number_of("설계 A′", STRUCTURE, concept, body="A′의 본문")
    return (
        "supersede_node_by_newer_leaf",
        {
            # 거꾸로 부른 자리 — 뒤에 온 것을 앞선 것으로 물리려 한다.
            "node_no": newer,
            "leaf_no": older,
            "target_expected_body_text": "A′의 본문",
            "successor_expected_body_text": "A의 본문",
            "reason_no": verdict,
        },
        {
            "node_no": older,
            "leaf_no": newer,
            "target_expected_body_text": "A의 본문",
            "successor_expected_body_text": "A′의 본문",
        },
    )


def _already_superseded(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    """지금 그 자리에 선 번호가 값으로 실린다 — 사슬을 따라가면 성립한다."""
    verdict = _reason_reflection(stage)  # 후계보다 먼저 선다.
    concept = stage.number_of("사슬 컨셉", CONCEPT)
    target = stage.number_of("설계 A", STRUCTURE, concept, body="A의 본문")
    first = stage.number_of("설계 A′", STRUCTURE, concept, body="A′의 본문")
    second = stage.number_of("설계 A″", STRUCTURE, concept, body="A″의 본문")
    done = stage.supersede(target, first, verdict)
    assert done["ok"], done
    return (
        "supersede_node_by_newer_leaf",
        {
            "node_no": target,
            "leaf_no": second,
            "target_expected_body_text": "A의 본문",
            "successor_expected_body_text": "A″의 본문",
            "reason_no": verdict,
        },
        {
            # ``expected`` 가 그 자리의 번호를 주므로 대상만 갈아 끼우면 된다.
            "target_expected_body_text": "A′의 본문",
        },
    )


def _reason_reflection(stage: SurfaceStage) -> int:
    """대체의 근거 — 대상과 다른 가지의 reflection 하나(verdict는 묻지 않는다)."""
    concept = stage.number_of("근거 컨셉", CONCEPT, body="근거 컨셉의 본문")
    return stage.verdict_under(concept, _FULL_LADDER, prefix="근거길")


def _scope_outside_vocabulary(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    stage.number_of("검색 컨셉", CONCEPT)
    return (
        "retrieve_nodes",
        {"query_text": "무엇", "stage_names": ["컨샙"]},
        {},
    )


def _empty_stage_scope(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    stage.number_of("검색 컨셉", CONCEPT)
    return (
        "retrieve_nodes",
        {"query_text": "무엇", "stage_names": []},
        {"stage_names": [CONCEPT]},
    )


def _unreadable_time(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    stage.number_of("검색 컨셉", CONCEPT)
    return (
        "retrieve_nodes",
        {"query_text": "무엇", "after_time": "어제쯤"},
        {"after_time": "2000-01-01T00:00:00"},
    )


def _state_outside_vocabulary(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    stage.number_of("트리 컨셉", CONCEPT)
    return "get_subtree", {"state_tags": ["열림이겠지"]}, {}


def _empty_state_filter(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    stage.number_of("트리 컨셉", CONCEPT)
    return "get_subtree", {"state_tags": []}, {"state_tags": ["open"]}


def _absent_subtree_origin(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    concept = stage.number_of("트리 컨셉", CONCEPT)
    return "get_subtree", {"subtree_root_no": 9_999}, {
        "subtree_root_no": concept
    }


def _absent_todo_origin(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    concept = stage.number_of("열린잎 컨셉", CONCEPT)
    return "get_unresolved_leaves", {"subtree_root_no": 9_999}, {
        "subtree_root_no": concept
    }


def _depth_max_below_zero(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    """한쪽만 선언된 범위(하한 0)도 선언이 거절한다 — 본체의 ValueError가
    사고로 새던 자리."""
    concept = stage.number_of("깊이 컨셉", CONCEPT)
    return "get_subtree", {"subtree_root_no": concept, "depth_max": -1}, {}


def _radius_max_below_zero(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    concept = stage.number_of("반경 컨셉", CONCEPT)
    return (
        "get_links_around_nodes",
        {"seed_nos": [concept], "radius_max": -1},
        {},
    )


def _node_max_over_ceiling(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    concept = stage.number_of("예산 컨셉", CONCEPT)
    return (
        "get_subtree",
        {"subtree_root_no": concept, "node_max": 10_000},
        {},
    )


def _absent_changelog_node(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    concept = stage.number_of("이력 컨셉", CONCEPT)
    return "get_changelog_of_node", {"node_no": 9_999}, {"node_no": concept}


def _absent_revision_node(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    concept = stage.number_of("이력 컨셉", CONCEPT)
    return (
        "get_node_revision",
        {"node_no": 9_999, "revision_ordinal": 1},
        {"node_no": concept},
    )


def _revision_ordinal_out_of_range(
    stage: SurfaceStage,
) -> Tuple[str, Payload, Payload]:
    concept = stage.number_of("이력 컨셉", CONCEPT)
    return (
        "get_node_revision",
        {"node_no": concept, "revision_ordinal": 9},
        {},
    )


def _bundle_over_the_cap(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    concept = stage.number_of("묶음 컨셉", CONCEPT)
    del concept
    return "get_nodes", {"node_nos": list(range(1, 40))}, {}


def _empty_seeds(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    concept = stage.number_of("seed 컨셉", CONCEPT)
    return (
        "get_links_around_nodes",
        {"seed_nos": [], "radius_max": 1},
        {"seed_nos": [concept]},
    )


def _absent_seed(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    concept = stage.number_of("seed 컨셉", CONCEPT)
    return (
        "get_links_around_nodes",
        {"seed_nos": [9_999], "radius_max": 1},
        {"seed_nos": [concept]},
    )


def _row_max_out_of_range(stage: SurfaceStage) -> Tuple[str, Payload, Payload]:
    stage.number_of("최근 컨셉", CONCEPT)
    return "get_changelog_during_period", {"row_max": 500}, {}


_FIX_ARGUMENT_CASES: Tuple[Remedy, ...] = tuple(
    Remedy(name, REFUSAL_FIX_ARGUMENT, setup)
    for name, setup in (
        ("undeclared_argument", _undeclared_argument),
        ("missing_required_argument", _missing_required_argument),
        ("summary_over_cap", _summary_over_cap),
        ("blank_summary", _blank_summary),
        ("wrong_kind", _wrong_kind),
        ("stage_tag_outside_vocabulary", _stage_tag_outside_vocabulary),
        ("transition_not_allowed", _transition_not_allowed),
        ("absent_parent", _absent_parent),
        ("blank_discard_reason", _blank_discard_reason),
        ("duplicate_without_target", _duplicate_without_target),
        ("absent_duplicate_target", _absent_duplicate_target),
        ("blank_move_reason", _blank_move_reason),
        ("body_not_current", _body_not_current),
        ("absent_relocation_target", _absent_relocation_target),
        ("parent_in_own_subtree", _parent_in_own_subtree),
        (
            "new_stage_tag_outside_vocabulary",
            _new_stage_tag_outside_vocabulary,
        ),
        ("absent_citation", _absent_citation),
        ("absent_complement", _absent_complement),
        ("complement_elsewhere", _complement_elsewhere),
        ("relation_argument_retired", _relation_argument_retired),
        ("verdict_argument_undeclared", _verdict_argument_undeclared),
        ("absent_supersession_target", _absent_supersession_target),
        ("absent_successor", _absent_successor),
        ("absent_reason", _absent_reason),
        ("successor_not_newer", _successor_not_newer),
        ("already_superseded", _already_superseded),
        ("scope_outside_vocabulary", _scope_outside_vocabulary),
        ("empty_stage_scope", _empty_stage_scope),
        ("unreadable_time", _unreadable_time),
        ("state_outside_vocabulary", _state_outside_vocabulary),
        ("empty_state_filter", _empty_state_filter),
        ("absent_subtree_origin", _absent_subtree_origin),
        ("absent_todo_origin", _absent_todo_origin),
        ("node_max_over_ceiling", _node_max_over_ceiling),
        ("depth_max_below_zero", _depth_max_below_zero),
        ("radius_max_below_zero", _radius_max_below_zero),
        ("absent_changelog_node", _absent_changelog_node),
        ("absent_revision_node", _absent_revision_node),
        (
            "revision_ordinal_out_of_range",
            _revision_ordinal_out_of_range,
        ),
        ("bundle_over_the_cap", _bundle_over_the_cap),
        ("empty_seeds", _empty_seeds),
        ("absent_seed", _absent_seed),
        ("row_max_out_of_range", _row_max_out_of_range),
    )
)


@pytest.mark.parametrize(
    "remedy", _FIX_ARGUMENT_CASES, ids=lambda one: one.name
)
def test_fix_argument_is_repaired_from_its_values(
    stage: SurfaceStage, remedy: Remedy
) -> None:
    """★거절 → **값만으로 인자를 고침** → 같은 문으로 성공."""
    remedy.run(stage)


# ------------------------------------------------------------ COMMIT_FIRST


def test_a_reason_that_is_not_a_reflection_asks_for_one_first(
    stage: SurfaceStage,
) -> None:
    """근거의 자격은 «먼저 눕히고 오라»다 — 요구는 어디에나 설 층과 그 alternative이고 verdict는 묻지 않는다.

    새로 눕힌 근거는 넣었던 후계보다 나중이라 다음 거절이 «근거 뒤에 새 잎을»로
    이어진다 — 값과 설명만 읽고 두 번 고치면 성립한다.
    """
    concept = stage.number_of("근거 컨셉", CONCEPT)
    target = stage.number_of("설계 A", STRUCTURE, concept, body="A의 본문")
    heir = stage.number_of("설계 A′", STRUCTURE, concept, body="A′의 본문")

    payload = {
        "node_no": target,
        "leaf_no": heir,
        "target_expected_body_text": "A의 본문",
        "successor_expected_body_text": "A′의 본문",
        "reason_no": concept,
    }
    fault = _refused(stage, "supersede_node_by_newer_leaf", payload)

    assert fault["code"] == REFUSAL_COMMIT_FIRST
    assert fault["argument_name"] == "reason_no"
    # 두 길: 어디에나 설 reflection, 또는 대상의 자손으로 설 integration.
    assert fault["requirements"] == {
        "stage_name": REFLECTION,
        "alternative": {"stage_name": INTEGRATION, "descendant_of_no": target},
    }
    assert "actual_verdict_tag" not in fault
    assert f"reason_no {concept}" in fault["explanation_text"]

    fixed = _commit_first(stage, payload, fault, {})
    order = _refused(stage, "supersede_node_by_newer_leaf", fixed)
    assert order["code"] == REFUSAL_COMMIT_FIRST
    assert order["argument_name"] == "leaf_no"
    assert f"reflection {fixed['reason_no']}" in order["explanation_text"]

    refixed = _commit_first(
        stage, fixed, order, {"body_text": "근거 뒤의 새 잎 본문"}
    )
    _ok(stage, "supersede_node_by_newer_leaf", refixed)


def test_a_successor_older_than_its_reason_asks_for_a_new_leaf_first(
    stage: SurfaceStage,
) -> None:
    """왕복 — 거절 값과 explanation_text만 읽고 새 잎을 눕혀 다시 부르면 성립한다."""
    concept = stage.number_of("차례 컨셉", CONCEPT)
    target = stage.number_of("설계 A", STRUCTURE, concept, body="A의 본문")
    heir = stage.number_of("설계 A′", STRUCTURE, concept, body="A′의 본문")
    reason = _reason_reflection(stage)

    payload = {
        "node_no": target,
        "leaf_no": heir,
        "target_expected_body_text": "A의 본문",
        "successor_expected_body_text": "A′의 본문",
        "reason_no": reason,
    }
    fault = _refused(stage, "supersede_node_by_newer_leaf", payload)

    assert fault["code"] == REFUSAL_COMMIT_FIRST
    assert fault["argument_name"] == "leaf_no"
    assert fault["node_no"] == heir
    assert fault["reason_no"] == reason
    assert fault["requirements"] == {
        "stage_name": STRUCTURE,
        "parent_no": concept,
    }
    explanation = fault["explanation_text"]
    assert f"leaf_no {heir}" in explanation
    assert f"reflection {reason}" in explanation
    assert "pass its number as leaf_no" in explanation

    fixed = _commit_first(
        stage, payload, fault, {"body_text": "근거 뒤의 새 잎 본문"}
    )
    answer = _ok(stage, "supersede_node_by_newer_leaf", fixed)
    assert answer["result"]["successor_no"] == fixed["leaf_no"]
    assert answer["result"]["reason_no"] == reason


def test_an_old_changed_reflection_still_grounds_a_supersession(
    stage: SurfaceStage,
) -> None:
    """옛 저장의 changed 판도 근거다 — verdict 값은 읽지 않는다."""
    concept = stage.number_of("옛 근거 컨셉", CONCEPT)
    reason = stage.verdict_under(
        concept, _FULL_LADDER, verdict="changed", prefix="옛근거길"
    )
    target = stage.number_of("설계 A", STRUCTURE, concept, body="A의 본문")
    heir = stage.number_of("설계 A′", STRUCTURE, concept, body="A′의 본문")

    answer = _ok(
        stage,
        "supersede_node_by_newer_leaf",
        {
            "node_no": target,
            "leaf_no": heir,
            "target_expected_body_text": "A의 본문",
            "successor_expected_body_text": "A′의 본문",
            "reason_no": reason,
        },
    )

    assert answer["result"]["reason_no"] == reason


def test_an_idea_s_reason_is_a_node_of_the_stage_that_closes_its_chain(
    stage: SurfaceStage,
) -> None:
    """모든 chain 이 같은 근거 규칙을 쓴다 — 요구가 그 chain 의 닫음 stage 다."""
    target = stage.number_of("구상 A", STOREHOUSE, body="A의 본문")
    stranger = stage.number_of("다른 구상", STOREHOUSE)
    heir = stage.number_of("구상 A′", STOREHOUSE, body="A′의 본문")

    payload = {
        "node_no": target,
        "leaf_no": heir,
        "target_expected_body_text": "A의 본문",
        "successor_expected_body_text": "A′의 본문",
        "reason_no": stranger,
    }
    fault = _refused(stage, "supersede_node_by_newer_leaf", payload)

    assert fault["code"] == REFUSAL_COMMIT_FIRST
    assert fault["argument_name"] == "reason_no"
    # 창고 갈래에는 증명 층이 없어 alternative가 없다.
    assert fault["requirements"] == {"stage_name": "idea_reflection"}

    reason = stage.number_of("정정의 까닭", "idea_reflection", target)
    later = stage.number_of("구상 A″", STOREHOUSE, body="A″의 본문")
    _ok(stage, "supersede_node_by_newer_leaf", {
        **payload, "reason_no": reason, "leaf_no": later, "successor_expected_body_text": "A″의 본문",
    })


def test_a_successor_with_children_asks_for_a_new_leaf_first(
    stage: SurfaceStage,
) -> None:
    """후계에 자식이 있으면 «그 자리에 새 잎을 먼저»가 답이다."""
    verdict = _reason_reflection(stage)  # 후계보다 먼저 선다.
    concept = stage.number_of("후계 컨셉", CONCEPT)
    target = stage.number_of("설계 A", STRUCTURE, concept, body="A의 본문")
    heir = stage.number_of("설계 A′", STRUCTURE, concept, body="A′의 본문")
    child = stage.number_of("후계의 동작", BEHAVIOUR, heir)

    payload = {
        "node_no": target,
        "leaf_no": heir,
        "target_expected_body_text": "A의 본문",
        "successor_expected_body_text": "A′의 본문",
        "reason_no": verdict,
    }
    fault = _refused(stage, "supersede_node_by_newer_leaf", payload)

    assert fault["code"] == REFUSAL_COMMIT_FIRST
    assert fault["child_nos"] == [child]
    assert fault["requirements"] == {
        "stage_name": STRUCTURE,
        "parent_no": concept,
    }

    fixed = _commit_first(
        stage, payload, fault, {"body_text": "새 잎의 본문"}
    )
    _ok(stage, "supersede_node_by_newer_leaf", fixed)


def test_a_successor_inside_the_target_subtree_asks_for_one_outside(
    stage: SurfaceStage,
) -> None:
    """후계가 대상의 자손이면 «대상 subtree 밖에 후계를 먼저»가 답이다."""
    verdict = _reason_reflection(stage)  # 후계보다 먼저 선다.
    concept = stage.number_of("자손 컨셉", CONCEPT)
    target = stage.number_of("설계 A", STRUCTURE, concept, body="A의 본문")
    behaviour = stage.number_of("A의 동작", BEHAVIOUR, target)
    inside = stage.number_of(
        "동작의 구현", IMPLEMENTATION, behaviour, body="구현의 본문"
    )

    payload = {
        "node_no": target,
        "leaf_no": inside,
        "target_expected_body_text": "A의 본문",
        "successor_expected_body_text": "구현의 본문",
        "reason_no": verdict,
    }
    fault = _refused(stage, "supersede_node_by_newer_leaf", payload)

    assert fault["code"] == REFUSAL_COMMIT_FIRST
    assert fault["argument_name"] == "leaf_no"
    assert fault["node_no"] == inside
    assert fault["requirements"] == {
        "stage_name": STRUCTURE,
        "parent_no": concept,
    }

    fixed = _commit_first(
        stage, payload, fault, {"body_text": "바깥 후계의 본문"}
    )
    _ok(stage, "supersede_node_by_newer_leaf", fixed)


# ----------------------------------------------------- 역할 경계


def test_a_name_that_is_no_role_names_the_roles(
    stage: SurfaceStage,
) -> None:
    """모르는 역할 이름 — expected 가 지금 역할의 이름이고, 그 첫 원소로 고치면 선다."""
    payload = {"role_names": ["generation"]}
    fault = _refused(stage, "declare_roles", payload)

    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "role_names"
    assert fault["actual"] == ["generation"]

    _ok(stage, "declare_roles", {"role_names": fault["expected"][:1]})


def test_an_out_of_role_draft_under_refuse_asks_for_the_roles_that_write_it(
    stage: SurfaceStage, tmp_path: Path,
) -> None:
    """강제 수준의 역할 밖 쓰기 — expected 가 그 stage 를 쓰는 역할이다.

    강제 수준에서는 역할을 바꾸려면 /clear 가 필요하므로, 여기서는 쥔 역할이 쓰는 stage 로 고쳐 선다.
    """
    generation = stage.generation()
    _ok(stage, "declare_roles", {"role_names": ["designer"]})
    (tmp_path / "role_policy.json").write_text('{"boundary": "refuse"}', encoding="utf-8")
    concept = stage.number_of("역할 컨셉", CONCEPT, generation)
    payload = _draft_payload(stage, REFLECTION, parent_no=concept)
    fault = _refused(stage, "create_draft", payload)

    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "stage_name"
    assert fault["expected"] == ["reviewer"]

    _ok(stage, "create_draft", {**payload, "stage_name": STRUCTURE})


def test_a_role_change_under_refuse_is_not_recoverable_here(
    stage: SurfaceStage, tmp_path: Path,
) -> None:
    """강제 수준의 역할 변경 — 이 호출로는 못 고친다. 처방은 새 세션(/clear)이다."""
    _ok(stage, "declare_roles", {"role_names": ["designer"]})
    (tmp_path / "role_policy.json").write_text('{"boundary": "refuse"}', encoding="utf-8")
    fault = _refused(stage, "declare_roles", {"role_names": ["reviewer"]})

    assert fault["code"] == REFUSAL_NOT_RECOVERABLE
    assert fault["reason_tag"] == "role_change_needs_clear"
    assert fault["remedy_command"] == "/clear"


# ----------------------------------------------------- HANDLE_NODES_FIRST


def test_a_retag_with_children_asks_for_the_children_to_move_first(
    stage: SurfaceStage,
) -> None:
    """자식이 있으면 «그 번호들을 먼저 옮겨라» — 값이 번호와 동사를 준다."""
    about = stage.number_of("항목 N", CONCEPT)
    other = stage.number_of("항목 M", CONCEPT)
    parented = stage.number_of(
        "자리 모름", CONCEPT, body="자리 모를 때의 본문"
    )
    child = stage.number_of("아래 설계", STRUCTURE, parented)

    payload = {
        "node_no": parented,
        "new_parent_no": about,
        "expected_body_text": "자리 모를 때의 본문",
        "new_stage_name": STRUCTURE,
        "reason_text": "컨셉이 아니라 구조설계였다",
    }
    fault = _refused(stage, "move_leaf_to_other_stage", payload)

    assert fault["code"] == REFUSAL_HANDLE_NODES_FIRST
    assert fault["node_nos"] == [child]
    assert fault["action_tag"] == ACTION_MOVE
    assert fault["node_no"] == parented

    fixed = _handle_nodes_first(
        stage, payload, fault, {"new_parent_no": other}
    )
    _ok(stage, "move_leaf_to_other_stage", fixed)


# ---------------------------------------------------------- USE_OTHER_TOOL


def test_a_committed_draft_points_at_the_supersede_door(
    stage: SurfaceStage,
) -> None:
    """이미 확정된 번호는 초안이 아니라 node다 — 그 자리를 물리는 문으로."""
    verdict = _reason_reflection(stage)  # 후계보다 먼저 선다.
    concept = stage.number_of("확정 컨셉", CONCEPT)
    draft_no = _open_draft(stage, concept, STRUCTURE)
    committed = _ok(
        stage,
        "modify_and_commit_draft",
        _commit_payload(draft_no, concept, STRUCTURE),
    )
    assert committed["result"]["node_no"] == draft_no
    heir = stage.number_of("후계 설계", STRUCTURE, concept, body="후계의 본문")

    fault = _refused(
        stage,
        "modify_and_commit_draft",
        _commit_payload(draft_no, concept, STRUCTURE),
    )

    assert fault["code"] == REFUSAL_USE_OTHER_TOOL
    assert fault["draft_state"] == DRAFT_STATE_COMMITTED
    assert fault["tool"] == "supersede_node_by_newer_leaf"
    assert fault["arguments"] == {"node_no": draft_no}

    _use_other_tool(
        stage,
        {},
        fault,
        {
            "leaf_no": heir,
            "target_expected_body_text": "무엇이든의 본문",
            "successor_expected_body_text": "후계의 본문",
            "reason_no": verdict,
        },
    )


def test_a_draft_body_lost_with_the_process_points_at_the_editing_door(
    tmp_path: Path,
) -> None:
    """확정 재료는 서버 수명의 메모리다 — 내용을 실어 보내는 문이 답이다."""
    database = str(tmp_path / "vault.sqlite3")
    opener = SurfaceStage(database)
    try:
        concept = opener.number_of("재기동 컨셉", CONCEPT)
        draft_no = _open_draft(opener, concept, STRUCTURE)
    finally:
        opener.close()

    reborn = SurfaceStage(database)
    try:
        fault = _refused(
            reborn, "commit_draft", {"draft_no": draft_no, "parent_no": concept}
        )
        assert fault["code"] == REFUSAL_USE_OTHER_TOOL
        assert fault["draft_state"] == DRAFT_STATE_OPEN
        assert fault["tool"] == "modify_and_commit_draft"
        assert fault["arguments"] == {"draft_no": draft_no}

        carried = dict(fault["arguments"])
        carried.update(
            {
                "summary_text": "무엇이든",
                "body_text": "무엇이든의 본문",
                "stage_name": STRUCTURE,
                "parent_no": concept,
            }
        )
        # 기준이 없어 한 바퀴 더 돈다(RETRY_SAME) — 그 재대면이 기준을 세운다.
        first = reborn.write.modify_and_commit_draft(carried)
        assert first["ok"] is False, first
        # 다른 수명이 연 초안이라 보인 번호의 답도 함께 빠졌다고 알린다.
        assert REFUSAL_RETRY_SAME in [
            fault["code"] for fault in first["rejection"]["faults"]
        ]
        _ok(reborn, "modify_and_commit_draft", carried)
    finally:
        reborn.close()


def test_a_draft_body_lost_under_the_verdict_door_points_at_its_verdict_pair(
    tmp_path: Path,
) -> None:
    """verdict 문에서 온 거절은 verdict 짝을 가리킨다 — 따르면 verdict가 달린 node가 선다."""
    database = str(tmp_path / "vault.sqlite3")
    opener = SurfaceStage(database)
    try:
        concept = opener.number_of("재기동 판정 컨셉", CONCEPT)
        rungs = opener.ladder(concept, _FULL_LADDER)
        draft_no = _open_draft(opener, rungs[-1], REFLECTION)
    finally:
        opener.close()

    reborn = SurfaceStage(database)
    try:
        fault = _refused(
            reborn, "commit_draft_as_verdict", {"draft_no": draft_no, "parent_no": rungs[-1]}
        )
        assert fault["code"] == REFUSAL_USE_OTHER_TOOL
        assert fault["draft_state"] == DRAFT_STATE_OPEN
        assert fault["tool"] == "modify_and_commit_draft_as_verdict"
        assert fault["arguments"] == {"draft_no": draft_no}

        carried = dict(fault["arguments"])
        carried.update(
            {
                "summary_text": "무엇이든",
                "body_text": "무엇이든의 본문",
                "stage_name": REFLECTION,
                "parent_no": rungs[-1],
            }
        )
        first = reborn.write.modify_and_commit_draft_as_verdict(carried)
        assert first["ok"] is False, first
        assert REFUSAL_RETRY_SAME in [one["code"] for one in first["rejection"]["faults"]]
        committed = _ok(reborn, "modify_and_commit_draft_as_verdict", carried)
        node_no = committed["result"]["node_no"]
        read = reborn.read.get_nodes({"node_nos": [node_no]})
        assert read["ok"] is True, read
        assert read["result"]["entries"][0]["item"]["node_state"]["verdict_tag"] == "done"
    finally:
        reborn.close()


def test_a_verdict_on_a_stage_that_cannot_close_points_at_the_plain_door(
    stage: SurfaceStage,
) -> None:
    """처분 못 다는 층이면 «판정 없는 짝 문»이 답이고, 닫을 수 있는 층이 실린다."""
    # concept 의 초안은 그 전용 문으로만 고쳐 확정하므로 닫지 못하는 층은 structure 로 잰다.
    generation = stage.number_of("닫지 못하는 층의 컨셉", CONCEPT)
    draft_no = _open_draft(stage, generation, STRUCTURE)
    payload = _commit_payload(draft_no, generation, STRUCTURE)

    fault = _refused(stage, "modify_and_commit_draft_as_verdict", payload)

    assert fault["code"] == REFUSAL_USE_OTHER_TOOL
    assert fault["stage_tag"] == STRUCTURE
    assert fault["expected"] == ["idea_reflection", "probe_reflection", "potential_problem_reflection", REFLECTION,
                                 "noun_reflection"]
    assert fault["tool"] == "modify_and_commit_draft"

    _use_other_tool(
        stage,
        {},
        fault,
        {
            "summary_text": "무엇이든",
            "body_text": "무엇이든의 본문",
            "stage_name": STRUCTURE,
            "parent_no": generation,
        },
    )


# --------------------------------------------------------------- START_OVER


def test_a_discarded_draft_asks_for_a_new_one(stage: SurfaceStage) -> None:
    """취소된 번호로는 아무것도 못 한다 — 처음부터 다시 연다."""
    concept = stage.number_of("취소 컨셉", CONCEPT)
    draft_no = _open_draft(stage, concept, STRUCTURE)
    _ok(
        stage,
        "discard_draft",
        {"draft_no": draft_no, "reason_text": "생각이 바뀌었다"},
    )

    payload = _commit_payload(draft_no, concept, STRUCTURE)
    fault = _refused(stage, "modify_and_commit_draft", payload)

    assert fault["code"] == REFUSAL_START_OVER
    assert fault["draft_state"] == DRAFT_STATE_DISCARDED

    fixed = _start_over(
        stage,
        payload,
        fault,
        _draft_payload(stage, STRUCTURE, parent_no=concept),
    )
    _ok(stage, "modify_and_commit_draft", fixed)


def test_a_stale_subtree_cursor_asks_to_page_from_the_start(
    stage: SurfaceStage,
) -> None:
    """재개 좌표 뒤로 트리가 바뀌었다 — 좌표 없이 첫 페이지부터."""
    concept = stage.number_of("페이지 컨셉", CONCEPT)
    # 같은 stage 자식은 여덟까지라 열을 하위 컨셉 둘로 나눈다.
    halves = [stage.number_of(f"페이지 하위 컨셉 {half}", CONCEPT, concept) for half in range(2)]
    for index in range(10):
        stage.number_of(f"페이지 설계 {index} — 한 행이 제법 크다", STRUCTURE, halves[index // 5])
    first = _ok(
        stage, "get_subtree", {"subtree_root_no": concept, "char_max": 1_000}
    )
    cursor = first["result"]["next_cursor_text"]
    stage.number_of("사이에 선 설계", STRUCTURE, concept)

    fault = _refused(stage, "get_subtree", {"cursor_text": cursor})

    assert fault["code"] == REFUSAL_START_OVER
    assert fault["reason_tag"] == "tree_changed"
    _ok(stage, "get_subtree", {"subtree_root_no": concept, "char_max": 1_000})


def test_a_tampered_subtree_cursor_is_an_argument_to_fix(
    stage: SurfaceStage,
) -> None:
    """손댄 좌표는 FIX_ARGUMENT(cursor_text) — 빼고 다시 부르면 첫 페이지다."""
    concept = stage.number_of("페이지 컨셉", CONCEPT)
    fault = _refused(
        stage,
        "get_subtree",
        {"subtree_root_no": concept, "cursor_text": "손댄.좌표"},
    )
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "cursor_text"
    _ok(stage, "get_subtree", {"subtree_root_no": concept})


# --------------------------------------------------------------- RETRY_SAME


def test_registration_drift_passes_on_the_very_same_call(
    stage: SurfaceStage,
) -> None:
    """★버그 고침의 회귀 — 거절이 가리킨 «그대로 다시»가 성립한다.

    앞 판은 재대면이 baseline을 안 앉혀서, 같은 호출이 같은 표류로 영원히
    거절됐다. 표면의 계량이 앉아 있는 초안 본문과 재기 때문이다.
    """
    concept = stage.number_of("표류 컨셉", CONCEPT)
    opened = _ok(
        stage,
        "create_draft",
        _draft_payload(
            stage,
            STRUCTURE,
            parent_no=concept,
            body_text="가나다 라마바 사아자 차카타",
        ),
    )
    payload = _commit_payload(
        opened["result"]["draft_no"], concept, STRUCTURE
    )
    payload["body_text"] = "전혀 다른 글 완전히 딴판 새로운 내용 갈아엎음"

    fault = _refused(stage, "modify_and_commit_draft", payload)

    assert fault["code"] == REFUSAL_RETRY_SAME
    assert fault["threshold"] == REGISTRATION_DRIFT_THRESHOLD
    assert fault["drift"] > fault["threshold"]
    assert fault["draft_no"] == payload["draft_no"]
    assert "similar_nodes" in fault and "scope" in fault

    _ok(stage, "modify_and_commit_draft", _retry_same(stage, payload, {}, {}))


def test_a_dropped_write_asks_for_the_same_call_again() -> None:
    """큐 드롭은 요청이 옳고 자원이 잠깐 못 받은 것이다 — 같은 호출을 그대로 다시."""
    from lncontext.interface_text import REFUSAL_CASE_CODES

    assert REFUSAL_CASE_CODES["write_dropped"] == REFUSAL_RETRY_SAME
    # 잠금 경합 소진의 거절은 은퇴했다: 단일 소유 아래의 잠금 충돌은 거절이 아니라 사고다.
    assert "write_contention_exhausted" not in REFUSAL_CASE_CODES


def test_a_lock_conflict_is_not_reworded_as_a_refusal() -> None:
    """쓰기 잠금 충돌은 단일 소유가 깨진 사고라 쓰기 문이 거절로 감싸지 않고 그대로 올린다."""
    import sqlite3
    from concurrent.futures import Future

    from lncontextservice.surface.writer_submission import WriterSubmission

    class _LockedWriter:
        def is_out_of_service(self) -> bool:
            return False

        def submit(self, op: object) -> "Future[object]":
            failed: "Future[object]" = Future()
            failed.set_exception(sqlite3.OperationalError("database is locked"))
            return failed

    with pytest.raises(sqlite3.OperationalError, match="database is locked"):
        WriterSubmission(_LockedWriter()).run("commit_draft", object())  # type: ignore[arg-type]


# ---------------------------------------------------------- NOT_RECOVERABLE


def test_a_subtree_with_a_verdict_is_not_recoverable(
    stage: SurfaceStage,
) -> None:
    """닫힌 가지는 그 자리에 둔다 — 이 요청을 고쳐서 될 일이 아니다."""
    here = stage.number_of("컨셉 하나", CONCEPT)
    there = stage.number_of("컨셉 둘", CONCEPT)
    design = stage.number_of("설계 C", STRUCTURE, here, body="C의 본문")
    verdict = stage.verdict_under(design)

    fault = _refused(
        stage,
        "move_subtree_if_none_resolved",
        {
            "node_no": design,
            "new_parent_no": there,
            "expected_body_text": "C의 본문",
            "reason_text": "닫힌 가지를 옮겨 보려 한다",
        },
    )

    assert fault["code"] == REFUSAL_NOT_RECOVERABLE
    assert fault["reason_tag"] == REASON_SUBTREE_HAS_VERDICT
    assert fault["node_no"] == design
    assert verdict in fault["verdict_node_nos"]


def test_a_dead_embedder_is_not_recoverable(stage: SurfaceStage) -> None:
    """임베더는 외부 자원이라 요청으로 못 고친다 — 무엇이 죽었는지가 실린다."""
    concept = stage.number_of("사망 컨셉", CONCEPT)
    draft_no = _open_draft(stage, concept, STRUCTURE)
    stage.embedder.fails = True

    payload = _commit_payload(draft_no, concept, STRUCTURE)
    payload["body_text"] = "아주 다른 본문"
    fault = _refused(stage, "modify_and_commit_draft", payload)

    assert fault["code"] == REFUSAL_NOT_RECOVERABLE
    assert fault["reason_tag"] == REASON_EMBEDDER_UNAVAILABLE
    assert "EmbeddingError" in fault["detail"]


def test_a_writer_out_of_service_is_not_recoverable() -> None:
    """durable 자원이 못 선 자리는 어떤 재시도로도 안 된다 — 사람이 고친다."""
    from lncontextservice.surface.surface_rejection import SurfaceRejection
    from lncontextservice.surface.writer_submission import WriterSubmission

    class _OutOfService:
        @staticmethod
        def is_out_of_service() -> bool:
            return True

    submission = WriterSubmission(_OutOfService())  # type: ignore[arg-type]

    with pytest.raises(SurfaceRejection) as raised:
        submission.require_writable("commit_draft")

    refusal = raised.value.refusal()
    assert refusal.code == REFUSAL_NOT_RECOVERABLE
    assert refusal.values == {"reason_tag": REASON_STORE_NOT_WRITABLE}


def test_a_verdict_under_the_root_asks_for_a_non_root_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """매듭은 제 조상 사슬을 덮으므로 루트 바로 아래에서는 닫을 것이 없다.

    ★기본 사슬에서는 루트 아래에 닫는 층이 서지 않아 이 자리에 못 닿는다 —
    그것을 허용하는 표를 끼워야 조건이 성립한다(그런 도메인에서는 전이 검사가
    이 자리를 못 잡으므로 검사가 따로 선다).
    """
    definition = definition_of(("project", REFLECTION))
    # 이 표의 reflection 은 어느 역할의 stage 도 아니다(작업 축이 없다) — 역할은 이 시험의 과녁이 아니므로
    # 역할 판정을 비운다. 과녁은 그 다음의 «루트 아래 매듭» 검사다.
    from lncontextservice.surface.role_gate import RoleGate

    monkeypatch.setattr(RoleGate, "judge_write", lambda self, *arguments, **keywords: ())
    stage = SurfaceStage(
        str(tmp_path / "vault.sqlite3"), initial_definition=definition
    )
    try:
        opened = _ok(
            stage,
            "create_draft",
            {
                "summary_text": "루트 아래 매듭",
                "body_text": "루트 아래 매듭의 본문",
                "stage_name": REFLECTION,
                "parent_no": ROOT_NODE_NO,
            },
        )
        payload = {
            "draft_no": opened["result"]["draft_no"],
            "summary_text": "루트 아래 매듭",
            "body_text": "루트 아래 매듭의 본문",
            "stage_name": REFLECTION,
            "parent_no": ROOT_NODE_NO,
        }

        fault = _refused(
            stage, "modify_and_commit_draft_as_verdict", payload
        )

        assert fault["code"] == REFUSAL_FIX_ARGUMENT
        assert fault["argument_name"] == "parent_no"
        assert fault["expected"] == EXPECTED_NON_ROOT
        assert fault["actual"] == ROOT_NODE_NO
    finally:
        stage.close()


# ------------------------------------------------------------- 표 자체의 시험


def test_every_response_pattern_has_a_repair_or_is_terminal() -> None:
    """일곱 중 여섯은 고침이 있고, 하나(못 고침)만 그 자리에서 끝난다."""
    assert set(_REPAIRS) == {
        REFUSAL_FIX_ARGUMENT,
        REFUSAL_COMMIT_FIRST,
        REFUSAL_HANDLE_NODES_FIRST,
        REFUSAL_USE_OTHER_TOOL,
        REFUSAL_RETRY_SAME,
        REFUSAL_START_OVER,
    }
    assert REFUSAL_NOT_RECOVERABLE not in _REPAIRS
