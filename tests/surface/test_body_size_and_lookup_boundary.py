"""본문 크기 표기와 조회 경계 안내의 wire 시험.

과녁 둘:

1. **미상은 0이 아니다** — ``body_chars_total`` 은 알려진 길이일 때만 서고,
   ``body_chars_shown`` 은 실제로 실린 글자 수라 안 실은 자리에서도 0이다. 실제
   빈 본문(0)·미상(키 없음)·알고 있는 양수 길이가 응답 내 접힘·수명 접힘·묶음
   예산 초과에서 서로 갈린다.
2. **안내한 경로가 실제로 닿는다** — 잘린 인용은 관계 조회로 전부 회수되고, 축어
   통과 수는 상한 뒤의 반환 수와 갈린다.
"""

from __future__ import annotations


from pathlib import Path
from typing import Any, Dict, List

from surface_stage import (
    CONCEPT,
    SurfaceStage,
    notices_of,
    one_notice,
    stage_settings,
)

from lncontext.body.companion_citation import CompanionCitation, FOLDED_DUPLICATE
from lncontext.body.item_companion import ItemCompanion
from lncontext.interface_text import (
    BODY_BEYOND_BUDGET,
    BODY_SHOWN_IN_THIS_RESPONSE,
    BODY_SHOWN_THIS_LIFETIME,
    BODY_WHOLE,
    CITATION_ALREADY_SHOWN,
    CITATION_BEYOND_BUDGET,
    EDGE_CITATION,
    NOTICE_CITATIONS_TRUNCATED,
    STOP_NODE_MAX_REACHED,
    TOOL_GET_LINKS_AROUND_NODES,
)
from lncontext.render.section_quotation import SectionQuotation
from lncontextservice.surface.response_wire import citation_dict, companion_dict
from lncontextservice.surface.surface_settings import (
    QUOTE_TOTAL_CHARS,
)
from lncontextservice.surface.tool_catalog import build_catalog, default_catalog


def _item(answer: Dict[str, Any], node_no: int) -> Dict[str, Any]:
    assert answer["ok"], answer
    for entry in answer["result"]["entries"]:
        if entry["node_no"] == node_no:
            return entry["item"]
    raise AssertionError(f"node {node_no} is not in the answer")


def _similar(answer: Dict[str, Any], node_no: int) -> Dict[str, Any]:
    assert answer["ok"], answer
    for hit in answer["result"].get("similar_nodes", ()):
        if hit["node_no"] == node_no:
            return hit
    raise AssertionError(f"node {node_no} is not a similar node")


# ------------------------------------------------------------ 값의 꼴 (seam)


def test_a_truly_empty_body_is_zero_and_an_unknown_length_is_absent() -> None:
    """실제 빈 본문은 0으로 서고, 모르는 길이는 키째 빠진다 — 한 값으로 안 섞인다."""
    empty = companion_dict(ItemCompanion.number_only(5, whole_chars=0, ordinal=2))
    unknown = companion_dict(ItemCompanion.number_only(5))
    known = companion_dict(ItemCompanion.number_only(5, whole_chars=417, ordinal=2))

    for answer in (empty, unknown, known):
        assert answer["node_no"] == 5
        assert answer["body_state"] == BODY_BEYOND_BUDGET
        assert answer["body_chars_shown"] == 0
        # 요지도 예산 밖이라 비어 있다 — 빈 본문이 아니라는 것은 상태가 말한다.
        assert "summary_text" not in answer
    assert empty["body_chars_total"] == 0
    assert "body_chars_total" not in unknown
    assert known["body_chars_total"] == 417
    assert empty["revision_ordinal"] == known["revision_ordinal"] == 2

    # 전문의 빈 본문은 여전히 길이 두 칸을 생략한다(설계 유지).
    whole_empty = companion_dict(
        ItemCompanion(5, "요지", SectionQuotation.quoted("", 0))
    )
    assert whole_empty["body_state"] == BODY_WHOLE
    assert "body_chars_total" not in whole_empty

    # 수명 접힘은 크기를 모른다 — 인용 줄에서도 0이 아니라 키가 없다.
    folded = citation_dict(
        CompanionCitation(9, 3, FOLDED_DUPLICATE,
                          SectionQuotation.shown_this_lifetime(3))
    )
    assert folded["body_state"] == BODY_SHOWN_THIS_LIFETIME
    assert folded["body_chars_shown"] == 0
    assert "body_chars_total" not in folded
    assert folded["cited_revision_ordinal"] == 3


