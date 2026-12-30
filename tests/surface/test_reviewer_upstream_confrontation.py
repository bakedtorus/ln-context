"""리뷰어 초안의 한 걸음 상류와 decision 적합 답.

reflection 초안의 대면이 리뷰 대상(부모)의 부모 축을 본문으로, 그 축이 직접 인용한 설계를 요지 줄로 싣고,
그 가운데 첫 작업 stage(기본 사슬의 concept) 번호를 decision_fit_nos로 싣는다. 확정은 그 번호마다
decision_fit_by_no(fits·departs)를 받는다. 답 누락·실리지 않은 번호·verdict의 departs를 거절하는 방어 시험은
거절 뒤 같은 초안이 바른 인자로 확정되는 데까지 이어진다.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Iterator

import pytest
from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    IMPLEMENTATION,
    INTEGRATION,
    REFLECTION,
    STRUCTURE,
    SurfaceStage,
    nos,
)

_NUMBER = re.compile(r"^(\d+)")


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "vault.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _chain(stage: SurfaceStage) -> Dict[str, int]:
    concept = stage.number_of("상류 결정", CONCEPT, body="상류 결정의 본문")
    other = stage.number_of("곁의 결정", CONCEPT, body="곁의 결정의 본문")
    far = stage.number_of("곁의 결정이 기대는 결정", CONCEPT, body="먼 결정의 본문")
    stage.number_of("곁 결정 아래 설계", STRUCTURE, other, body="곁 설계의 본문", cited=[far])
    structure = stage.number_of("상류 구조", STRUCTURE, concept, body="상류 구조의 본문")
    behaviour = stage.number_of("상류 동작", BEHAVIOUR, structure, body="상류 동작의 본문", cited=[other])
    implementation = stage.number_of("상류 구현", IMPLEMENTATION, behaviour)
    integration = stage.number_of("상류 시험", INTEGRATION, implementation)
    # 심을 때 건넨 본문은 잊고, 처음 읽는 리뷰어의 컨텍스트로 연다.
    stage.new_reading_context()
    return {"concept": concept, "other": other, "far": far, "structure": structure, "behaviour": behaviour,
            "implementation": implementation, "integration": integration}


def _report(opened: Dict[str, Any]) -> Dict[str, Any]:
    assert opened["ok"], opened
    report = opened["result"]["similarity_report"]
    assert isinstance(report, dict)
    return report


def _rows(report: Dict[str, Any]) -> Dict[int, Dict[str, Any]]:
    return {int(_NUMBER.match(str(row["node_no"])).group(1)): row  # type: ignore[union-attr]
            for row in report.get("upstream_nodes", [])}


def test_a_reflection_draft_carries_the_parent_axis_in_full_and_the_direct_citations_as_lines(
    stage: SurfaceStage,
) -> None:
    chain = _chain(stage)
    report = _report(stage.draft("상류 리뷰", REFLECTION, chain["integration"]))
    # 축(가까운 것부터) 다음 직접 인용 — 인용된 결정의 아래 설계와 그 설계의 인용은 오지 않는다(한 걸음).
    assert nos(report["upstream_nos"]) == [chain["behaviour"], chain["structure"], chain["concept"], chain["other"]]
    rows = _rows(report)
    assert rows[chain["concept"]]["body_text"] == "상류 결정의 본문"
    assert rows[chain["behaviour"]]["body_text"] == "상류 동작의 본문"
    assert "body_text" not in rows[chain["other"]] and rows[chain["other"]]["summary_text"] == "곁의 결정"
    assert sorted(nos(report["decision_fit_nos"])) == sorted([chain["concept"], chain["other"]])
    assert chain["far"] not in nos(report["upstream_nos"])


def test_an_axis_body_already_sent_goes_to_already_shown_nos(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    first = stage.draft("첫 리뷰", REFLECTION, chain["integration"])
    assert first["ok"], first
    second = _report(stage.draft("둘째 리뷰", REFLECTION, chain["integration"]))
    rows = _rows(second)
    assert chain["concept"] not in rows and chain["behaviour"] not in rows
    assert {chain["concept"], chain["behaviour"]} <= set(nos(second["already_shown_nos"]))
    # 위치와 답할 집합은 접혀도 그대로다.
    assert chain["concept"] in nos(second["upstream_nos"])
    assert chain["concept"] in nos(second["decision_fit_nos"])


def test_an_integration_draft_carries_no_upstream(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    report = _report(stage.draft("또 다른 시험", INTEGRATION, chain["implementation"]))
    assert "upstream_nos" not in report and "upstream_nodes" not in report and "decision_fit_nos" not in report


def _commit(stage: SurfaceStage, door: str, draft: Dict[str, Any], parent: int, **extra: Any) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"draft_no": draft["result"]["draft_no"], "parent_no": parent, **extra}
    if door in ("commit_draft", "modify_and_commit_draft"):
        # 열린 reflection 은 결정 관련도도 답한다 — 이 파일의 과녁은 적합 답이라 «결정 밖»으로 둔다.
        payload.setdefault("decision_relevance_tag", "outside_decision")
    answered: Dict[str, Any] = getattr(stage.assembly.write(), door)(payload)
    return answered


def test_a_missing_or_unshown_fit_answer_is_refused_and_the_same_draft_then_commits(stage: SurfaceStage) -> None:
    """방어 시험: 답 누락과 실리지 않은 번호는 거절되고, 쓴 것이 없으며, 같은 초안이 바른 답으로 선다."""
    chain = _chain(stage)
    draft = stage.draft("빠진 답의 리뷰", REFLECTION, chain["integration"])
    shown = sorted([chain["concept"], chain["other"]])

    missing = _commit(stage, "commit_draft", draft, chain["integration"],
                      decision_fit_by_no={str(chain["concept"]): "fits"})
    faults = {fault["reason_tag"]: fault for fault in missing["rejection"]["faults"] if "reason_tag" in fault}
    assert faults["decision_fit_unanswered"]["expected"] == [chain["other"]]
    assert faults["decision_fit_unanswered"]["argument_name"] == "decision_fit_by_no"

    unshown = _commit(stage, "commit_draft", draft, chain["integration"],
                      decision_fit_by_no={**{str(no): "fits" for no in shown}, str(chain["far"]): "fits"})
    unshown_faults = {fault.get("reason_tag"): fault for fault in unshown["rejection"]["faults"]}
    assert unshown_faults["decision_fit_unshown"]["actual"] == [chain["far"]]

    committed = _commit(stage, "commit_draft", draft, chain["integration"],
                        decision_fit_by_no={str(no): "fits" for no in shown})
    assert committed["ok"], committed


def test_a_verdict_with_departs_is_refused_and_the_review_commits_without_a_verdict(stage: SurfaceStage) -> None:
    """방어 시험: 벗어난다는 리뷰는 사슬을 닫지 못한다 — verdict 없이는 선다."""
    chain = _chain(stage)
    draft = stage.draft("벗어난 리뷰", REFLECTION, chain["integration"])
    answers = {str(chain["concept"]): "departs", str(chain["other"]): "fits"}

    verdict = _commit(stage, "commit_draft_as_verdict", draft, chain["integration"], decision_fit_by_no=answers)
    reasons = [fault.get("reason_tag") for fault in verdict["rejection"]["faults"]]
    assert reasons == ["decision_fit_departs"]
    assert verdict["rejection"]["faults"][0]["actual"] == [chain["concept"]]

    plain = _commit(stage, "commit_draft", draft, chain["integration"], decision_fit_by_no=answers)
    assert plain["ok"], plain


def test_upstream_numbers_need_no_relation_answer(stage: SurfaceStage) -> None:
    chain = _chain(stage)
    opened = stage.draft("관계 답 없는 리뷰", REFLECTION, chain["integration"])
    result = opened["result"]
    assert "relation_answer_nos" not in result  # 설계
    required = result["commit_calls"]["commit_draft"]["required_argument_names"]
    assert "decision_fit_by_no" in required
    committed = _commit(stage, "commit_draft", opened, chain["integration"],
                        decision_fit_by_no={str(chain["concept"]): "fits", str(chain["other"]): "fits"})
    assert committed["ok"], committed
