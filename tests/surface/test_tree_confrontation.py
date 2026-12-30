"""결론 stage의 초안 대면은 트리 안으로 닫힌다.

integration·reflection 초안의 similarity_report는 부모의 현행 자식만 본문 없이
싣고, 그 밖의 stage는 지금처럼 유사도로 대면한다. 실 조립(표면·큐·대면)으로 잰다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

import pytest
from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    IMPLEMENTATION,
    INTEGRATION,
    REFLECTION,
    STRUCTURE,
    SurfaceStage,
    index_nos,
    stage_settings,
)

from lncontext.body.confrontation_result import ConfrontationResult
from lncontext.body.product_stages import product_process_definition
from lncontext.body.stage_work import StageWork
from lncontext.body.staged_confrontation import StagedConfrontation
from lncontext.interface_text import ORIGIN_SIBLING, REFUSAL_RETRY_SAME


@pytest.fixture()
def carded(tmp_path: Path) -> Iterator[SurfaceStage]:
    """카드 층이 켜진 무대 — 제품 기본처럼 카드 예산이 있다."""
    built = SurfaceStage(
        str(tmp_path / "carded.sqlite3"), settings=stage_settings(card_total=2_000)
    )
    try:
        yield built
    finally:
        built.close()


def _implementation(stage: SurfaceStage, prefix: str) -> int:
    concept = stage.number_of(f"{prefix} 컨셉", CONCEPT)
    rungs = stage.ladder(
        concept, (STRUCTURE, BEHAVIOUR, IMPLEMENTATION), prefix=prefix
    )
    return rungs[-1]


def _report(opened: Dict[str, Any]) -> Dict[str, Any]:
    assert opened["ok"], opened
    report = opened["result"]["similarity_report"]
    assert isinstance(report, dict)
    return report


def test_the_conclusion_stages_are_integration_and_reflection() -> None:
    work = StageWork(product_process_definition())
    names = [product_process_definition().name_of(tag) for tag in work.conclusion_stages()]
    # 증명과, chain 마다의 닫음이다.
    assert names == [INTEGRATION, "idea_reflection", "probe_reflection", "potential_problem_reflection", REFLECTION,
                     "noun_reflection"]


def test_a_reflection_draft_meets_only_the_reflections_under_its_integration(
    carded: SurfaceStage,
) -> None:
    implementation = _implementation(carded, "트리")
    integration = carded.number_of("트리 시험", INTEGRATION, implementation)
    first = carded.number_of("첫 리뷰", REFLECTION, integration)
    second = carded.number_of("둘째 리뷰", REFLECTION, integration)
    # 같은 낱말의 리뷰가 다른 사슬에 있어도 대면에 오지 않는다.
    elsewhere = carded.number_of("남의 시험", INTEGRATION, implementation)
    carded.number_of("첫 리뷰", REFLECTION, elsewhere)

    report = _report(carded.draft("셋째 리뷰", REFLECTION, integration))

    assert report["scope"] == {"under_no": integration}
    assert report["population"] == 2
    assert report["is_everything_flag"] is True
    assert report["above_threshold_count"] == 0
    assert "similar_nodes" not in report
    cards = report["nodes_by_parent"]
    assert len(cards) == 1
    assert cards[0]["parent_no"] == f"{integration}o"  # a node index
    assert [member["node_no"] for member in cards[0]["members"]] == [first, second]
    notices = {one["kind_tag"]: one for one in report["notices"]}
    # 사슬은 node 인덱스 시퀀스다 — 열린 부모는 o를 단다.
    assert notices["parent_chain"]["parent_chain"][-1] == f"{integration}o"


def test_without_cards_the_siblings_stand_as_rows_without_bodies(
    stage: SurfaceStage,
) -> None:
    implementation = _implementation(stage, "줄")
    integration = stage.number_of("줄 시험", INTEGRATION, implementation)

    report = _report(stage.draft("줄 시험 둘", INTEGRATION, implementation))

    rows = report["similar_nodes"]
    assert [row["node_no"] for row in rows] == [integration]
    assert rows[0]["origin_tag"] == ORIGIN_SIBLING
    assert "body_text" not in rows[0]


def test_a_withdrawn_sibling_is_not_met(stage: SurfaceStage) -> None:
    implementation = _implementation(stage, "물림")
    old = stage.number_of("옛 시험", INTEGRATION, implementation)
    reason = stage.number_of("옛 시험 리뷰", REFLECTION, old)
    heir = stage.number_of("새 시험", INTEGRATION, implementation)
    retired = stage.supersede(old, heir, reason)
    assert retired["ok"], retired

    report = _report(stage.draft("또 다른 시험", INTEGRATION, implementation))

    met: List[int] = [row["node_no"] for row in report.get("similar_nodes", [])]
    assert old not in met
    assert met == [heir]
    assert report["population"] == 1


def test_a_first_conclusion_meets_an_empty_tree(stage: SurfaceStage) -> None:
    implementation = _implementation(stage, "빈")
    integration = stage.number_of("빈 시험", INTEGRATION, implementation)

    report = _report(stage.draft("첫 리뷰", REFLECTION, integration))

    assert report["population"] == 0
    assert report["is_everything_flag"] is True
    assert "similar_nodes" not in report
    assert "nodes_by_parent" not in report


def test_a_design_draft_still_meets_the_similarity_search(
    stage: SurfaceStage,
) -> None:
    """초안은 여전히 유사도 검색을 지난다 — 다만 계층 대면이라 자기 stage부터
    결론 앞까지로 좁혀 찾고, 같은 부모의 형제는 유사도가 아니라 형제 칸에 선다."""
    concept = stage.number_of("유사 컨셉", CONCEPT)
    other = stage.number_of("다른 유사 컨셉", CONCEPT)
    sibling = stage.number_of("곁의 유사 설계", STRUCTURE, concept)
    design = stage.number_of("유사 설계", STRUCTURE, other)
    stage.new_reading_context()  # 심은 node 는 다른 컨텍스트가 쓴 것이다

    report = _report(stage.draft("유사 설계 둘", STRUCTURE, concept))

    assert report["scope"]["stage_names"] == ["structure", "behaviour", "implementation"]
    met = [row["node_no"] for row in report.get("similar_nodes", [])]
    assert design in met
    assert all(row["origin_tag"] != ORIGIN_SIBLING for row in report["similar_nodes"])
    assert index_nos(report["sibling_nos"]) == [sibling]


def test_a_conclusion_drift_is_met_again_inside_the_tree(
    stage: SurfaceStage,
) -> None:
    implementation = _implementation(stage, "표류")
    sibling = stage.number_of("표류 형제 시험", INTEGRATION, implementation)
    opened = stage.draft(
        "표류 시험", INTEGRATION, implementation, body="가나다 라마바 사아자 차카타"
    )
    number = opened["result"]["draft_no"]

    refused = stage.write.modify_and_commit_draft(
        {
            "draft_no": number,
            "summary_text": "표류 시험",
            "body_text": "전혀 다른 글 완전히 딴판 새로운 내용 갈아엎음",
            "stage_name": INTEGRATION,
            "parent_no": implementation,
        }
    )

    assert not refused["ok"], refused
    fault = next(
        one for one in refused["rejection"]["faults"]
        if one["code"] == REFUSAL_RETRY_SAME
    )
    assert fault["scope"] == {"under_no": implementation}
    assert fault["similar_nodes"] == [f"{sibling}o"]


class _Recording:
    def __init__(self, name: str) -> None:
        self.name = name
        self.asked: List[str] = []

    def search(
        self, gist: str, body: str, stage_tag: str, parent_ref: Optional[int]
    ) -> ConfrontationResult:
        self.asked.append(stage_tag)
        return ConfrontationResult(hits=(), above_threshold=0)


def test_the_seam_routes_by_the_stage_being_written() -> None:
    similarity = _Recording("similarity")
    tree = _Recording("tree")
    staged = StagedConfrontation(similarity, tree, lambda: (INTEGRATION, REFLECTION))

    for tag in (CONCEPT, STRUCTURE, BEHAVIOUR, IMPLEMENTATION, INTEGRATION, REFLECTION):
        staged.search("요지", "본문", tag, 1)

    assert similarity.asked == [CONCEPT, STRUCTURE, BEHAVIOUR, IMPLEMENTATION]
    assert tree.asked == [INTEGRATION, REFLECTION]