# ------------------------------------------------------------ 묶음 예산 초과


def test_a_node_past_the_bundle_budget_keeps_its_length_and_revision(
    tmp_path: Path,
) -> None:
    """번호 조회의 묶음 예산을 넘은 node — 번호·사유·길이·판이 남고, 안내한
    직접 조회(적은 번호·판 조회)가 그 본문을 돌려준다."""
    first_body = "가" * 40
    second_body = "나" * 40
    stage = SurfaceStage(
        str(tmp_path / "vault.sqlite3"),
        settings=stage_settings(quote_per_hit=100, quote_total=40),
    )
    try:
        first = stage.number_of("첫 컨셉", CONCEPT, body=first_body)
        second = stage.number_of("둘째 컨셉", CONCEPT, body=second_body)

        answer = stage.read.get_nodes({"node_nos": [first, second]})
        assert _item(answer, first)["body_text"] == first_body
        starved = _item(answer, second)
        assert starved["body_state"] == BODY_BEYOND_BUDGET
        assert starved["body_chars_shown"] == 0
        assert starved["body_chars_total"] == len(second_body)
        assert starved["revision_ordinal"] == 1
        assert "body_text" not in starved
        assert "summary_text" not in starved

        alone = _item(stage.read.get_nodes({"node_nos": [second]}), second)
        assert alone["body_text"] == second_body
        revision = stage.read.get_node_revision(
            {"node_no": second, "revision_ordinal": starved["revision_ordinal"]}
        )
        assert revision["ok"], revision
        assert revision["result"]["body_text"] == second_body
    finally:
        stage.close()


def test_a_citation_past_the_budget_has_an_unknown_length(
    tmp_path: Path,
) -> None:
    """예산이 인용 대상을 읽기 전에 다했다 — 길이를 채우러 저장소를 읽지 않는다."""
    stage = SurfaceStage(
        str(tmp_path / "vault.sqlite3"),
        settings=stage_settings(quote_per_hit=100, quote_total=10),
    )
    try:
        target = stage.number_of("인용될 컨셉", CONCEPT, body="다" * 20)
        citer = stage.number_of(
            "인용할 컨셉", CONCEPT, body="라" * 10, cited=[target]
        )
        item = _item(stage.read.get_nodes({"node_nos": [citer]}), citer)
        (cited,) = item["citations"]
        assert cited["cited_no"] == target
        assert cited["state_tag"] == CITATION_BEYOND_BUDGET
        assert cited["body_state"] == BODY_BEYOND_BUDGET
        assert cited["body_chars_shown"] == 0
        assert "body_chars_total" not in cited
        assert cited["cited_revision_ordinal"] == 1
    finally:
        stage.close()


# ------------------------------------------------------------ 접힘 둘


def test_a_fold_inside_the_response_knows_the_length(stage: SurfaceStage) -> None:
    """같은 응답의 다른 자리에 이미 실린 판 — 크기와 판을 안다."""
    body = "마" * 25
    target = stage.number_of("인용될 컨셉", CONCEPT, body=body)
    citer = stage.number_of(
        "인용할 컨셉", CONCEPT, cited=[target]
    )
    answer = stage.read.get_nodes({"node_nos": [target, citer]})
    (cited,) = _item(answer, citer)["citations"]
    assert cited["state_tag"] == CITATION_ALREADY_SHOWN
    assert cited["body_state"] == BODY_SHOWN_IN_THIS_RESPONSE
    assert cited["body_chars_shown"] == 0
    assert cited["body_chars_total"] == len(body)
    assert cited["cited_revision_ordinal"] == 1


