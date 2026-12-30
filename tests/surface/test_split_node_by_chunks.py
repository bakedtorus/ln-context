"""split_node_by_chunks — 표면에서 본 split.

실 조립으로 잰다. 끝나는 조건은 두 동작이 들었다: 끼어든 청크가 있는 분할의 통과, 한 문장
빠진 분할의 거절과 값, 자식 하나 빠진 배정의 거절과 값, P 상한의 거절과 next_tool(동작 A);
분할 뒤 X가 검색에서 빠지고 N1·N2가 P의 형제로 서며 간선 셋과 자식 배치가 맞음, 상한 거절
문면의 두 문(동작 B).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    IMPLEMENTATION,
    STRUCTURE,
    SurfaceStage,
    nos,
)

from lncontext.body.child_cap import SAME_STAGE_CHILDREN_MAX
from lncontext.interface_text import (
    REASON_CHILDREN_AT_CAP,
    REASON_CHILDREN_NOT_PARTITION,
    REASON_CHUNKS_NOT_PARTITION,
    REFUSAL_COMMIT_FIRST,
    REFUSAL_FIX_ARGUMENT,
)
from lncontextservice.surface.tool_catalog import default_catalog

BODY = "저장은 파일이다. 읽기는 캐시를 거친다. 쓰기는 큐를 지난다. 삭제는 없다."


def _scene(stage: SurfaceStage) -> Dict[str, Any]:
    concept = stage.number_of("컨셉", CONCEPT)
    target = stage.number_of("과다 구조 X", STRUCTURE, concept, body=BODY)
    children = [
        stage.number_of(f"동작 {index}", BEHAVIOUR, target) for index in range(4)
    ]
    return {"concept": concept, "target": target, "children": children}


def _payload(scene: Dict[str, Any], **overrides: Any) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "node_no": scene["target"],
        "expected_body_text": BODY,
        "successor_summary_text": "저장과 쓰기",
        "successor_addition_text": "저장 경로를 다룬다.",
        # 끼어든 청크 — 원문 차례를 지키되 둘째 part의 문장이 사이에 있다.
        "successor_chunk_texts": ["저장은 파일이다.", "쓰기는 큐를 지난다."],
        "successor_child_nos": scene["children"][:2],
        "sibling_summary_text": "읽기와 삭제",
        "sibling_addition_text": "읽기 경로를 다룬다.",
        "sibling_chunk_texts": ["읽기는 캐시를 거친다.", "삭제는 없다."],
        "sibling_child_nos": scene["children"][2:],
        "author_text": "시험",
    }
    payload.update(overrides)
    return payload


def _item(stage: SurfaceStage, node_no: int) -> Dict[str, Any]:
    answer = stage.read.get_nodes({"node_nos": [node_no]})
    assert answer["ok"], answer
    return answer["result"]["entries"][0]["item"]


def _one_fault(answer: Dict[str, Any], code: str) -> Dict[str, Any]:
    assert not answer["ok"], answer
    faults = answer["rejection"]["faults"]
    assert len(faults) == 1, answer
    assert faults[0]["code"] == code, answer
    return dict(faults[0])


def _retrieved_nos(stage: SurfaceStage, query: str) -> List[int]:
    answer = stage.read.retrieve_nodes({"query_text": query})
    assert answer["ok"], answer
    # 히트 줄이 아니라 모집단(node_nos)을 읽는다 — 수명 장부가 접은 줄과 스코프가 뺀 것을 가른다.
    return list(answer["result"].get("node_nos", []))


def test_an_interleaved_partition_divides_the_node_into_two_siblings(tmp_path: Path) -> None:
    """동작 B 첫째 — X가 검색에서 빠지고 N1·N2가 P의 형제로 서며 간선 셋과 자식 배치가 맞는다."""
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        scene = _scene(stage)

        answer = stage.write.split_node_by_chunks(_payload(scene))

        assert answer["ok"], answer
        result = answer["result"]
        successor, sibling = result["successor_no"], result["sibling_no"]
        assert successor > scene["target"] and sibling == successor + 1
        assert result["target_no"] == scene["target"]
        assert result["stage_tag"] == STRUCTURE
        assert (result["migrated_children"], result["relocated_children"]) == (2, 2)
        first = _item(stage, successor)
        second = _item(stage, sibling)
        assert first["current_parent_no"] == scene["concept"]
        assert second["current_parent_no"] == scene["concept"]
        assert first["stage_tag"] == STRUCTURE and second["stage_tag"] == STRUCTURE
        assert first["body_text"] == "저장 경로를 다룬다.\n저장은 파일이다. 쓰기는 큐를 지난다."
        assert second["body_text"] == "읽기 경로를 다룬다.\n읽기는 캐시를 거친다. 삭제는 없다."
        # 간선 셋 — 둘 다 X를 인용하고, N2가 N1을 보완하고, N1이 X를 물렸다.
        assert scene["target"] in nos(first["node_state"]["cited_nos"])
        assert scene["target"] in nos(second["node_state"]["cited_nos"])
        assert second["node_state"]["complements"] == [successor]
        assert sorted(nos(first["node_state"]["child_nos"])) == scene["children"][:2]
        assert sorted(nos(second["node_state"]["child_nos"])) == scene["children"][2:]
        for child in scene["children"][2:]:
            assert _item(stage, child)["current_parent_no"] == sibling
        subtree = stage.read.get_subtree({"subtree_root_no": scene["concept"]})
        assert subtree["ok"], subtree
        rows = {row["node_no"]: row for row in subtree["result"]["rows"]}
        assert rows[scene["target"]]["successor_no"] == successor
        # 검색은 X를 더 보이지 않고 두 새 node를 보인다.
        found = _retrieved_nos(stage, "저장은 파일이다")
        assert scene["target"] not in found
        assert successor in found or sibling in found
    finally:
        stage.close()


def test_a_dropped_sentence_is_refused_with_the_place_and_the_chunk(tmp_path: Path) -> None:
    """동작 A 둘째 — 한 문장 빠진 분할은 커서 자리의 원문과 걸린 청크를 값으로 싣고 아무것도 안 쓴다."""
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        scene = _scene(stage)
        payload = _payload(scene, sibling_chunk_texts=["삭제는 없다."])

        answer = stage.write.split_node_by_chunks(payload)

        fault = _one_fault(answer, REFUSAL_FIX_ARGUMENT)
        assert fault["reason_tag"] == REASON_CHUNKS_NOT_PARTITION
        # 두 part가 다 기다리는 자리다 — 첫 part를 이름하고 기다리던 청크 둘을 다 보인다.
        assert fault["argument_name"] == "successor_chunk_texts"
        assert fault["expected"].startswith("읽기는 캐시를 거친다.")
        assert fault["actual"] == "쓰기는 큐를 지난다."
        assert fault["detail"]["fault_tag"] == "unmatched"
        assert fault["detail"]["cursor"] == len("저장은 파일이다. ")
        assert fault["detail"]["chunk_index"] == 1
        assert fault["detail"]["pending_chunks"] == [
            {"argument_name": "successor_chunk_texts", "chunk_index": 1, "chunk_text": "쓰기는 큐를 지난다."},
            {"argument_name": "sibling_chunk_texts", "chunk_index": 0, "chunk_text": "삭제는 없다."},
        ]
        assert nos(_item(stage, scene["target"])["node_state"]["child_nos"]) == scene["children"]
        assert scene["target"] in _retrieved_nos(stage, "저장은 파일이다")
    finally:
        stage.close()


def test_a_child_left_out_is_refused_with_the_missing_number(tmp_path: Path) -> None:
    """동작 A 셋째 — 자식 하나 빠진 배정은 빠진 번호를 expected에, 남는 번호를 actual에 싣는다."""
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        scene = _scene(stage)
        elsewhere = stage.number_of("다른 구조", STRUCTURE, scene["concept"])
        stranger = stage.number_of("남의 동작", BEHAVIOUR, elsewhere)
        payload = _payload(
            scene,
            successor_child_nos=scene["children"][:1],
            sibling_child_nos=[*scene["children"][2:], stranger],
        )

        answer = stage.write.split_node_by_chunks(payload)

        fault = _one_fault(answer, REFUSAL_FIX_ARGUMENT)
        assert fault["reason_tag"] == REASON_CHILDREN_NOT_PARTITION
        assert fault["argument_name"] == "sibling_child_nos"
        assert fault["expected"] == [scene["children"][1]]
        assert fault["actual"] == [stranger]
        assert fault["node_no"] == scene["target"]
    finally:
        stage.close()


def test_a_full_parent_is_refused_and_pointed_at_splitting_itself(tmp_path: Path) -> None:
    """동작 A 넷째·동작 B 둘째 — P가 상한이면 COMMIT_FIRST children_at_cap에 next_tool이 이 문이고
    node_no가 P다; 문면은 replaces_no와 split_node_by_chunks 두 문을 안내한다."""
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        concept = stage.number_of("찬 컨셉", CONCEPT)
        target = stage.number_of("구조 0", STRUCTURE, concept, body=BODY)
        for index in range(1, SAME_STAGE_CHILDREN_MAX):
            stage.number_of(f"구조 {index}", STRUCTURE, concept)
        scene = {"concept": concept, "target": target, "children": []}

        answer = stage.write.split_node_by_chunks(
            _payload(scene, successor_child_nos=[], sibling_child_nos=[])
        )

        fault = _one_fault(answer, REFUSAL_COMMIT_FIRST)
        assert fault["reason_tag"] == REASON_CHILDREN_AT_CAP
        assert fault["argument_name"] == "node_no"
        assert fault["node_no"] == concept
        assert fault["next_tool"] == "split_node_by_chunks"
        assert "requirements" not in fault
        assert len(fault["child_nos"]) == SAME_STAGE_CHILDREN_MAX
        described = {spec.name: spec.description for spec in default_catalog()}
        for tool in ("create_draft", "commit_draft"):
            assert "replaces_no" in described[tool]
        # 상한의 대처법은 그 경우의 문단이 fault와 함께 나른다.
        assert "next_tool (split_node_by_chunks" in fault["manual_text"]
        assert "replaces_no" in fault["manual_text"]
        assert "Commit first a sibling" not in fault["manual_text"]
    finally:
        stage.close()


def test_a_node_outside_the_work_stages_cannot_be_split(tmp_path: Path) -> None:
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        idea = stage.number_of("생각", "idea", body=BODY)
        scene = {"target": idea, "children": []}

        answer = stage.write.split_node_by_chunks(
            _payload(scene, successor_child_nos=[], sibling_child_nos=[])
        )

        fault = _one_fault(answer, REFUSAL_FIX_ARGUMENT)
        assert fault["argument_name"] == "node_no"
        assert fault["reason_tag"] == "not_work_stage"
        assert fault["actual"] == "idea"
        assert STRUCTURE in fault["expected"]
    finally:
        stage.close()


def test_a_split_node_can_then_be_built_under(tmp_path: Path) -> None:
    """분할 뒤 N1·N2 아래에 바로 다음 층을 쓸 수 있다."""
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        scene = _scene(stage)
        answer = stage.write.split_node_by_chunks(_payload(scene))
        assert answer["ok"], answer
        sibling = answer["result"]["sibling_no"]

        under = stage.draft("형제 아래 동작", BEHAVIOUR, sibling)

        assert under["ok"], under
        # 옮겨 온 자식 아래로도 이어 쓸 수 있다 — 자식의 사슬은 그대로다.
        deeper = stage.draft("옮긴 동작의 구현", IMPLEMENTATION, scene["children"][3])
        assert deeper["ok"], deeper
    finally:
        stage.close()
