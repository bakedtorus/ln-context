"""The similarity search's position array ``similar_nos``.

Every hit of the similarity search stands in ``similar_nos`` once, in rank order, whichever field carries its content
(a body, an unconfirmed line, a card, or only a number already shown). A conclusion draft's tree confrontation has no
such array, and an empty one leaves the key out.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, List

import pytest
from surface_stage import (
    BEHAVIOUR,
    CONCEPT,
    GENERATION,
    IMPLEMENTATION,
    INTEGRATION,
    STOREHOUSE,
    STRUCTURE,
    SurfaceStage,
    index_nos,
    stage_settings,
)

from lncontext.body.confrontation_result import ConfrontationResult
from lncontextservice.surface.response_wire import confrontation_dict

TOPIC = "유사 순위 위치 열 가나다라"


def _open(path: str, **settings: Any) -> SurfaceStage:
    return SurfaceStage(path, settings=stage_settings(**settings))


def _report(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert answer["ok"], answer
    report = answer["result"]["similarity_report"]
    assert isinstance(report, dict)
    return report


def _nos(report: Dict[str, Any], key: str) -> List[int]:
    return [int(row["node_no"]) for row in report.get(key, [])]


def _is_subsequence(part: List[int], whole: List[int]) -> bool:
    walk = iter(whole)
    return all(any(one == other for other in walk) for one in part)


def _plant_behaviours(path: str) -> int:
    """Two trees whose behaviours share the topic's words; answers the structure a new draft goes under."""
    planted = _open(path)
    try:
        concept = planted.number_of(f"{TOPIC} 컨셉", CONCEPT)
        structure = planted.number_of(f"{TOPIC} 구조", STRUCTURE, concept)
        other_concept = planted.number_of(f"{TOPIC} 다른 컨셉", CONCEPT)
        other_structure = planted.number_of(f"{TOPIC} 다른 구조", STRUCTURE, other_concept)
        for i in range(3):
            behaviour = planted.number_of(f"{TOPIC} 동작 {i}", BEHAVIOUR, other_structure)
            planted.number_of(f"{TOPIC} 구현 {i}", IMPLEMENTATION, behaviour)
        return structure
    finally:
        planted.close()


@pytest.fixture
def planted(tmp_path: Path) -> Iterator[tuple[str, int]]:
    path = str(tmp_path / "similar.sqlite3")
    yield path, _plant_behaviours(path)


def test_a_behaviour_draft_lists_every_similarity_hit_in_rank_order(planted: tuple[str, int]) -> None:
    """First condition — with nothing folded, similar_nos is similar_nodes's numbers in the same order."""
    path, structure = planted
    stage = _open(path)
    try:
        report = _report(stage.draft(f"{TOPIC} 새 동작", BEHAVIOUR, structure))
    finally:
        stage.close()
    hits = _nos(report, "similar_nodes")
    assert hits and index_nos(report["similar_nos"]) == hits
    assert all(index[-1] == "o" for index in report["similar_nos"])


def test_a_node_shown_earlier_keeps_its_rank_in_similar_nos(planted: tuple[str, int]) -> None:
    """Second condition — a body handed over in this lifetime leaves similar_nodes for already_shown_nos, and keeps
    its place in similar_nos."""
    path, structure = planted
    stage = _open(path)
    try:
        first = _report(stage.draft(f"{TOPIC} 새 동작", BEHAVIOUR, structure))
        second = _report(stage.draft(f"{TOPIC} 새 동작", BEHAVIOUR, structure))
    finally:
        stage.close()
    ranked = index_nos(first["similar_nos"])
    shown = _nos(first, "similar_nodes")[0]
    assert shown not in _nos(second, "similar_nodes")
    assert shown in index_nos(second["already_shown_nos"])
    assert index_nos(second["similar_nos"]) == ranked


