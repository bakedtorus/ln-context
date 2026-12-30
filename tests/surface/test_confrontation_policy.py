"""초안 대면 정책 — 층 읽기, 유사도 칸의 문턱과 상한, 깨진 파일의 거절."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

import pytest
from surface_stage import CONCEPT, STRUCTURE, SurfaceStage, index_nos

from lncontext.interface_text import ORIGIN_VECTOR_BELOW_THRESHOLD, text
from lncontextservice.confrontation_policy import POLICY_FILE_NAME, ConfrontationPolicy
from lnsettings.layered_policy import LayeredPolicyError

WORDS = "등대지기 조수 기록 장부 밀물 썰물"


def _write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


# ------------------------------------------------------------------ 층 읽기


def test_the_code_default_is_floor_0_7_and_cap_10(tmp_path: Path) -> None:
    policy = ConfrontationPolicy.beside(str(tmp_path / "vault.sqlite3"))
    assert (policy.similarity_floor, policy.similarity_cap) == (0.7, 10)
    breadth = policy.breadth()
    assert breadth.cap_count() == 10 and breadth.clears(0.7) and not breadth.clears(0.69)


def test_the_global_and_local_layers_cover_key_by_key(tmp_path: Path) -> None:
    database = tmp_path / "store" / "vault.sqlite3"
    global_file = tmp_path / "home" / POLICY_FILE_NAME
    _write(global_file, json.dumps({"similarity_floor": 0.5, "similarity_cap": 20}))
    _write(database.parent / POLICY_FILE_NAME, json.dumps({"similarity_cap": 3}))
    policy = ConfrontationPolicy.beside(str(database), global_file)
    assert (policy.similarity_floor, policy.similarity_cap) == (0.5, 3)
    assert dict(policy.sources) == {"similarity_floor": "global", "similarity_cap": "local"}


@pytest.mark.parametrize("content, reason", [
    (json.dumps({"similarity_floor": 2}), "similarity_floor"),
    (json.dumps({"similarity_cap": 0}), "similarity_cap"),
    (json.dumps({"similarity_cap": True}), "similarity_cap"),
    (json.dumps({"breadth": 1}), "unknown fields"),
    ("x" * 5000, "byte limit"),
    ("not json", "unreadable"),
])
def test_a_broken_layer_is_refused_with_its_layer_and_path(tmp_path: Path, content: str, reason: str) -> None:
    database = tmp_path / "vault.sqlite3"
    _write(database.parent / POLICY_FILE_NAME, content)
    with pytest.raises(LayeredPolicyError) as broken:
        ConfrontationPolicy.beside(str(database))
    assert broken.value.layer == "local" and broken.value.path == (database.parent / POLICY_FILE_NAME).resolve()
    assert reason in str(broken.value)


# ------------------------------------------------------------------ 유사도 칸의 폭


def _stage(tmp_path: Path, policy: Dict[str, Any]) -> SurfaceStage:
    database = tmp_path / "vault.sqlite3"
    _write(database.parent / POLICY_FILE_NAME, json.dumps(policy))
    return SurfaceStage(str(database), confrontation_floor=None)


def _plant_alike(stage: SurfaceStage, count: int) -> List[int]:
    """같은 낱말의 node 여럿 — 기본 세대 아래에 심고, 초안은 둘째 세대에서 연다(:func:`_draft`).

    같은 부모의 형제는 옆 칸에 서므로 유사도 칸을 재려면 다른 세대에서 초안을 연다. 한 부모 아래 같은 stage 자식은
    여덟까지라 그 뒤는 structure로 단다.
    """
    planted: List[int] = []
    for index in range(count):
        if index < 8:
            planted.append(stage.number_of(f"{WORDS} {index}", CONCEPT))
        else:
            planted.append(stage.number_of(f"{WORDS} {index}", STRUCTURE, planted[index % 8]))
    return planted


def _draft(stage: SurfaceStage, summary: str) -> Dict[str, Any]:
    return stage.draft(summary, CONCEPT, stage.other_generation(), body=WORDS)


def _report(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert answer["ok"], answer
    return answer["result"]["similarity_report"]


def test_the_similar_cell_holds_at_most_the_cap_and_nothing_below_the_floor(tmp_path: Path) -> None:
    stage = _stage(tmp_path, {"similarity_floor": 0.5})
    try:
        _plant_alike(stage, 20)
        report = _report(_draft(stage, f"{WORDS} 새"))
        similar = index_nos(report.get("similar_nos", []))
        assert 0 < len(similar) <= 10
        hits = report.get("similar_nodes", []) + [row for group in report.get("nodes_by_parent", [])
                                                   for row in group["members"]]
        assert all(hit.get("origin_tag") != ORIGIN_VECTOR_BELOW_THRESHOLD for hit in hits)
    finally:
        stage.close()


def test_only_the_hits_above_the_floor_stand_when_they_are_few(tmp_path: Path) -> None:
    stage = _stage(tmp_path, {"similarity_floor": 0.5})
    try:
        alike = _plant_alike(stage, 3)
        for index in range(6):
            stage.number_of(f"전혀 다른 주제 {index}", STRUCTURE, alike[0])
        report = _report(_draft(stage, f"{WORDS} 새"))
        assert sorted(index_nos(report.get("similar_nos", []))) == sorted(alike)
    finally:
        stage.close()


def test_a_changed_file_reaches_the_next_confrontation_without_a_restart(tmp_path: Path) -> None:
    stage = _stage(tmp_path, {"similarity_floor": 0.5})
    try:
        _plant_alike(stage, 12)
        first = _report(_draft(stage, f"{WORDS} 새"))
        assert len(index_nos(first["similar_nos"])) == 10
        _write(tmp_path / POLICY_FILE_NAME, json.dumps({"similarity_floor": 0.5, "similarity_cap": 2}))
        second = _report(_draft(stage, f"{WORDS} 둘"))
        assert len(index_nos(second["similar_nos"])) == 2
    finally:
        stage.close()


# ------------------------------------------------------------------ 깨진 파일


def _refusal(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert answer["ok"] is False, answer
    (fault,) = answer["rejection"]["faults"]
    return fault


def test_a_broken_file_refuses_the_draft_before_any_number_is_issued(tmp_path: Path) -> None:
    stage = _stage(tmp_path, {"similarity_floor": -1})
    try:
        before = stage.draft("앞 초안", CONCEPT)["result"]["draft_no"]
        _write(tmp_path / POLICY_FILE_NAME, json.dumps({"similarity_floor": 2}))
        fault = _refusal(stage.draft("거절될 초안", CONCEPT))
        assert fault["code"] == "NOT_RECOVERABLE" and fault["reason_tag"] == "policy_unreadable"
        assert "local" in fault["detail"] and str((tmp_path / POLICY_FILE_NAME).resolve()) in fault["detail"]
        assert fault["manual_text"].startswith(text("refusal_case.policy_unreadable").split(":")[0])
        _write(tmp_path / POLICY_FILE_NAME, json.dumps({"similarity_floor": -1}))
        after = stage.draft("뒤 초안", CONCEPT)["result"]["draft_no"]
        assert after == before + 1  # 거절된 초안은 번호를 받지 않았다.
    finally:
        stage.close()


def test_a_broken_file_refuses_a_commit_and_the_draft_stays_open(tmp_path: Path) -> None:
    stage = _stage(tmp_path, {"similarity_floor": -1})
    try:
        opened = stage.draft("확정할 초안", CONCEPT)["result"]
        payload = {"draft_no": opened["draft_no"], "parent_no": stage.generation()}
        _write(tmp_path / POLICY_FILE_NAME, "not json")
        fault = _refusal(stage.write.commit_draft(payload))
        assert fault["reason_tag"] == "policy_unreadable"
        _write(tmp_path / POLICY_FILE_NAME, json.dumps({"similarity_floor": -1}))
        committed = stage.write.commit_draft(payload)
        assert committed["ok"], committed
        assert committed["result"]["node_no"] == opened["draft_no"]
    finally:
        stage.close()


def test_the_drift_reconfrontation_uses_the_same_breadth(tmp_path: Path) -> None:
    stage = _stage(tmp_path, {"similarity_floor": -1, "similarity_cap": 2})
    try:
        # 표류의 재대면은 일반 확정 문의 일이다 — concept 의 확정은 그 전용 문이 지고 대면 평가를 하지 않으므로
        # structure 끼리 잰다. 같은 부모 아래 같은 stage 는 여덟까지다.
        home = stage.number_of("표류의 자리", CONCEPT)
        for index in range(8):
            stage.number_of(f"{WORDS} {index}", STRUCTURE, home)
        elsewhere = stage.number_of("다른 자리", CONCEPT, stage.other_generation())
        opened = stage.draft("표류할 초안", STRUCTURE, elsewhere, body=WORDS)["result"]
        payload = {"draft_no": opened["draft_no"], "parent_no": elsewhere,
                   "summary_text": "표류할 초안", "body_text": "완전히 다른 글 바다 등대 기록 장부 갈아엎음 새판",
                   "stage_name": STRUCTURE}
        fault = _refusal(stage.write.modify_and_commit_draft(payload))
        assert fault["code"] == "RETRY_SAME"
        # 부모 칸은 상한에 세지 않는다 — 초안의 부모(elsewhere)를 빼고 센다.
        assert 0 < len([one for one in index_nos(fault["similar_nodes"]) if one != elsewhere]) <= 2
    finally:
        stage.close()
