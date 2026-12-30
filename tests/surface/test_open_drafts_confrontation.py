"""대면은 열려 있는 다른 초안을 고지로 보인다.

실 조립(표면·라이터 큐·예약 원장·초안 장부)으로 잰다. 다른 프로세스는 같은
저장소 파일에 둘째 조립을 세워 흉내 낸다 — 그 조립의 초안 장부는 따로다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    IMPLEMENTATION,
    INTEGRATION,
    STRUCTURE,
    SurfaceStage,
    index_nos,
)

from lncontext.interface_text import NOTICE_OPEN_DRAFTS


def _open_drafts(opened: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    assert opened["ok"], opened
    notices: List[Dict[str, Any]] = opened["result"]["similarity_report"].get("notices", [])
    found = [one for one in notices if one["kind_tag"] == NOTICE_OPEN_DRAFTS]
    assert len(found) <= 1
    return found[0] if found else None


def _number(opened: Dict[str, Any]) -> int:
    return int(opened["result"]["draft_no"])


def test_a_draft_sees_the_drafts_opened_before_it(stage: SurfaceStage) -> None:
    concept = stage.number_of("열린 초안 컨셉", CONCEPT)
    first = stage.draft("첫째 설계", STRUCTURE, concept)
    second = stage.draft("둘째 설계", STRUCTURE, concept)

    assert _open_drafts(first) is None
    third = stage.draft("셋째 설계", STRUCTURE, concept)

    notice = _open_drafts(third)
    assert notice is not None
    assert notice["drafts"] == [
        {"draft_no": _number(first), "summary_text": "첫째 설계", "stage_tag": STRUCTURE, "parent_no": concept},
        {"draft_no": _number(second), "summary_text": "둘째 설계", "stage_tag": STRUCTURE, "parent_no": concept},
    ]
    assert notice["elsewhere_draft_nos"] == []
    shown = index_nos(third["result"]["similarity_report"].get("already_shown_nos", []))
    assert _number(first) not in shown


def test_committed_and_discarded_drafts_leave_the_notice(stage: SurfaceStage) -> None:
    concept = stage.number_of("닫힌 초안 컨셉", CONCEPT)
    kept = stage.draft("확정할 초안", STRUCTURE, concept)
    dropped = stage.draft("버릴 초안", STRUCTURE, concept)
    committed = stage.write.commit_draft({"draft_no": _number(kept), "parent_no": concept})
    assert committed["ok"], committed
    discarded = stage.write.discard_draft({"draft_no": _number(dropped), "reason_text": "시험"})
    assert discarded["ok"], discarded

    assert _open_drafts(stage.draft("나중 초안", STRUCTURE, concept)) is None


def test_an_expired_draft_is_not_shown(stage: SurfaceStage) -> None:
    concept = stage.number_of("만료 컨셉", CONCEPT)
    stage.draft("오래 둔 초안", STRUCTURE, concept)
    stage.advance(10_000_000)

    assert _open_drafts(stage.draft("새 초안", STRUCTURE, concept)) is None


def test_a_draft_held_by_another_process_shows_only_its_number(tmp_path: Path) -> None:
    # One assembly owns a store at a time: the other process is the owner that came before this one and
    # left its draft open in the store.
    database = str(tmp_path / "shared.sqlite3")
    there = SurfaceStage(database)
    try:
        concept = there.number_of("두 프로세스 컨셉", CONCEPT)
        theirs = there.draft("저쪽 초안", STRUCTURE, concept)
    finally:
        there.close()
    here = SurfaceStage(database)
    try:
        notice = _open_drafts(here.draft("이쪽 초안", STRUCTURE, concept))

        assert notice is not None
        assert notice["drafts"] == []
        assert notice["elsewhere_draft_nos"] == [_number(theirs)]
    finally:
        here.close()


def test_a_conclusion_draft_gets_the_notice_too(stage: SurfaceStage) -> None:
    concept = stage.number_of("결론 컨셉", CONCEPT)
    implementation = stage.ladder(concept, (STRUCTURE, BEHAVIOUR, IMPLEMENTATION), prefix="결론")[-1]
    first = stage.draft("첫 시험", INTEGRATION, implementation)

    notice = _open_drafts(stage.draft("둘째 시험", INTEGRATION, implementation))

    assert notice is not None
    assert [row["draft_no"] for row in notice["drafts"]] == [_number(first)]
