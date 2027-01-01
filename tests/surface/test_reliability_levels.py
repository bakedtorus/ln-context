"""신뢰 수준이 node가 실리는 자리마다 선다 — 표면 e2e.

과녁:

- 수준이 선언된 stage의 node는 실리는 자리마다 ``reliability_level_tag`` 를 싣고,
  선언이 없는 stage는 그 칸이 없다. stage를 싣지 않던 자리는 ``stage_tag`` 도 싣는다.
- unconfirmed node는 ``adopted_by_nos`` 로 그것을 인용한 현행·안 물러난 concept
  (다층 포함)을 가리킨다 — 비면 칸이 없다.
- 인용 칸에서 unconfirmed node는 본문 없이 실리고 본문 예산을 쓰지 않는다.
- 검색과 초안 대면은 unconfirmed 히트를 ``unconfirmed_nodes`` 로 따로 싣고, 그
  번호에도 관계로 답할 수 있다.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
from concept_sentence import concept_verb_parts
from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    IMPLEMENTATION,
    INTEGRATION,
    STRUCTURE,
    SurfaceStage,
    changelog_rows,
    stage_settings,
)

from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontextservice.surface.compaction_mark import CompactionMark

IDEA = "idea"
PROBE = "probe"
UNCONFIRMED = "unconfirmed"
OBSERVED = "observed"

_UNCONFIRMED_KEYS = {
    "cited_no",
    "summary_text",
    "stage_tag",
    "reliability_level_tag",
    "adopted_by_nos",
}


# ------------------------------------------------------------------ 잔손


def _result(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert answer["ok"], answer
    result = answer["result"]
    assert isinstance(result, dict)
    return result


def _item(stage: SurfaceStage, node_no: int) -> Dict[str, Any]:
    result = _result(stage.read.get_nodes({"node_nos": [node_no]}))
    item = result["entries"][0]["item"]
    assert isinstance(item, dict)
    return item


def _cite(
    stage: SurfaceStage,
    summary: str,
    stage_tag: str,
    cited: List[int],
    parent: Any = None,
    body: Any = None,
) -> int:
    """*cited* 를 근거로 인용하며 하나를 세운다 — 인용 간선이 눕는다.

    related 답은 근거 인용이 아니므로 채택에 들지 않는다 — 인용은 ``cited_nos`` 로 한다.
    """
    return stage.number_of(summary, stage_tag, parent, body=body, cited=cited)


def _rows_by_no(rows: List[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    return {int(row["node_no"]): row for row in rows}


@pytest.fixture()
def wide_stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    """기본 사슬에 structure까지 observed로 선언한 도메인 — 작업 축 자리의 칸을 본다."""
    definition = replace(PRODUCT_DEFINITION, stages=tuple(
        replace(one, reliability=OBSERVED) if one.name == STRUCTURE else one for one in PRODUCT_DEFINITION.stages
    ))
    built = SurfaceStage(
        str(tmp_path / "vault.sqlite3"), initial_definition=definition
    )
    try:
        yield built
    finally:
        built.close()


# ------------------------------------------------------- 번호 조회와 확정판


def test_get_nodes_carries_the_level_and_the_adopting_concepts(
    stage: SurfaceStage,
) -> None:
    idea = stage.number_of("저장 계약 구상", IDEA, body="저장 계약 구상 본문")
    probe = stage.number_of("저장 지연 측정", PROBE, body="저장 지연 측정 본문")
    plain = stage.number_of("저장 계약 컨셉", CONCEPT)

    item = _item(stage, idea)
    assert item["stage_tag"] == IDEA
    assert item["reliability_level_tag"] == UNCONFIRMED
    # 아직 아무 concept도 인용하지 않았다 — 칸이 없다.
    assert "adopted_by_nos" not in item
    # get_nodes는 본문을 읽는 문이라 unconfirmed node도 본문을 싣는다.
    assert item["body_text"] == "저장 계약 구상 본문"

    observed = _item(stage, probe)
    assert observed["reliability_level_tag"] == OBSERVED
    assert "adopted_by_nos" not in observed

    undeclared = _item(stage, plain)
    assert "reliability_level_tag" not in undeclared
    assert "adopted_by_nos" not in undeclared


def test_adopted_by_counts_current_concepts_including_nested_ones(
    stage: SurfaceStage,
) -> None:
    idea = stage.number_of("저장 계약 구상", IDEA, body="저장 계약 구상 본문")
    outer = _cite(stage, "저장 계약 컨셉", CONCEPT, [idea])
    nested = _cite(stage, "저장 계약 하위 컨셉", CONCEPT, [idea], parent=outer)
    # concept이 아닌 stage의 인용은 확정판이 아니다. structure 초안의 대면은 창고 stage를 싣지
    # 않으므로 관계 답이 아니라 cited_nos로 인용한다.
    opened = stage.draft("저장 계약 구조", STRUCTURE, outer)
    assert opened["ok"], opened
    committed = stage.write.commit_draft(
        {"draft_no": opened["result"]["draft_no"], "parent_no": outer, "cited_nos": [idea]}
    )
    assert committed["ok"], committed

    assert _item(stage, idea)["adopted_by_nos"] == sorted([outer, nested])


def test_a_superseded_concept_is_not_an_adopting_version(
    stage: SurfaceStage,
) -> None:
    idea = stage.number_of("저장 계약 구상", IDEA, body="저장 계약 구상 본문")
    old = _cite(stage, "옛 저장 계약 컨셉", CONCEPT, [idea])
    verdict = stage.verdict_under(
        old, tags=(STRUCTURE, BEHAVIOUR, IMPLEMENTATION, INTEGRATION)
    )
    heir = _cite(stage, "새 저장 계약 컨셉", CONCEPT, [idea])
    assert _item(stage, idea)["adopted_by_nos"] == sorted([old, heir])

    retired = stage.supersede(old, heir, verdict)
    assert retired["ok"], retired
    assert _item(stage, idea)["adopted_by_nos"] == [heir]


# --------------------------------------------------------------- 인용 칸


def test_an_unconfirmed_citation_carries_no_body_and_spends_no_budget(
    tmp_path: Path,
) -> None:
    concept_body = "인용하는 컨셉 본문"
    other_body = "확정된 이웃 컨셉 본문"
    stage = SurfaceStage(
        str(tmp_path / "vault.sqlite3"),
        # 예산은 주인공 본문과 확정 인용 하나가 꼭 들어갈 만큼이다 — 미확인
        # 인용이 한 글자라도 쓰면 확정 인용이 잘린다.
        settings=stage_settings(
            quote_per_hit=4_000,
            quote_total=len(concept_body) + len(other_body),
        ),
    )
    try:
        idea = stage.number_of(
            "인용될 구상", IDEA, body="인용될 구상 본문 " * 40
        )
        other = stage.number_of("확정된 이웃 컨셉", CONCEPT, body=other_body)
        concept = _cite(
            stage, "인용하는 컨셉", CONCEPT, [idea, other], body=concept_body
        )

        item = _item(stage, concept)
        citations = {entry["cited_no"]: entry for entry in item["citations"]}
        unconfirmed = citations[idea]
        assert set(unconfirmed) == _UNCONFIRMED_KEYS
        assert unconfirmed["summary_text"] == "인용될 구상"
        assert unconfirmed["stage_tag"] == IDEA
        assert unconfirmed["reliability_level_tag"] == UNCONFIRMED
        assert unconfirmed["adopted_by_nos"] == [concept]

        confirmed = citations[other]
        assert confirmed["state_tag"] == "cited"
        assert confirmed["text"] == other_body
        assert confirmed["stage_tag"] == CONCEPT
        assert "reliability_level_tag" not in confirmed
    finally:
        stage.close()


def test_an_unconfirmed_citation_without_adopters_omits_the_field(
    stage: SurfaceStage,
) -> None:
    idea = stage.number_of("인용될 구상", IDEA, body="인용될 구상 본문")
    child = _cite(stage, "구상의 구상", IDEA, [idea], parent=idea)
    entry = _item(stage, child)["citations"][0]
    assert entry["cited_no"] == idea
    assert set(entry) == _UNCONFIRMED_KEYS - {"adopted_by_nos"}


# ------------------------------------------------------------------ 검색


def test_retrieve_nodes_lists_unconfirmed_hits_apart_without_body(
    tmp_path: Path,
) -> None:
    database = str(tmp_path / "vault.sqlite3")
    stage = SurfaceStage(database)
    try:
        _retrieve_split(stage, database)
    finally:
        stage.close()


def _retrieve_split(stage: SurfaceStage, database: str) -> None:
    idea = stage.number_of("색인 창 구상", IDEA, body="색인 창 구상 본문")
    concept = stage.number_of("색인 창 컨셉", CONCEPT, body="색인 창 컨셉 본문")
    probe = stage.number_of("색인 창 측정", PROBE, body="색인 창 측정 본문")
    # 세우는 동안의 대면이 채운 수명 장부를 비운다 — 이 검색이 출발선이다.
    CompactionMark.beside(database).stamp(9_999.0)

    result = _result(stage.read.retrieve_nodes({"query_text": "색인 창"}))
    similar = _rows_by_no(result.get("similar_nodes", []))
    apart = _rows_by_no(result.get("unconfirmed_nodes", []))
    assert idea in apart and idea not in similar
    assert concept in similar and probe in similar
    assert set(apart[idea]) <= {
        "node_no",
        "summary_text",
        "stage_tag",
        "reliability_level_tag",
        "adopted_by_nos",
        "current_parent_no",
    }
    assert apart[idea]["summary_text"] == "색인 창 구상"
    assert apart[idea]["reliability_level_tag"] == UNCONFIRMED
    assert similar[probe]["reliability_level_tag"] == OBSERVED
    assert "reliability_level_tag" not in similar[concept]
    # 번호 전량은 해상도와 무관하게 선다 — 순위는 검색의 것 그대로다.
    assert idea in result["node_nos"]


def test_an_idea_only_search_has_no_body_list(stage: SurfaceStage) -> None:
    first = stage.number_of("색인 창 구상 하나", IDEA)
    second = stage.number_of("색인 창 구상 둘", IDEA)

    result = _result(
        stage.read.retrieve_nodes(
            {"query_text": "색인 창 구상", "stage_names": [IDEA]}
        )
    )
    assert not result.get("similar_nodes")
    numbers = [row["node_no"] for row in result["unconfirmed_nodes"]]
    assert set(numbers) == {first, second}
    # 묶음은 검색 순위 그대로다.
    assert numbers == [n for n in result["node_nos"] if n in numbers]


def test_a_number_only_hit_carries_its_stage_and_level(
    tmp_path: Path,
) -> None:
    stage = SurfaceStage(
        str(tmp_path / "vault.sqlite3"),
        settings=stage_settings(quote_per_hit=40, quote_total=40),
    )
    try:
        for name in ("앞", "가운데", "뒤"):
            stage.number_of(f"색인 창 측정 {name}", PROBE, body="가" * 200)
        stage.new_reading_context()  # 심은 node 는 다른 컨텍스트가 쓴 것이다
        result = _result(stage.read.retrieve_nodes({"query_text": "색인 창 측정"}))
        beyond = [
            row
            for row in result["similar_nodes"]
            if row.get("body_state") == "beyond_budget"
        ]
        assert beyond, result
        for row in beyond:
            assert row["stage_tag"] == PROBE
            assert row["reliability_level_tag"] == OBSERVED
    finally:
        stage.close()


def test_card_members_carry_their_stage_and_level(tmp_path: Path) -> None:
    database = str(tmp_path / "vault.sqlite3")
    stage = SurfaceStage(
        database,
        settings=stage_settings(
            quote_per_hit=120, quote_total=120, card_total=1_000
        ),
    )
    try:
        parent = stage.number_of("측정 묶음", PROBE)
        for name in ("앞", "가운데", "뒤"):
            stage.number_of(f"측정 형제 {name}", PROBE, parent, body="가" * 300)
        CompactionMark.beside(database).stamp(9_999.0)
        result = _result(stage.read.retrieve_nodes({"query_text": "측정 형제"}))
        members = [
            member
            for card in result.get("nodes_by_parent", [])
            for member in card["members"]
        ]
        assert members, result
        for member in members:
            assert member["stage_tag"] == PROBE
            assert member["reliability_level_tag"] == OBSERVED
    finally:
        stage.close()


# ------------------------------------------------------------- 초안 대면


def test_create_draft_lists_unconfirmed_hits_apart_and_accepts_relations(
    stage: SurfaceStage,
) -> None:
    idea = stage.number_of("대면 창 구상", IDEA, body="대면 창 구상 본문")
    opened = stage.draft("대면 창 컨셉", CONCEPT, body="대면 창 컨셉 본문")
    report = _result(opened)["similarity_report"]
    apart = _rows_by_no(report.get("unconfirmed_nodes", []))
    assert idea in apart
    assert idea not in _rows_by_no(report.get("similar_nodes", []))
    assert "body_text" not in apart[idea]
    assert apart[idea]["reliability_level_tag"] == UNCONFIRMED

    # unconfirmed_nodes의 번호는 인용으로 잇는다 — 확정은 관계 답을 받지 않는다.
    # concept 의 초안은 그 전용 문으로 고쳐 확정한다.
    committed = stage.write.modify_and_commit_concept_draft(
        {
            "draft_no": _result(opened)["draft_no"],
            "subject_noun_nos": [stage.subject_noun()],
            **concept_verb_parts("대면 창 컨셉"),
            "reason_text": "대면 창 컨셉 본문",
            "source_text": "시험 결정",
            "parent_no": stage.generation(),
            "author_text": "시험",
            "cited_nos": [idea],
        }
    )
    concept = _result(committed)["node_no"]
    assert idea in _result(committed)["cited_nos"]
    assert "related_nos" not in _result(committed)
    assert _item(stage, idea)["adopted_by_nos"] == [concept]


def test_a_concept_that_only_answered_an_idea_related_does_not_adopt_it(
    stage: SurfaceStage,
) -> None:
    """related 답은 근거 인용이 아니다 — idea를 채택하는 것은 그것을 인용한 concept뿐이다."""
    idea = stage.number_of("관련만 받을 착상", IDEA, body="관련만 받을 착상의 본문")
    stage.number_of("관련만 받을 착상을 다룬 결정", CONCEPT, responses={idea: "related"})
    assert "adopted_by_nos" not in _item(stage, idea)


# ------------------------------------------------------ 그 밖의 자리들


def test_the_commit_answer_carries_the_level(stage: SurfaceStage) -> None:
    answer = stage.plant("커밋 응답 구상", IDEA)
    assert _result(answer)["reliability_level_tag"] == UNCONFIRMED
    concept = stage.plant("커밋 응답 컨셉", CONCEPT)
    assert "reliability_level_tag" not in _result(concept)


def test_subtree_rows_carry_the_level(stage: SurfaceStage) -> None:
    idea = stage.number_of("트리 구상", IDEA)
    concept = _cite(stage, "트리 컨셉", CONCEPT, [idea])
    rows = _rows_by_no(
        _result(stage.read.get_subtree({"subtree_root_no": 0}))["rows"]
    )
    assert rows[idea]["reliability_level_tag"] == UNCONFIRMED
    assert rows[idea]["adopted_by_nos"] == [concept]
    assert "reliability_level_tag" not in rows[concept]


def test_unresolved_leaf_rows_carry_the_level(wide_stage: SurfaceStage) -> None:
    concept = wide_stage.number_of("열린 잎 컨셉", CONCEPT)
    design = wide_stage.number_of("열린 잎 구조", STRUCTURE, concept)
    entries = _result(wide_stage.read.get_unresolved_leaves({}))["entries"]
    rows = _rows_by_no(entries)
    assert rows[design]["stage_tag"] == STRUCTURE
    assert rows[design]["reliability_level_tag"] == OBSERVED


def test_link_marks_carry_stage_and_level(stage: SurfaceStage) -> None:
    idea = stage.number_of("링크 구상", IDEA)
    concept = _cite(stage, "링크 컨셉", CONCEPT, [idea])
    result = _result(
        stage.read.get_links_around_nodes({"seed_nos": [idea], "radius_max": 1})
    )
    marks = _rows_by_no(result["marks"])
    assert marks[idea]["stage_tag"] == IDEA
    assert marks[idea]["reliability_level_tag"] == UNCONFIRMED
    assert marks[idea]["adopted_by_nos"] == [concept]
    assert marks[concept]["stage_tag"] == CONCEPT
    assert "reliability_level_tag" not in marks[concept]
    edge = next(
        edge for edge in result["edges"]
        if edge["from_no"] == concept and edge["to_no"] == idea
    )
    assert edge["to_mark"]["reliability_level_tag"] == UNCONFIRMED


def test_changelog_rows_and_revisions_carry_stage_and_level(
    stage: SurfaceStage,
) -> None:
    probe = stage.number_of("기간 측정", PROBE)
    rows = changelog_rows(_result(stage.read.get_changelog_during_period({})))
    row = next(row for row in rows if row["node_no"] == probe)
    assert row["stage_tag"] == PROBE
    assert row["reliability_level_tag"] == OBSERVED

    revision = _result(
        stage.read.get_node_revision({"node_no": probe, "revision_ordinal": 1})
    )
    assert revision["stage_tag"] == PROBE
    assert revision["reliability_level_tag"] == OBSERVED
