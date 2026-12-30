"""초안 본문의 고정 상한과 관계 답의 폐지 — 실 조립의 표면으로 잰다.

관계 답이 없는 확정은 무대가 감싸지 않은 ``assembly.write`` 로 잰다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator

import pytest
from surface_stage import CONCEPT, STRUCTURE, SurfaceStage

from lncontext.body.write_thresholds import BODY_MAX_CHARS_DEFAULT, GIST_MAX_CHARS
from lncontext.interface_text import REFUSAL_FIX_ARGUMENT
from lncontextservice.surface.surface_settings import SurfaceSettings


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "window.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _only_fault(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert answer["ok"] is False, answer
    faults = answer["rejection"]["faults"]
    assert len(faults) == 1, faults
    fault: Dict[str, Any] = faults[0]
    return fault


def _notice_kinds(answer: Dict[str, Any]) -> list[str]:
    return [one["kind_tag"] for one in answer.get("notices", ())]


# ------------------------------------------------------------ 본문 상한


def _design_parent(stage: SurfaceStage) -> int:
    """본문 상한을 재는 초안의 자리 — concept 아래 structure 다(concept 의 초안은 그 전용 문으로만 열린다)."""
    found: int | None = getattr(stage, "design_parent_for_limits", None)
    if found is None:
        found = stage.number_of("상한을 재는 자리", CONCEPT)
        setattr(stage, "design_parent_for_limits", found)
    return found


def test_the_body_cap_is_900_and_the_query_window_is_both_caps_joined() -> None:
    assert BODY_MAX_CHARS_DEFAULT == 900
    assert SurfaceSettings().query_chars_cap() == GIST_MAX_CHARS + 1 + BODY_MAX_CHARS_DEFAULT
    assert SurfaceSettings(body_max_chars=3000).query_chars_cap() == GIST_MAX_CHARS + 1 + 3000


@pytest.mark.parametrize("summary", ["짧은 요지", "가" * GIST_MAX_CHARS])
def test_a_900_character_body_opens_whatever_the_summary_length(
    stage: SurfaceStage, summary: str
) -> None:
    """한도는 요지 길이와 상관없다 — 가장 긴 요지에 900자 본문을 붙인 초안도 열리고 질의가 잘리지 않는다."""
    opened = stage.draft(summary, STRUCTURE, _design_parent(stage), body="나" * BODY_MAX_CHARS_DEFAULT)
    assert opened["ok"], opened
    assert "query_capped" not in _notice_kinds(opened)


def test_a_901_character_body_is_refused_and_issues_no_number(stage: SurfaceStage) -> None:
    refused = stage.draft("넘는 컨셉", STRUCTURE, _design_parent(stage), body="나" * (BODY_MAX_CHARS_DEFAULT + 1))
    fault = _only_fault(refused)
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "body_text"
    assert fault["expected"] == {"max_chars": BODY_MAX_CHARS_DEFAULT}
    assert fault["actual"] == BODY_MAX_CHARS_DEFAULT + 1

    first = stage.draft("뒤 컨셉 하나", STRUCTURE, _design_parent(stage))
    second = stage.draft("뒤 컨셉 둘", STRUCTURE, _design_parent(stage))
    assert first["ok"] and second["ok"]
    # 거절된 초안은 번호를 쓰지 않는다 — 뒤의 두 초안이 이어진 번호다.
    assert second["result"]["draft_no"] == first["result"]["draft_no"] + 1


@pytest.mark.parametrize("door", ["modify_and_commit_draft", "modify_and_commit_draft_as_verdict"])
def test_an_edited_commit_with_a_901_character_body_is_refused(
    stage: SurfaceStage, door: str
) -> None:
    opened = stage.draft("고칠 컨셉", STRUCTURE, _design_parent(stage))
    assert opened["ok"], opened
    refused = getattr(stage.write, door)(
        {
            "draft_no": opened["result"]["draft_no"],
            "parent_no": _design_parent(stage),
            "summary_text": "고칠 컨셉",
            "body_text": "나" * (BODY_MAX_CHARS_DEFAULT + 1),
            "stage_name": STRUCTURE,
        }
    )
    fault = _only_fault(refused)
    assert fault["argument_name"] == "body_text"
    assert fault["expected"] == {"max_chars": BODY_MAX_CHARS_DEFAULT}


def test_the_schema_advertises_the_body_cap() -> None:
    from lncontextservice.surface.write_shapes import draft_text_shapes

    schema = draft_text_shapes(BODY_MAX_CHARS_DEFAULT).create_draft.json_schema()
    assert schema["properties"]["body_text"]["maxLength"] == BODY_MAX_CHARS_DEFAULT


def test_a_commit_of_a_node_past_the_index_window_carries_no_window_notice(
    stage: SurfaceStage,
) -> None:
    """요지 120자 + 본문 900자는 색인 창(900자)을 넘어 두 조각으로 서지만, 정상 node라 고지가 없다."""
    planted = stage.plant("가" * GIST_MAX_CHARS, CONCEPT, body="나" * BODY_MAX_CHARS_DEFAULT)
    assert planted["ok"], planted
    assert "body_over_index_window" not in _notice_kinds(planted)


# ------------------------------------------------------- 관계 답 폐지


def _shown_draft(stage: SurfaceStage) -> Dict[str, Any]:
    stage.number_of("앞 컨셉", CONCEPT)
    opened = stage.draft("뒤 컨셉", CONCEPT)
    assert opened["ok"], opened
    return opened


def test_the_draft_answer_shows_the_nodes_but_asks_no_relation_answer(stage: SurfaceStage) -> None:
    """대면 목록은 남고, 답할 번호 칸과 관계 답 인자는 어느 확정 문에도 없다."""
    opened = _shown_draft(stage)
    result = opened["result"]
    assert "relation_answer_nos" not in result
    report = result["similarity_report"]
    assert report.get("similar_nos") or report.get("sibling_nos"), report
    for door in result["commit_calls"].values():
        names = [*door.get("required_argument_names", ()), *door["optional_argument_names"]]
        assert "relation_tag_by_no" not in names and "replacement_reason_by_no" not in names


def test_a_commit_without_answers_lands_through_the_unwrapped_surface(stage: SurfaceStage) -> None:
    opened = _shown_draft(stage)
    committed = stage.assembly.write().commit_draft(
        {"draft_no": opened["result"]["draft_no"], "parent_no": stage.generation()}
    )
    assert committed["ok"], committed


@pytest.mark.parametrize("name, value", [
    ("relation_tag_by_no", {"1": "unrelated"}),
    ("relation_tag_by_no", {}),
    ("replacement_reason_by_no", {"1": 2}),
])
def test_a_retired_argument_is_an_undeclared_argument_and_the_draft_stays_open(
    stage: SurfaceStage, name: str, value: Dict[str, Any]
) -> None:
    opened = _shown_draft(stage)
    draft_no = opened["result"]["draft_no"]
    raw = stage.assembly.write()
    refused = raw.commit_draft({"draft_no": draft_no, "parent_no": stage.generation(), name: value})
    fault = _only_fault(refused)
    assert (fault["code"], fault["argument_name"]) == (REFUSAL_FIX_ARGUMENT, name)
    # Nothing was written: the same draft still commits without the argument.
    committed = raw.commit_draft({"draft_no": draft_no, "parent_no": stage.generation()})
    assert committed["ok"], committed