def test_a_lifetime_fold_leaves_the_length_unknown(tmp_path: Path) -> None:
    """이번 수명에 이미 건넨 판을 다른 node가 인용한다 — 크기는 미상으로 빠진다."""
    path = str(tmp_path / "vault.sqlite3")
    planting = SurfaceStage(path)
    try:
        target = planting.number_of(
            "태양전지 컨셉", CONCEPT, body="태양전지 효율 측정"
        )
        citer = planting.number_of(
            "달착륙 컨셉",
            CONCEPT,
            body="달착륙 계획 문서",
            cited=[target],
        )
    finally:
        planting.close()
    # 새 수명 — 심는 동안의 초안 대면이 적은 장부를 물려받지 않는다.
    stage = SurfaceStage(
        path,
        settings=stage_settings(
            quote_per_hit=100, quote_total=len("태양전지 효율 측정") + 2
        ),
    )
    try:
        # 시험 임베더의 코사인은 측정된 모델의 것이 아니라 후보 문턱을 연다.
        shown = stage.read.retrieve_nodes({"query_text": "태양전지 효율", "candidate_cosine_floor": -1})
        assert _similar(shown, target)["body_state"] == BODY_WHOLE

        again = stage.read.retrieve_nodes({"query_text": "달착륙 계획", "candidate_cosine_floor": -1})
        (cited,) = _similar(again, citer)["citations"]
        assert cited["cited_no"] == target
        assert cited["state_tag"] == CITATION_ALREADY_SHOWN
        assert cited["body_state"] == BODY_SHOWN_THIS_LIFETIME
        assert cited["body_chars_shown"] == 0
        assert "body_chars_total" not in cited
        assert cited["cited_revision_ordinal"] == 1
    finally:
        stage.close()


# ------------------------------------------------------------ 잘린 인용의 회수


def _recovered_citations(stage: SurfaceStage, notice: Dict[str, Any]) -> List[int]:
    """고지가 안내한 경로 그대로 — 관계 조회에서 그 from_no의 인용 간선."""
    assert notice["next_tool"] == TOOL_GET_LINKS_AROUND_NODES
    links = stage.read.get_links_around_nodes(
        {"seed_nos": [notice["from_no"]], "radius_max": 1}
    )
    assert links["ok"], links
    assert links["result"]["stop_reason_tag"] != STOP_NODE_MAX_REACHED
    return sorted(
        edge["to_no"]
        for edge in links["result"]["edges"]
        if edge["kind_tag"] == EDGE_CITATION
        and edge["from_no"] == notice["from_no"]
    )


def test_truncated_citations_are_recovered_through_the_links_door(
    tmp_path: Path,
) -> None:
    """인용 셋·cap 1 — 고지가 가리키는 관계 조회로 셋 전부를 회수해 읽는다."""
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"), citation_cap=1)
    try:
        targets = [
            stage.number_of(f"대상 컨셉 {name}", CONCEPT, body=f"{name} 본문")
            for name in ("하나", "둘", "셋")
        ]
        citer = stage.number_of(
            "인용할 컨셉",
            CONCEPT,
            cited=targets,
        )
        item = _item(stage.read.get_nodes({"node_nos": [citer]}), citer)
        assert len(item["citations"]) == 1
        notice = one_notice(item, NOTICE_CITATIONS_TRUNCATED)
        assert notice["citations_shown"] == 1
        assert notice["citations_total"] == 3
        assert notice["from_no"] == citer

        recovered = _recovered_citations(stage, notice)
        assert recovered == sorted(targets)
        bodies = stage.read.get_nodes({"node_nos": recovered})
        for target, name in zip(targets, ("하나", "둘", "셋")):
            assert _item(bodies, target)["body_text"] == f"{name} 본문"
    finally:
        stage.close()


