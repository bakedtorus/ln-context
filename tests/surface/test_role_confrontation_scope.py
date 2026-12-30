"""역할의 대면 stage — 지정 없는 검색과 초안 대면의 범위.

과녁: 범위와 역할이 scope 에 서고, stage 를 직접 지정한 검색과 번호로 읽기는 그대로 돌며, 결론 초안의 트리 안 대면과
초안의 위·옆 칸은 바뀌지 않는다. 선언하지 않은 세션은 전부를 본다.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
from surface_stage import CONCEPT, STOREHOUSE, STRUCTURE, SurfaceStage

from lncontext.interface_text import ROOT_NODE_NO

WORDS = "나비가 꽃을 옮긴다"


@pytest.fixture
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = SurfaceStage(str(tmp_path / "store.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _declare(stage: SurfaceStage, *names: str) -> None:
    assert stage.write.declare_roles({"role_names": list(names)})["ok"]


def _report(stage: SurfaceStage, stage_tag: str, parent_no: int) -> Dict[str, Any]:
    answer = stage.draft(WORDS, stage_tag, parent_no, body=f"{WORDS} 초안의 본문")
    assert answer["ok"], answer
    report: Dict[str, Any] = answer["result"]["similarity_report"]
    return report


def _shown(report: Dict[str, Any]) -> List[int]:
    rows = [row["node_no"] for key in ("similar_nodes", "unconfirmed_nodes") for row in report.get(key, ())]
    return sorted(rows)


def test_a_search_without_stages_looks_in_the_confronting_stages_and_says_so(stage: SurfaceStage) -> None:
    concept = stage.number_of(WORDS, CONCEPT, body=f"{WORDS} 결정의 본문")
    idea = stage.number_of(WORDS, STOREHOUSE, ROOT_NODE_NO, body=f"{WORDS} 구상의 본문")

    _declare(stage)
    everything = stage.read.retrieve_nodes({"query_text": WORDS})["result"]
    assert {concept, idea} <= set(everything["node_nos"]) and "scope" not in everything

    _declare(stage, "implementer")
    mine = stage.read.retrieve_nodes({"query_text": WORDS})["result"]
    assert concept in mine["node_nos"] and idea not in mine["node_nos"]
    assert mine["scope"]["role_names"] == ["implementer"]
    assert "idea" not in mine["scope"]["stage_names"] and "concept" in mine["scope"]["stage_names"]

    _declare(stage, "designer")
    designers = stage.read.retrieve_nodes({"query_text": WORDS})["result"]
    assert {concept, idea} <= set(designers["node_nos"])
    assert designers["scope"]["role_names"] == ["designer"]


def test_named_stages_and_numbers_are_read_whatever_the_role_is(stage: SurfaceStage) -> None:
    idea = stage.number_of(WORDS, STOREHOUSE, ROOT_NODE_NO, body=f"{WORDS} 구상의 본문")
    _declare(stage, "implementer")
    named = stage.read.retrieve_nodes({"query_text": WORDS, "stage_names": ["idea"]})["result"]
    assert named["node_nos"] == [idea]
    assert named["scope"] == {"stage_names": ["idea"]}
    assert stage.read.get_nodes({"node_nos": [idea]})["result"]["entries"][0]["kind_tag"] == "current"


def test_a_draft_s_similarity_search_stays_in_the_confronting_stages(stage: SurfaceStage) -> None:
    generation = stage.generation()
    idea = stage.number_of(WORDS, STOREHOUSE, ROOT_NODE_NO, body=f"{WORDS} 구상의 본문")
    other = stage.number_of(WORDS, CONCEPT, body=f"{WORDS} 다른 결정의 본문")

    every_role = _report(stage, CONCEPT, generation)
    assert idea in _shown(every_role) and every_role["scope"]["role_names"] == stage.role_names()

    # 재현의 면제로 설계자의 초안을 여는 대신, 설계자의 역할로 같은 초안을 연다.
    _declare(stage, "designer")
    designer = _report(stage, CONCEPT, generation)
    assert designer["scope"]["role_names"] == ["designer"]
    assert "idea" in designer["scope"]["stage_names"]

    _declare(stage, "implementer")
    implementer = stage.write.create_draft({
        "summary_text": WORDS, "body_text": f"{WORDS} 재현의 본문", "stage_name": CONCEPT, "parent_no": generation,
    })
    assert implementer["ok"] is False  # 범위는 쓰기를 열지 않는다
    assert other


def test_the_ancestors_and_siblings_of_a_draft_stand_whatever_the_confronting_stages_are(tmp_path: Path) -> None:
    """역할의 대면 stage 가 좁아도 위와 옆은 그 트리의 자리라 그대로 선다 — 좁히는 것은 유사도 칸뿐이다."""
    from dataclasses import replace

    from lncontext.body import product_stage_ids as ids
    from lncontext.body.product_stages import PRODUCT_DEFINITION
    from lncontext.body.role_table import RoleRecord

    narrow = RoleRecord("role_narrow0000", "narrow", (ids.STRUCTURE_ID,), (), ())
    stage = SurfaceStage(
        str(tmp_path / "narrow.sqlite3"),
        initial_definition=replace(PRODUCT_DEFINITION, roles=(*PRODUCT_DEFINITION.roles, narrow)),
    )
    try:
        concept = stage.number_of(WORDS, CONCEPT, body=f"{WORDS} 결정의 본문")
        sibling = stage.number_of(WORDS, STRUCTURE, concept, body=f"{WORDS} 형제의 본문")
        behaviour = stage.number_of(WORDS, "behaviour", sibling, body=f"{WORDS} 동작의 본문")
        _declare(stage, "narrow")
        report = _report(stage, STRUCTURE, concept)
        assert report["scope"] == {"stage_names": ["structure"], "role_names": ["narrow"]}
        assert any(str(one).startswith(str(sibling)) for one in report["sibling_nos"])
        listed = {row["node_no"] for row in report.get("listed_nodes", ())}
        assert concept in listed | {int("".join(c for c in str(one) if c.isdigit())) for one in report["already_shown_nos"]}
        assert behaviour not in _shown(report)
    finally:
        stage.close()


def test_a_conclusion_draft_keeps_its_comparison_inside_the_tree(stage: SurfaceStage) -> None:
    concept = stage.number_of("결정", CONCEPT)
    structure = stage.number_of("구조", STRUCTURE, concept)
    behaviour = stage.number_of("동작", "behaviour", structure)
    implementation = stage.number_of("구현", "implementation", behaviour)
    _declare(stage, "implementer")
    report = _report(stage, "integration", implementation)
    assert report["scope"] == {"under_no": implementation}