def test_a_concept_draft_lists_unconfirmed_lines_and_card_members_in_similar_nos(tmp_path: Path) -> None:
    """Third condition — idea lines and card members stand in similar_nos; similar_nodes and unconfirmed_nodes are
    subsequences of it."""
    path = str(tmp_path / "concept.sqlite3")
    planted = _open(path)
    try:
        idea = planted.number_of(f"{TOPIC} 아이디어", STOREHOUSE, 0)
        # Another generation's concepts: the draft's own siblings are positions, not similarity hits.
        home = planted.number_of("이 세대", GENERATION, 0)
        other = planted.number_of("다른 세대", GENERATION, 0)
        for i in range(6):
            planted.number_of(f"{TOPIC} 결정 {i}", CONCEPT, other, body=f"{TOPIC} 결정 {i}의 본문 " + "길게 " * 80)
    finally:
        planted.close()
    stage = _open(path, quote_total=600, card_total=4_000)
    try:
        report = _report(stage.draft("정한다", CONCEPT, home, body=f"{TOPIC} 새 결정의 본문"))
    finally:
        stage.close()
    ranked = index_nos(report["similar_nos"])
    carded = [int(member["node_no"]) for card in report.get("nodes_by_parent", []) for member in card["members"]]
    assert idea in ranked and idea in _nos(report, "unconfirmed_nodes")
    assert carded and set(carded) <= set(ranked)
    assert _is_subsequence(_nos(report, "similar_nodes"), ranked)
    assert _is_subsequence(_nos(report, "unconfirmed_nodes"), ranked)
    assert len(ranked) == len(set(ranked))


def test_an_idea_draft_carries_similar_nos_and_an_integration_draft_does_not(planted: tuple[str, int]) -> None:
    """Fourth and fifth conditions."""
    path, structure = planted
    stage = _open(path)
    try:
        stage.number_of(f"{TOPIC} 아이디어", STOREHOUSE, 0)
        idea = _report(stage.draft(f"{TOPIC} 새 아이디어", STOREHOUSE, 0))
        behaviour = stage.number_of(f"{TOPIC} 동작 새", BEHAVIOUR, structure)
        implementation = stage.number_of(f"{TOPIC} 구현 새", IMPLEMENTATION, behaviour)
        integration = _report(stage.draft(f"{TOPIC} 시험", INTEGRATION, implementation))
    finally:
        stage.close()
    assert index_nos(idea["similar_nos"])
    assert "similar_nos" not in integration


def test_a_result_without_hits_has_no_similar_nos() -> None:
    """Sixth condition — the wire leaves an empty array out."""
    payload = confrontation_dict(ConfrontationResult(hits=(), above_threshold=0), {}, levels={})
    assert "similar_nos" not in payload


def test_the_description_and_the_manual_name_similar_nos() -> None:
    """Seventh condition (the catalogue, cap and injected-domain tests run as they are)."""
    from lncontext.interface_text import _TOOL_CREATE_DRAFT as description

    assert "similar_nos            a sequence of node indexes, in rank order" in description
    assert "The matched set is similar_nos +" in description


def test_the_response_debug_line_counts_similar_nos(planted: tuple[str, int], caplog: pytest.LogCaptureFixture) -> None:
    """The confrontation response's debug line carries the similar_nos count; a result with no
    hit says 0."""
    import logging

    path, structure = planted
    stage = _open(path)
    try:
        with caplog.at_level(logging.DEBUG, logger="lncontextservice.surface.response_wire"):
            report = _report(stage.draft(f"{TOPIC} 새 동작", BEHAVIOUR, structure))
    finally:
        stage.close()
    lines = [record.getMessage() for record in caplog.records if record.getMessage().startswith("confrontation response")]
    assert lines and f"similar_nos {len(report['similar_nos'])}," in lines[-1]
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger="lncontextservice.surface.response_wire"):
        confrontation_dict(ConfrontationResult(hits=(), above_threshold=0), {}, levels={})
    assert any("similar_nos 0," in record.getMessage() for record in caplog.records)