def test_a_folded_duplicate_citation_still_leads_to_every_target(
    tmp_path: Path,
) -> None:
    """같은 대상이 이 응답에 이미 실려 인용이 접혔어도 경로는 전부를 회수한다."""
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"), citation_cap=1)
    try:
        targets = [
            stage.number_of(f"대상 컨셉 {name}", CONCEPT)
            for name in ("하나", "둘", "셋")
        ]
        citer = stage.number_of(
            "인용할 컨셉",
            CONCEPT,
            cited=targets,
        )
        # 인용 줄이 먼저 세우는 대상을 같은 묶음 앞에 둔다 — 그 인용이 접힌다.
        first_cited = _item(
            stage.read.get_nodes({"node_nos": [citer]}), citer
        )["citations"][0]["cited_no"]
        answer = stage.read.get_nodes({"node_nos": [first_cited, citer]})
        item = _item(answer, citer)
        (cited,) = item["citations"]
        assert cited["cited_no"] == first_cited
        assert cited["state_tag"] == CITATION_ALREADY_SHOWN
        notice = one_notice(item, NOTICE_CITATIONS_TRUNCATED)
        assert _recovered_citations(stage, notice) == sorted(targets)
    finally:
        stage.close()


def test_a_node_within_the_cap_carries_no_truncation_notice(
    tmp_path: Path,
) -> None:
    stage = SurfaceStage(str(tmp_path / "vault.sqlite3"), citation_cap=1)
    try:
        target = stage.number_of("대상 컨셉", CONCEPT)
        citer = stage.number_of(
            "인용할 컨셉", CONCEPT, cited=[target]
        )
        item = _item(stage.read.get_nodes({"node_nos": [citer]}), citer)
        assert notices_of(item, NOTICE_CITATIONS_TRUNCATED) == ()
    finally:
        stage.close()


# ------------------------------------------------------------ 축어 몫 걷기


def test_retrieve_and_a_draft_carry_no_verbatim_counts(stage: SurfaceStage) -> None:
    """축어 몫은 두 검색에서 걷혔다 — 축어 출처의 히트도, 축어 계수도 응답에 없다."""
    stage.number_of("희귀어휘 컨셉", CONCEPT)
    gone = {"verbatim_count", "verbatim_returned_count", "verbatim_ran_flag", "query_word_count"}
    result = stage.read.retrieve_nodes({"query_text": "희귀어휘", "candidate_cosine_floor": -1})["result"]
    assert not gone & set(result)
    assert all(hit.get("origin_tag") != "verbatim" for hit in result.get("similar_nodes", []))
    report = stage.draft("희귀어휘 컨셉 둘", CONCEPT)["result"]["similarity_report"]
    assert not gone & set(report)


# ------------------------------------------------------------ 예산의 유효값


def test_the_descriptions_carry_the_assembly_quote_budget(tmp_path: Path) -> None:
    """도구 설명은 값객체의 단독 기본값이 아니라 조립이 주입한 값을 말한다."""
    stage = SurfaceStage(
        str(tmp_path / "vault.sqlite3"),
        settings=stage_settings(quote_per_hit=1234, quote_total=5678),
    )
    try:
        catalog = {spec.name: spec for spec in build_catalog(stage.assembly)}
        for name in ("create_draft", "retrieve_nodes", "get_nodes"):
            described = catalog[name].description
            assert "at most 1234 characters each and 5678 characters" in (
                " ".join(described.split())
            ), name
    finally:
        stage.close()
    unopened = {spec.name: spec for spec in default_catalog()}
    flat = " ".join(unopened["get_nodes"].description.split())
    assert (
        f"at most the store's body limit in characters each and "
        f"{QUOTE_TOTAL_CHARS} characters"
    ) in flat
