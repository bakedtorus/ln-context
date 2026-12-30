"""같은 stage 자식 상한이 초안·확정·옮기기 문에서 선다.

실 조립(표면·라이터 큐)으로 잰다. 상한은 여덟이다.
"""

from __future__ import annotations

from typing import Any, Dict, List

from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    IMPLEMENTATION,
    INTEGRATION,
    REFLECTION,
    STRUCTURE,
    SurfaceStage,
)

from lncontext.body.child_cap import SAME_STAGE_CHILDREN_MAX
from lncontext.interface_text import (
    REASON_CHILDREN_AT_CAP,
    REFUSAL_COMMIT_FIRST,
    REFUSAL_FIX_ARGUMENT,
)

IDEA = "idea"


def _fill(stage: SurfaceStage, parent: int, tag: str, prefix: str, count: int) -> List[int]:
    return [stage.number_of(f"{prefix} {i}", tag, parent) for i in range(count)]


def _cap_fault(answer: Dict[str, Any], code: str) -> Dict[str, Any]:
    assert not answer["ok"], answer
    faults = [one for one in answer["rejection"]["faults"] if one.get("reason_tag") == REASON_CHILDREN_AT_CAP]
    assert len(faults) == 1, answer
    assert faults[0]["code"] == code
    return dict(faults[0])


def _full_structure(stage: SurfaceStage) -> Dict[str, Any]:
    concept = stage.number_of("상한 컨셉", CONCEPT)
    structure = stage.number_of("상한 구조", STRUCTURE, concept)
    children = _fill(stage, structure, BEHAVIOUR, "동작", SAME_STAGE_CHILDREN_MAX)
    return {"concept": concept, "structure": structure, "children": children}


def test_a_ninth_draft_points_at_splitting_the_parent(stage: SurfaceStage) -> None:
    """둘째·셋째 — 아홉째 초안은 번호 없이 거절되고, 거절은 과다한 부모를 가르는 문을
    가리킨다; 그 부모의 다른 형제 아래에는 선다."""
    tree = _full_structure(stage)

    refused = stage.draft("아홉째 동작", BEHAVIOUR, tree["structure"])

    fault = _cap_fault(refused, REFUSAL_COMMIT_FIRST)
    assert "result" not in refused
    assert fault["argument_name"] == "parent_no"
    assert fault["node_no"] == tree["structure"]
    assert fault["child_nos"] == tree["children"]
    assert fault["next_tool"] == "split_node_by_chunks"
    assert "requirements" not in fault
    sibling = stage.number_of("다른 갈래의 구조", STRUCTURE, tree["concept"])
    assert stage.draft("아홉째 동작", BEHAVIOUR, sibling)["ok"]


def test_a_commit_rechecks_and_the_draft_can_move_to_the_sibling(stage: SurfaceStage) -> None:
    """넷째 — 초안 뒤 형제가 차면 확정이 거절되고, 같은 초안을 새 부모로 다시 확정한다."""
    concept = stage.number_of("경합 컨셉", CONCEPT)
    structure = stage.number_of("경합 구조", STRUCTURE, concept)
    _fill(stage, structure, BEHAVIOUR, "동작", SAME_STAGE_CHILDREN_MAX - 1)
    opened = stage.draft("먼저 연 동작", BEHAVIOUR, structure)
    assert opened["ok"], opened
    draft_no = opened["result"]["draft_no"]
    stage.number_of("여덟째 동작", BEHAVIOUR, structure)

    refused = stage.write.commit_draft({"draft_no": draft_no, "parent_no": structure})

    _cap_fault(refused, REFUSAL_COMMIT_FIRST)
    sibling = stage.number_of("나눈 구조", STRUCTURE, concept)
    again = stage.write.commit_draft({"draft_no": draft_no, "parent_no": sibling})
    assert again["ok"], again


def test_a_full_generation_points_at_its_concepts(stage: SurfaceStage) -> None:
    """다섯째 — 세대 아래 concept 여덟 뒤의 concept은 그 concept들 가운데 하나 아래로 간다."""
    generation = stage.generation()
    concepts = _fill(stage, generation, CONCEPT, "컨셉", SAME_STAGE_CHILDREN_MAX)

    fault = _cap_fault(stage.draft("아홉째 컨셉", CONCEPT, generation), REFUSAL_FIX_ARGUMENT)

    assert fault["expected"] == {"max": SAME_STAGE_CHILDREN_MAX, "parent_nos": concepts}
    assert stage.draft("아홉째 컨셉", CONCEPT, concepts[0])["ok"]


