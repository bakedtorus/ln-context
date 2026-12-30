"""legacy 닫기와 이어받기.

무대는 실 표면이다. 처분 문들의 끝나는 조건을 본다:

- 세대 이어받기 뒤 활성·legacy 계산 — 기본 밀린 일은 새 세대만, 옛 세대는 기점으로 걷는다.
  한 세대를 새 세대 여럿이 이어받고, 같은 후계의 재호출은 무변경이다.
- 이어받기 조건의 거절과, 성공 뒤 옛 node가 takeover로 자기 번호에 닫히고 새 node는 대기다
  (이미 누운 인용에 다는 문과 확정의 ``taken_over_nos`` 두 길).
- legacy 닫기 조건의 거절과, 성공 뒤 그 아래가 덮인다. 정리 조건은 트리의 열림이 아니라
  «그 node나 그 아래에 대기가 남음»이다 — 트리에서 닫혔어도 대기가 남으면 닫을 수 있고,
  대기가 없으면 ``nothing_waits`` 다.
- 같은 처분의 재호출은 무변경, 다른 처분은 거절이다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, Tuple

import pytest
from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    GENERATION,
    REFLECTION,
    STRUCTURE,
    SurfaceStage,
)

from lncontext.interface_text import (
    REASON_CITATION_ABSENT,
    REASON_DISPOSED_OTHERWISE,
    REASON_GENERATION_NOT_ACTIVE,
    REASON_GENERATION_NOT_LEGACY,
    REASON_NODE_NOT_CURRENT,
    REASON_NOT_WORK_STAGE,
    REASON_NOTHING_WAITS,
    REASON_TAKEOVER_KIND_MISMATCH,
    REASON_TAKEOVER_NOT_NEWER,
    REFUSAL_FIX_ARGUMENT,
)


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    root = tmp_path / "project"
    (root / ".ln_context").mkdir(parents=True)
    built = SurfaceStage(str(root / ".ln_context" / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _doors(stage: SurfaceStage) -> Any:
    return stage.write.work_ledger_doors()


def _reasons(answer: Dict[str, Any]) -> set:
    assert answer["ok"] is False, answer
    faults = answer["rejection"]["faults"]
    assert all(one["code"] == REFUSAL_FIX_ARGUMENT for one in faults)
    return {one.get("reason_tag") for one in faults}


def _cite(stage: SurfaceStage, summary: str, stage_tag: str, parent: int, cited: int,
          **extra: Any) -> Dict[str, Any]:
    opened = stage.draft(summary, stage_tag, parent)
    assert opened["ok"], opened
    return stage.write.commit_draft(
        {"draft_no": opened["result"]["draft_no"], "parent_no": parent, "cited_nos": [cited], **extra}
    )


def _two_generations(stage: SurfaceStage) -> Tuple[int, int, int, int, int]:
    """옛 세대(컨셉·구조·동작)와 그것을 인용해 이어받은 새 세대."""
    old = stage.number_of("옛 세대", GENERATION)
    old_concept = stage.number_of("옛 컨셉", CONCEPT, old)
    old_structure = stage.number_of("옛 구조", STRUCTURE, old_concept)
    old_behaviour = stage.number_of("옛 동작", BEHAVIOUR, old_structure)
    new = _cite(stage, "새 세대", GENERATION, 0, old)["result"]["node_no"]
    return old, old_concept, old_structure, old_behaviour, new


def _waiting_nos(stage: SurfaceStage, **payload: Any) -> list:
    answer = stage.read.get_waiting_work(payload)
    assert answer["ok"], answer
    return [row["node_no"] for row in answer["result"]["ready_rows"]]


def _claim(stage: SurfaceStage, *node_nos: int) -> None:
    """node마다 «제 부모를 다 덮었다» 신고를 단다."""
    for node_no in node_nos:
        claimed = _doors(stage).claim_parent_coverage(
            {"node_no": node_no, "covers_parent_tag": "full"}
        )
        assert claimed["ok"], claimed


def _covered_chain(stage: SurfaceStage, parent: int, prefix: str) -> Tuple[int, ...]:
    """concept 아래 다 덮이고 verdict로 닫힌 사슬 — 아래 어디에도 대기가 없다."""
    structure = stage.number_of(f"{prefix} 구조", STRUCTURE, parent)
    behaviour, implementation, integration = stage.ladder(structure, prefix=prefix)
    _claim(stage, structure, behaviour, implementation, integration)
    record = stage.number_of(f"{prefix} 시험 기록", REFLECTION, integration, verdict="done")
    return structure, behaviour, implementation, integration, record


def _state(stage: SurfaceStage, node_no: int) -> Dict[str, Any]:
    entry = stage.read.get_nodes({"node_nos": [node_no]})["result"]["entries"][0]
    return entry["item"]["node_state"]


def test_a_generation_takeover_makes_the_old_one_legacy(stage: SurfaceStage) -> None:
    old, old_concept, old_structure, old_behaviour, new = _two_generations(stage)
    new_concept = stage.number_of("새 컨셉", CONCEPT, new)
    assert set(_waiting_nos(stage)) >= {old_concept, new_concept}

    marked = _doors(stage).mark_citation_as_takeover({"node_no": new, "cited_no": old})

    assert marked["ok"], marked
    assert "close_basis" not in marked["result"], "a generation is never stamped closed"
    assert _waiting_nos(stage) == [new_concept]
    assert _waiting_nos(stage, origin_no=old) == [old_concept, old_structure, old_behaviour]
    rows = {row["node_no"]: row for row in stage.read.get_subtree({"subtree_root_no": old})["result"]["rows"]}
    assert rows[old]["state_tag"] == "open"
    again = _doors(stage).mark_citation_as_takeover({"node_no": new, "cited_no": old})
    assert again["result"]["already_disposed_flag"] is True


def test_a_generation_can_be_taken_over_by_several_successors(stage: SurfaceStage) -> None:
    old, *_, new = _two_generations(stage)
    _doors(stage).mark_citation_as_takeover({"node_no": new, "cited_no": old})
    second = _cite(stage, "또 하나의 새 세대", GENERATION, 0, old)["result"]["node_no"]

    marked = _doors(stage).mark_citation_as_takeover({"node_no": second, "cited_no": old})

    assert marked["ok"], marked
    assert marked["result"]["already_disposed_flag"] is False
    again = _doors(stage).mark_citation_as_takeover({"node_no": second, "cited_no": old})
    assert again["result"]["already_disposed_flag"] is True
    # 확정의 taken_over_nos도 같은 규칙이다 — 다른 후계의 이어받기가 이미 있어도 선다.
    third = _cite(stage, "셋째 새 세대", GENERATION, 0, old, taken_over_nos=[old])
    assert third["ok"], third
    assert third["result"]["taken_over_nos"] == [old]
    assert old not in _waiting_nos(stage)


def test_a_generation_takes_over_another_without_citing_it(stage: SurfaceStage) -> None:
    """세대끼리의 이어받기는 인용을 요구하지 않는다 — 표시 문과 확정 두 길."""
    old = stage.number_of("옛 세대", GENERATION)
    old_concept = stage.number_of("옛 컨셉", CONCEPT, old)
    uncited = stage.number_of("인용 없는 새 세대", GENERATION, 0)

    marked = _doors(stage).mark_citation_as_takeover({"node_no": uncited, "cited_no": old})

    assert marked["ok"], marked
    assert old_concept not in _waiting_nos(stage)
    committed = stage.draft("인용 없이 이어받는 세대", GENERATION, 0)
    laid = stage.write.commit_draft(
        {"draft_no": committed["result"]["draft_no"], "parent_no": 0, "taken_over_nos": [old]}
    )
    assert laid["ok"], laid
    assert laid["result"]["taken_over_nos"] == [old]
    # 작업 축 쌍은 여전히 인용을 요구한다.
    new_concept = stage.number_of("새 컨셉", CONCEPT, uncited)
    work = _doors(stage).mark_citation_as_takeover({"node_no": new_concept, "cited_no": old_concept})
    assert _reasons(work) == {REASON_CITATION_ABSENT}


def test_a_takeover_closes_the_old_node_and_leaves_the_new_one_waiting(stage: SurfaceStage) -> None:
    old, old_concept, old_structure, _, new = _two_generations(stage)
    _doors(stage).mark_citation_as_takeover({"node_no": new, "cited_no": old})

    committed = _cite(stage, "새 컨셉", CONCEPT, new, old_concept, taken_over_nos=[old_concept])

    assert committed["ok"], committed
    new_concept = committed["result"]["node_no"]
    assert committed["result"]["taken_over_nos"] == [old_concept]
    state = _state(stage, old_concept)
    assert state["work_state_tag"] == "disposed"
    assert state["closing"] == {"closing_tag": "takeover", "successor_no": new_concept}
    row = {r["node_no"]: r for r in stage.read.get_subtree({"subtree_root_no": old})["result"]["rows"]}[old_concept]
    assert (row["state_tag"], row["close_basis"]) == ("resolved", "takeover")
    assert new_concept in _waiting_nos(stage)
    assert old_structure not in _waiting_nos(stage, origin_no=old), "what is under it went with it"
    later = _cite(stage, "새 구조 자리", CONCEPT, new, old_structure)["result"]["node_no"]
    assert _waiting_nos(stage, origin_no=old) == []
    # 이어받힌 조상 아래에는 대기가 없다 — 트리에서 열려 있어도 정리할 일이 없다.
    marked = _doors(stage).mark_citation_as_takeover({"node_no": later, "cited_no": old_structure})
    assert _reasons(marked) == {REASON_NOTHING_WAITS}


def test_takeover_conditions_refuse_with_their_reasons(stage: SurfaceStage) -> None:
    old, old_concept, old_structure, _, new = _two_generations(stage)
    new_concept = stage.number_of("새 컨셉", CONCEPT, new)
    uncited = _doors(stage).mark_citation_as_takeover({"node_no": new_concept, "cited_no": old_concept})
    assert REASON_CITATION_ABSENT in _reasons(uncited)
    assert REASON_GENERATION_NOT_LEGACY in _reasons(uncited), "the old generation is not taken over yet"
    _doors(stage).mark_citation_as_takeover({"node_no": new, "cited_no": old})
    older = _doors(stage).mark_citation_as_takeover({"node_no": old_concept, "cited_no": new_concept})
    assert REASON_TAKEOVER_NOT_NEWER in _reasons(older)
    another_old = stage.number_of("또 하나의 옛 세대", GENERATION)
    mixed = _cite(stage, "새 컨셉 둘", CONCEPT, new, another_old, taken_over_nos=[another_old])
    assert _reasons(mixed) == {REASON_TAKEOVER_KIND_MISMATCH}
    from_old = _cite(stage, "옛 자리의 구조", STRUCTURE, old_concept, old_structure,
                     taken_over_nos=[old_structure])
    assert REASON_GENERATION_NOT_ACTIVE in _reasons(from_old)
    absent = _doors(stage).mark_citation_as_takeover({"node_no": 999_999, "cited_no": old_concept})
    assert _reasons(absent) == {REASON_NODE_NOT_CURRENT}


def test_a_legacy_close_closes_the_node_and_everything_under_it(stage: SurfaceStage) -> None:
    old, old_concept, old_structure, old_behaviour, new = _two_generations(stage)
    new_concept = stage.number_of("새 컨셉", CONCEPT, new)
    in_active = _doors(stage).close_node_as_legacy({"node_no": new_concept, "reason_text": "x"})
    assert _reasons(in_active) == {REASON_GENERATION_NOT_LEGACY}
    assert "reflection" in in_active["rejection"]["faults"][0]["expected"]
    finished_concept = stage.number_of("끝난 옛 컨셉", CONCEPT, old)
    finished, *_, record = _covered_chain(stage, finished_concept, "끝난")
    _doors(stage).mark_citation_as_takeover({"node_no": new, "cited_no": old})
    off_axis = _doors(stage).close_node_as_legacy({"node_no": old, "reason_text": "x"})
    assert REASON_NOT_WORK_STAGE in _reasons(off_axis), "a generation is never closed as legacy"
    settled = _doors(stage).close_node_as_legacy({"node_no": record, "reason_text": "x"})
    assert _reasons(settled) == {REASON_NOTHING_WAITS}, "a reflection with a verdict waits for nothing"
    resolved = _doors(stage).close_node_as_legacy({"node_no": finished, "reason_text": "x"})
    assert _reasons(resolved) == {REASON_NOTHING_WAITS}
    blank = _doors(stage).close_node_as_legacy({"node_no": old_structure, "reason_text": " "})
    assert blank["ok"] is False

    closed = _doors(stage).close_node_as_legacy({"node_no": old_structure, "reason_text": "0.4에서 버린 설계"})

    assert closed["result"] == {"node_no": old_structure, "close_basis": "legacy",
                                "already_disposed_flag": False}
    assert old_structure not in _waiting_nos(stage, origin_no=old)
    assert old_concept in _waiting_nos(stage, origin_no=old)
    assert _state(stage, old_structure)["closing"] == {"closing_tag": "legacy",
                                                       "reason_text": "0.4에서 버린 설계"}
    assert _state(stage, old_behaviour).get("work_state_tag") is None, "covered by the closing above"
    again = _doors(stage).close_node_as_legacy({"node_no": old_structure, "reason_text": "다른 사유"})
    assert again["result"]["already_disposed_flag"] is True
    taken = _cite(stage, "새 구조", CONCEPT, new, old_structure)["result"]["node_no"]
    other = _doors(stage).mark_citation_as_takeover({"node_no": taken, "cited_no": old_structure})
    assert _reasons(other) == {REASON_DISPOSED_OTHERWISE}
    closed_concept = _doors(stage).close_node_as_legacy({"node_no": finished_concept, "reason_text": "끝난 일"})
    assert _reasons(closed_concept) == {REASON_NOTHING_WAITS}, "nothing waits under it"


def test_cleanup_follows_what_waits_not_the_tree(stage: SurfaceStage) -> None:
    """트리에서 닫혔어도 대기가 남은 옛 node는 정리할 수 있다."""
    old, *_, new = _two_generations(stage)
    stale_concept = stage.number_of("고착된 옛 컨셉", CONCEPT, old)
    stale_structure = stage.number_of("고착된 옛 구조", STRUCTURE, stale_concept)
    _doors(stage).mark_citation_as_takeover({"node_no": new, "cited_no": old})
    _doors(stage).close_node_as_legacy({"node_no": stale_structure, "reason_text": "버린 구조"})
    rows = {r["node_no"]: r for r in stage.read.get_subtree({"subtree_root_no": old})["result"]["rows"]}
    assert rows[stale_concept]["state_tag"] == "resolved", "closed by its only child"
    assert stale_concept in _waiting_nos(stage, origin_no=old), "no coverage report, so it waits"

    closed = _doors(stage).close_node_as_legacy({"node_no": stale_concept, "reason_text": "버린 컨셉"})

    assert closed["ok"], closed
    assert stale_concept not in _waiting_nos(stage, origin_no=old)


def test_review_and_redesign_waiting_keep_old_work_to_clean_up(stage: SurfaceStage) -> None:
    """integration은 reflection이, 열린 reflection은 후속이 덮는다 — 그 대기도 정리 대상이다."""
    old, *_, new = _two_generations(stage)
    covered_concept = stage.number_of("다 덮인 옛 컨셉", CONCEPT, old)
    *_, integration, record = _covered_chain(stage, covered_concept, "다 덮인")
    reviewed = stage.number_of("열린 반성의 옛 컨셉", CONCEPT, old)
    *_, open_integration, _ = _covered_chain(stage, reviewed, "열린 반성")
    open_record = stage.number_of("빠진 것이 있다", REFLECTION, open_integration)
    lone_concept = stage.number_of("리뷰를 기다리는 옛 컨셉", CONCEPT, old)
    lone_structure = stage.number_of("리뷰를 기다리는 구조", STRUCTURE, lone_concept)
    lone_behaviour, lone_implementation, lone_integration = stage.ladder(
        lone_structure, prefix="리뷰 대기"
    )
    _claim(stage, lone_structure, lone_behaviour, lone_implementation, lone_integration)
    _doors(stage).mark_citation_as_takeover({"node_no": new, "cited_no": old})

    waiting = set(_waiting_nos(stage, origin_no=old))

    assert lone_integration in waiting, "an integration waits for its review"
    assert open_record in waiting, "an open reflection waits for a follow-up"
    assert integration not in waiting and record not in waiting
    assert _state(stage, integration)["work_state_tag"] == "covered"
    assert _state(stage, integration)["coverage_claim"]["claimant_no"] == record
    for node_no in (lone_concept, reviewed):
        closed = _doors(stage).close_node_as_legacy({"node_no": node_no, "reason_text": "옛 일"})
        assert closed["ok"], closed
    assert lone_integration not in _waiting_nos(stage, origin_no=old)


def test_a_reflection_covers_an_old_chain_that_never_reported(stage: SurfaceStage) -> None:
    """신고 제도 이전의 옛 사슬도 reflection 하나로 concept까지 덮인다."""
    old, *_, new = _two_generations(stage)
    reviewed = stage.number_of("리뷰가 끝난 옛 컨셉", CONCEPT, old)
    structure = stage.number_of("리뷰가 끝난 구조", STRUCTURE, reviewed)
    behaviour, implementation, integration = stage.ladder(structure, prefix="옛 사슬")
    record = stage.number_of("옛 사슬 판정", REFLECTION, integration, verdict="done")
    redesign = stage.number_of("반성만 열린 옛 컨셉", CONCEPT, old)
    *_, open_integration = stage.ladder(
        stage.number_of("반성만 열린 구조", STRUCTURE, redesign), prefix="반성 열림"
    )
    open_record = stage.number_of("빠진 것이 있다", REFLECTION, open_integration)
    _doors(stage).mark_citation_as_takeover({"node_no": new, "cited_no": old})

    waiting = set(_waiting_nos(stage, origin_no=old))

    assert waiting.isdisjoint({reviewed, structure, behaviour, implementation, integration, record})
    assert redesign not in waiting and open_record in waiting, "only the open reflection waits"
    assert _state(stage, implementation)["work_state_tag"] == "covered"
    assert _state(stage, implementation)["coverage_claim"]["claimant_no"] == record
    assert _state(stage, reviewed)["coverage_claim"]["claimant_no"] == record


def test_an_open_reflection_of_a_legacy_generation_is_closed_as_legacy(stage: SurfaceStage) -> None:
    """legacy 닫기는 legacy 세대의 열린 reflection도 받는다 — 이어받기는 받지 않는다."""
    old, *_, new = _two_generations(stage)
    concept = stage.number_of("반성이 남은 옛 컨셉", CONCEPT, old)
    *_, integration, _ = _covered_chain(stage, concept, "반성 남음")
    open_record = stage.number_of("빠진 것이 있다", REFLECTION, integration)
    new_concept = stage.number_of("새 컨셉", CONCEPT, new)
    new_integration = _covered_chain(stage, new_concept, "새 사슬")[3]
    active_record = stage.number_of("새 세대의 열린 반성", REFLECTION, new_integration)
    _doors(stage).mark_citation_as_takeover({"node_no": new, "cited_no": old})
    assert open_record in _waiting_nos(stage, origin_no=old)
    taken = _cite(stage, "반성을 잇는 새 구조", CONCEPT, new, open_record)["result"]["node_no"]
    kind = _doors(stage).mark_citation_as_takeover({"node_no": taken, "cited_no": open_record})
    assert REASON_TAKEOVER_KIND_MISMATCH in _reasons(kind), "a reflection is followed up, not taken over"

    closed = _doors(stage).close_node_as_legacy({"node_no": open_record, "reason_text": "0.4에서 안 가져감"})

    assert closed["result"] == {"node_no": open_record, "close_basis": "legacy",
                                "already_disposed_flag": False}
    assert open_record not in _waiting_nos(stage, origin_no=old)
    rows = {r["node_no"]: r for r in stage.read.get_subtree({"subtree_root_no": old})["result"]["rows"]}
    assert (rows[open_record]["state_tag"], rows[open_record]["close_basis"]) == ("resolved", "legacy")
    assert _state(stage, open_record)["closing"] == {"closing_tag": "legacy",
                                                     "reason_text": "0.4에서 안 가져감"}
    active = _doors(stage).close_node_as_legacy({"node_no": active_record, "reason_text": "x"})
    assert _reasons(active) == {REASON_GENERATION_NOT_LEGACY}

