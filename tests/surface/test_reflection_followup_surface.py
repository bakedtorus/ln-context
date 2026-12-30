"""반성 결론 인수의 수용 시험 — 표면.

부르는 쪽이 실제로 만나는 꼴을 잰다: 확정 넷의 ``followed_up_reflection_nos``,
사후 표시 문 ``mark_citation_as_reflection_followup`` 의 성공·재호출·거절 값,
그리고 읽기(``get_subtree`` 의 ``close_basis``·``followup_nos`` ·
``get_unresolved_leaves`` 의 행)가 «반성은 닫혔고 열린 일은 후속에 있다»를 말하는가.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, Optional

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

from lncontext.interface_text import (
    CLOSE_BASIS_FOLLOWUP,
    REASON_CITATION_ABSENT,
    REASON_FOLLOWUP_NOT_NEWER,
    REFUSAL_FIX_ARGUMENT,
    REFUSAL_USE_OTHER_TOOL,
)


@pytest.fixture
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / ".ln_context" / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _reflection(stage: SurfaceStage) -> int:
    concept = stage.number_of("시험 컨셉", CONCEPT)
    *_, integration = stage.ladder(
        concept, (STRUCTURE, BEHAVIOUR, IMPLEMENTATION, INTEGRATION)
    )
    return stage.number_of(
        "시험 기록", REFLECTION, integration, body="무엇을 검증하지 못했는가"
    )


def _commit_followup(
    stage: SurfaceStage,
    reflection: int,
    take_over: bool = True,
    parent: Optional[int] = None,
) -> Dict[str, Any]:
    home = parent if parent is not None else stage.number_of("후속 컨셉", CONCEPT)
    body = "그 결론을 이어받아 시험을 다시 짠다"
    opened = stage.draft("후속 시험 설계", STRUCTURE, home, body=body)
    assert opened["ok"], opened
    draft_no = opened["result"]["draft_no"]
    stage._bodies[draft_no] = body  # noqa: SLF001 — 무대의 CAS 장부에 싣는다.
    payload: Dict[str, Any] = {
        "draft_no": draft_no,
        "parent_no": home,
        "cited_nos": [reflection],
        "author_text": "시험",
    }
    if take_over:
        payload["followed_up_reflection_nos"] = [reflection]
    return stage.write.commit_draft(payload)


def _subtree_row(stage: SurfaceStage, node_no: int) -> Dict[str, Any]:
    answer = stage.read.get_subtree({"subtree_root_no": stage.generation()})
    assert answer["ok"], answer
    rows = {row["node_no"]: row for row in answer["result"]["rows"]}
    return rows[node_no]


def _mark(stage: SurfaceStage, reflection: int, followup: int) -> Dict[str, Any]:
    return stage.write.mark_citation_as_reflection_followup(
        {
            "reflection_no": reflection,
            "followup_no": followup,
            "reflection_expected_body_text": stage.body_of(reflection),
            "followup_expected_body_text": stage.body_of(followup),
            "author_text": "시험",
        }
    )


def test_a_commit_that_takes_over_says_so_and_the_reads_follow(
    stage: SurfaceStage,
) -> None:
    reflection = _reflection(stage)
    before = stage.read.get_unresolved_leaves({})
    assert reflection in [entry["node_no"] for entry in before["result"]["entries"]]

    committed = _commit_followup(stage, reflection)

    assert committed["ok"], committed
    followup = committed["result"]["node_no"]
    assert committed["result"]["followed_up_reflection_nos"] == [reflection]
    assert committed["result"]["cited_nos"] == [reflection]
    row = _subtree_row(stage, reflection)
    assert row["state_tag"] == "resolved"
    assert row["close_basis"] == CLOSE_BASIS_FOLLOWUP
    assert row["followup_nos"] == [followup]
    # 열린 일은 후속에 있다 — 반성은 열린 잎 목록에서 빠지고 후속이 선다.
    after = stage.read.get_unresolved_leaves({})
    entries = [entry["node_no"] for entry in after["result"]["entries"]]
    assert reflection not in entries and followup in entries
    followup_row = _subtree_row(stage, followup)
    assert followup_row["state_tag"] == "open"
    assert "close_basis" not in followup_row


def test_a_plain_commit_carries_no_takeover_field(stage: SurfaceStage) -> None:
    reflection = _reflection(stage)

    committed = _commit_followup(stage, reflection, take_over=False)

    assert committed["ok"], committed
    assert "followed_up_reflection_nos" not in committed["result"]
    assert _subtree_row(stage, reflection)["state_tag"] == "open"


def test_the_mark_door_closes_it_once_and_a_repeat_says_already(
    stage: SurfaceStage,
) -> None:
    reflection = _reflection(stage)
    committed = _commit_followup(stage, reflection, take_over=False)
    followup = committed["result"]["node_no"]

    first = _mark(stage, reflection, followup)

    assert first["ok"], first
    assert first["result"] == {
        "reflection_no": reflection,
        "followup_no": followup,
        "close_basis": CLOSE_BASIS_FOLLOWUP,
        "followup_nos": [followup],
        "already_marked_flag": False,
    }
    again = _mark(stage, reflection, followup)
    assert again["ok"], again
    assert again["result"]["already_marked_flag"] is True
    assert _subtree_row(stage, reflection)["close_basis"] == CLOSE_BASIS_FOLLOWUP


def test_the_mark_door_sends_an_uncited_pair_to_a_new_followup(
    stage: SurfaceStage,
) -> None:
    reflection = _reflection(stage)
    unrelated = stage.number_of("상관없는 구조", STRUCTURE, stage.number_of("다른 컨셉", CONCEPT))

    refused = _mark(stage, reflection, unrelated)

    assert not refused["ok"], refused
    (fault,) = refused["rejection"]["faults"]
    assert fault["code"] == REFUSAL_USE_OTHER_TOOL
    assert fault["reason_tag"] == REASON_CITATION_ABSENT
    assert fault["tool"] == "create_draft"
    assert _subtree_row(stage, reflection)["state_tag"] == "open"


def test_a_commit_refusal_names_the_broken_condition(stage: SurfaceStage) -> None:
    home = stage.number_of("후속 컨셉", CONCEPT)
    opened = stage.draft("먼저 연 후속", STRUCTURE, home)
    assert opened["ok"], opened
    reflection = _reflection(stage)

    refused = stage.write.commit_draft(
        {
            "draft_no": opened["result"]["draft_no"],
            "parent_no": home,
            "followed_up_reflection_nos": [reflection],
        }
    )

    assert not refused["ok"], refused
    reasons = {
        fault.get("reason_tag")
        for fault in refused["rejection"]["faults"]
        if fault["code"] == REFUSAL_FIX_ARGUMENT
    }
    assert reasons == {REASON_CITATION_ABSENT, REASON_FOLLOWUP_NOT_NEWER}
    assert _subtree_row(stage, reflection)["state_tag"] == "open"
