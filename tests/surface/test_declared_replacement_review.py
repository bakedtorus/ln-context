"""초안이 밝힌 대체 — 리뷰가 더한 시험.

다른 대체 시험이 재지 않은 자리 넷이다. 세대 부모에서의 대체,
확정 때 부모·stage가 선언에서 어긋난 것, 그리고 서버가 다시 떠
초안 글이 사라진 뒤에도 확정이 장부의 선언을 읽는 것이다.
"""

from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
from typing import Any, ContextManager, Dict, List, Optional

from concept_sentence import concept_verb_parts
from surface_stage import BEHAVIOUR, CONCEPT, GENERATION, STRUCTURE, SurfaceStage

from lncontext.body.child_cap import SAME_STAGE_CHILDREN_MAX
from lncontext.interface_text import (
    REASON_REPLACED_NOT_SIBLING,
    REASON_REPLACEMENT_NOT_RETIRED,
    REFUSAL_FIX_ARGUMENT,
)
from lncontextservice.surface.call_attribution import CallerResolution, attributed_as

SESSION = "claude:s1"


def _as(caller: Optional[str]) -> ContextManager[None]:
    if caller is None:
        return nullcontext()
    return attributed_as(CallerResolution(caller_key=caller))


def _draft(
    stage: SurfaceStage, summary: str, stage_tag: str, parent: int, replaces_no: Optional[int]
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
        if stage_tag == CONCEPT:
            # concept 의 초안은 그 전용 문으로 연다 — 대체 선언도 그 문이 받는다.
            parts = concept_verb_parts(summary)
            if replaces_no is not None:
                parts["replaces_no"] = replaces_no
            return stage.concept_draft([stage.subject_noun()], parts.pop("verb_text"), f"{summary}의 본문", parent=parent,
                                       **parts)
        return stage.write.create_draft(payload)


def _faults(answer: Dict[str, Any]) -> List[Dict[str, Any]]:
    assert not answer["ok"], answer
    faults: List[Dict[str, Any]] = answer["rejection"]["faults"]
    return faults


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


def test_a_generation_at_the_cap_takes_a_declared_concept_replacement(
    stage: SurfaceStage,
) -> None:
    """세대 아래 concept 여덟 — 보통 초안은 거절되고, 밝힌 대체는 자리 그대로 선다."""
    with _as(SESSION):
        generation = stage.number_of("대체 세대", GENERATION)
        concepts = [
            stage.number_of(f"결정 {i}", CONCEPT, generation)
            for i in range(SAME_STAGE_CHILDREN_MAX)
        ]
    target = concepts[0]

    plain = _draft(stage, "새 결정", CONCEPT, generation, None)
    opened = _draft(stage, "고친 결정", CONCEPT, generation, target)
    assert opened["ok"], opened
    draft_no = int(opened["result"]["draft_no"])
    with _as(SESSION):
        committed = stage.write.commit_draft(
            {
                "draft_no": draft_no,
                "parent_no": generation,
                "cited_nos": [target],
                "supersedes_own_recent_no": target,
            }
        )

    assert [one["code"] for one in _faults(plain)] == [REFUSAL_FIX_ARGUMENT]
    assert committed["ok"], committed
    assert committed["result"]["superseded_no"] == target
    current = _current_children(stage, generation, CONCEPT)
    assert len(current) == SAME_STAGE_CHILDREN_MAX
    assert draft_no in current and target not in current


def test_a_commit_under_another_parent_points_at_the_declared_place(stage: SurfaceStage) -> None:
    """확정의 parent_no가 선언된 node의 부모와 다르면 parent_no로 replaced_not_sibling, 초안은 열려 있다."""
    with _as(SESSION):
        concept = stage.number_of("대체 컨셉", CONCEPT)
        first = stage.number_of("첫 구조", STRUCTURE, concept)
        second = stage.number_of("둘째 구조", STRUCTURE, concept)
        target = stage.number_of("동작", BEHAVIOUR, first)
    opened = _draft(stage, "고친 동작", BEHAVIOUR, first, target)
    assert opened["ok"], opened
    draft_no = int(opened["result"]["draft_no"])

    with _as(SESSION):
        moved = stage.write.commit_draft(
            {
                "draft_no": draft_no,
                "parent_no": second,
                "cited_nos": [target],
                "supersedes_own_recent_no": target,
            }
        )
        again = stage.write.commit_draft(
            {
                "draft_no": draft_no,
                "parent_no": first,
                "cited_nos": [target],
                "supersedes_own_recent_no": target,
            }
        )

    sibling = [one for one in _faults(moved) if one.get("reason_tag") == REASON_REPLACED_NOT_SIBLING]
    assert len(sibling) == 1, moved
    assert sibling[0]["code"] == REFUSAL_FIX_ARGUMENT
    assert sibling[0]["argument_name"] == "parent_no"
    assert sibling[0]["expected"] == {"parent_no": first, "stage_name": BEHAVIOUR}
    assert again["ok"], again


def test_a_commit_that_changes_the_stage_points_at_the_declared_place(stage: SurfaceStage) -> None:
    """고쳐 확정하며 stage를 바꾸면(concept 아래 structure → behaviour) stage_tag로 replaced_not_sibling이다.

    concept 으로 바꾸는 고친 확정은 문 앞에서 그 전용 문으로 가므로 다른 stage 로 잰다.
    """
    with _as(SESSION):
        concept = stage.number_of("대체 컨셉", CONCEPT)
        target = stage.number_of("구조", STRUCTURE, concept)
    opened = _draft(stage, "고친 구조", STRUCTURE, concept, target)
    assert opened["ok"], opened

    with _as(SESSION):
        changed = stage.write.modify_and_commit_draft(
            {
                "draft_no": opened["result"]["draft_no"],
                "parent_no": concept,
                "summary_text": "고친 결정",
                "body_text": "고친 결정의 본문",
                "stage_name": BEHAVIOUR,
                "cited_nos": [target],
                "supersedes_own_recent_no": target,
            }
        )

    sibling = [
        one for one in _faults(changed) if one.get("reason_tag") == REASON_REPLACED_NOT_SIBLING
    ]
    assert len(sibling) == 1, changed
    assert sibling[0]["argument_name"] == "stage_name"
    assert sibling[0]["expected"] == {"parent_no": concept, "stage_name": STRUCTURE}


def test_the_declaration_survives_a_server_restart(tmp_path: Path) -> None:
    """서버가 다시 떠 초안 글이 사라져도 확정은 장부의 선언을 읽는다 — 물림 없이는 서지 않는다."""
    database = str(tmp_path / "vault.sqlite3")
    first = SurfaceStage(database)
    try:
        with _as(SESSION):
            concept = first.number_of("대체 컨셉", CONCEPT)
            structure = first.number_of("구조", STRUCTURE, concept)
            target = first.number_of("동작", BEHAVIOUR, structure)
        opened = _draft(first, "고친 동작", BEHAVIOUR, structure, target)
        assert opened["ok"], opened
        draft_no = int(opened["result"]["draft_no"])
    finally:
        first.close()

    second = SurfaceStage(database)
    try:
        final: Dict[str, Any] = {
            "draft_no": draft_no,
            "parent_no": structure,
            "summary_text": "고친 동작",
            "body_text": "고친 동작의 본문",
            "stage_name": BEHAVIOUR,
            "cited_nos": [target],
        }
        with _as(SESSION):
            unretired = second.write.modify_and_commit_draft(final)
            retired = second.write.modify_and_commit_draft(
                {**final, "supersedes_own_recent_no": target}
            )
        reasons = [one.get("reason_tag") for one in _faults(unretired)]
        assert REASON_REPLACEMENT_NOT_RETIRED in reasons, unretired
        assert retired["ok"], retired
        assert retired["result"]["superseded_no"] == target
        assert _current_children(second, structure, BEHAVIOUR) == [draft_no]
    finally:
        second.close()