def test_conclusion_and_storehouse_stages_have_no_cap(stage: SurfaceStage) -> None:
    """여섯째 — integration 아래 reflection과 idea 아래 idea는 아홉째도 선다."""
    concept = stage.number_of("결론 컨셉", CONCEPT)
    implementation = stage.ladder(concept, (STRUCTURE, BEHAVIOUR, IMPLEMENTATION), prefix="결론")[-1]
    integration = stage.number_of("시험", INTEGRATION, implementation)
    _fill(stage, integration, REFLECTION, "리뷰", SAME_STAGE_CHILDREN_MAX + 1)
    idea = stage.number_of("아이디어 뿌리", IDEA)
    _fill(stage, idea, IDEA, "아이디어", SAME_STAGE_CHILDREN_MAX + 1)


def test_other_stage_children_are_not_counted(stage: SurfaceStage) -> None:
    """일곱째 — concept 아래 concept 여덟이 있어도 structure 첫째는 선다."""
    concept = stage.number_of("위 컨셉", CONCEPT)
    _fill(stage, concept, CONCEPT, "아래 컨셉", SAME_STAGE_CHILDREN_MAX)
    assert stage.draft("첫 구조", STRUCTURE, concept)["ok"]


def test_moves_into_a_full_parent_are_refused(stage: SurfaceStage) -> None:
    """leaf 이동과 subtree 이동은 새 부모가 차 있으면 아무것도 옮기지 않는다."""
    tree = _full_structure(stage)
    elsewhere = stage.number_of("다른 구조", STRUCTURE, tree["concept"])
    stray = stage.number_of("떠돌던 동작", BEHAVIOUR, elsewhere)

    leaf = stage.write.move_leaf_to_other_stage(
        {
            "node_no": stray,
            "new_parent_no": tree["structure"],
            "expected_body_text": stage.body_of(stray),
            "new_stage_name": BEHAVIOUR,
            "reason_text": "시험",
        }
    )
    subtree = stage.write.move_subtree_if_none_resolved(
        {
            "node_no": stray,
            "new_parent_no": tree["structure"],
            "expected_body_text": stage.body_of(stray),
            "reason_text": "시험",
        }
    )

    for answer in (leaf, subtree):
        fault = _cap_fault(answer, REFUSAL_COMMIT_FIRST)
        assert fault["argument_name"] == "new_parent_no"
    node = stage.read.get_nodes({"node_nos": [stray]})["result"]["entries"][0]["item"]
    assert node["current_parent_no"] == elsewhere


def test_a_concept_move_into_a_full_generation_is_refused(stage: SurfaceStage) -> None:
    """concept 여덟을 가진 세대 아래로는 concept을 옮기지 못한다."""
    generation = stage.generation()
    concepts = _fill(stage, generation, CONCEPT, "컨셉", SAME_STAGE_CHILDREN_MAX)
    nested = stage.number_of("안쪽 컨셉", CONCEPT, concepts[0])

    refused = stage.write.move_concept_subtree(
        {
            "concept_no": nested,
            "new_parent_no": generation,
            "expected_body_text": stage.body_of(nested),
            "reason_text": "시험",
        }
    )

    fault = _cap_fault(refused, REFUSAL_FIX_ARGUMENT)
    assert fault["argument_name"] == "new_parent_no"
    assert fault["expected"]["parent_nos"] == concepts


def test_a_full_parent_s_own_child_is_not_counted_against_itself(stage: SurfaceStage) -> None:
    """이미 그 부모의 자식인 node는 셈에서 빠져 상한 거절을 받지 않는다."""
    tree = _full_structure(stage)
    own = tree["children"][0]

    answer = stage.write.move_subtree_if_none_resolved(
        {
            "node_no": own,
            "new_parent_no": tree["structure"],
            "expected_body_text": stage.body_of(own),
            "reason_text": "시험",
        }
    )

    faults = answer.get("rejection", {}).get("faults", [])
    assert all(one.get("reason_tag") != REASON_CHILDREN_AT_CAP for one in faults), answer


def test_a_full_parent_s_child_can_be_replaced_by_a_successor_beside_it(stage: SurfaceStage) -> None:
    """제자리 대체의 후계는 대상과 같은 부모 아래 같은 stage로 선다 — 대체할 자식을 replaces_no로
    밝히면 상한에 닿은 부모의 자식도 고쳐 쓸 수 있다(설계의 재현)."""
    tree = _full_structure(stage)

    successor = stage.write.create_draft({
        "summary_text": "고친 동작",
        "body_text": "고친 동작의 본문",
        "stage_name": BEHAVIOUR,
        "parent_no": tree["structure"],
        "replaces_no": tree["children"][0],
        "author_text": "시험",
    })

    assert successor["ok"], successor
