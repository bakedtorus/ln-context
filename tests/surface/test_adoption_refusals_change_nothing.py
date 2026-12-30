"""리뷰 시험 — 데려가는 확정의 세 FIX_ARGUMENT 거절은 아무것도 바꾸지 않는다.

데려가기 설계의 첫째 끝나는 조건은 «넷의 거절이 각각 서고 아무것도 바뀌지 않는다»이다. 데려가기 시험 파일은
stage를 바꾼 확정에만 부모의 자식이 그대로임을 단언한다. 여기서는 세 거절(stage를 concept 밖으로 고침,
다른 부모, supersedes_own_recent_no 겹침)마다 거절 뒤에 부모의 concept 자식, 자식들의 재배치 사건,
겹침이 가리킨 node의 현행이 그대로이고, 초안이 열린 채 남아 원래 인자로 다시 확정하면 데려가기가
선다는 것을 같은 케이스 안에서 단언한다(설계 규칙의 꼴).
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List

import pytest
from surface_stage import CONCEPT, STRUCTURE, SurfaceStage
from test_draft_adoption_doors import (
    _children,
    _fault,
    _full_concept,
    _item,
    _migration_reasons,
    _open,
)

from lncontext.interface_text import (
    REASON_ADOPTION_PARENT_CHANGED,
    REASON_ADOPTION_WITH_REPLACEMENT,
)


def _stage_away(stage: SurfaceStage, tree: Dict[str, Any], draft_no: int) -> Dict[str, Any]:
    return stage.write.modify_and_commit_draft({
        "draft_no": draft_no,
        "parent_no": tree["upper"],
        "summary_text": "묶는 컨셉",
        "body_text": "묶는 컨셉의 본문",
        "stage_name": STRUCTURE,
    })


def _other_parent(stage: SurfaceStage, tree: Dict[str, Any], draft_no: int) -> Dict[str, Any]:
    return stage.write.commit_draft({"draft_no": draft_no, "parent_no": tree["other"]})


def _with_replacement(stage: SurfaceStage, tree: Dict[str, Any], draft_no: int) -> Dict[str, Any]:
    return stage.write.commit_draft({
        "draft_no": draft_no,
        "parent_no": tree["upper"],
        "cited_nos": [tree["children"][3]],
        "supersedes_own_recent_no": tree["children"][3],
    })


# 명사 stage 를 가진 저장소에서 stage 를 바꾸는 고친 확정은 문 앞에서 concept 의 전용 문으로 간다.
_TO_THE_CONCEPT_DOOR = "modify_and_commit_concept_draft"
REFUSALS: List[tuple[str, Callable[[SurfaceStage, Dict[str, Any], int], Dict[str, Any]]]] = [
    (_TO_THE_CONCEPT_DOOR, _stage_away),
    (REASON_ADOPTION_PARENT_CHANGED, _other_parent),
    (REASON_ADOPTION_WITH_REPLACEMENT, _with_replacement),
]


@pytest.mark.parametrize("reason_tag,commit", REFUSALS, ids=[one[0] for one in REFUSALS])
def test_a_refused_adopting_commit_changes_nothing_and_the_draft_commits_after(
        stage: SurfaceStage, reason_tag: str,
        commit: Callable[[SurfaceStage, Dict[str, Any], int], Dict[str, Any]]) -> None:
    tree = _full_concept(stage)
    tree["other"] = stage.number_of("다른 컨셉", CONCEPT)
    adopted = tree["children"][:2]
    draft_no = _open(stage, tree["upper"], adopted)
    other_children_before = _children(stage, tree["other"])

    refused = commit(stage, tree, draft_no)

    if reason_tag == _TO_THE_CONCEPT_DOOR:
        fault = refused["rejection"]["faults"][0]
        assert (fault["code"], fault["tool"]) == ("USE_OTHER_TOOL", _TO_THE_CONCEPT_DOOR), refused
    else:
        _fault(refused, reason_tag)
    assert _children(stage, tree["upper"]) == tree["children"]
    assert _children(stage, tree["other"]) == other_children_before
    for child in tree["children"]:
        assert _migration_reasons(stage, child) == [], child
    replaced = _item(stage, tree["children"][3])
    assert not replaced.get("node_state", {}).get("superseded_flag", False)
    # The draft stays open: committed with the original arguments, it adopts as designed.
    committed = stage.write.commit_draft({"draft_no": draft_no, "parent_no": tree["upper"]})
    assert committed["ok"], committed
    assert committed["result"]["adopted_child_nos"] == adopted
    assert _children(stage, tree["upper"]) == sorted(set(tree["children"]) - set(adopted) | {draft_no})
