"""계층 대면의 표면 — 실 조립으로 위치·내용·node 인덱스를 잰다.

설계~여덟째 · 설계~다섯째 · 설계 끝나는 조건 첫째~일곱째 · 설계~다섯째.

같은 낱말 가방을 나누는 node들을 심어, 유사도 검색이 만날 수 있는 것과 칸이 싣는 것을
가른다. tree 칸의 내용 줄은 카드 예산을 쓰므로 그 값을 세운 무대에서 잰다. 위 칸의 본문을 재는
시험은 심은 무대를 닫고 같은 저장소를 새로 연다 — 같은 수명에서는 심을 때 건넨 본문이 접혀
이미 보인 번호로 간다(그 경로는 따로 잰다).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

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

from lncontext.interface_text import CLOSE_BASIS_FOLLOWUP

TOPIC = "계층 대면 표면 가나다"
TREE_KEYS = ("sibling_nos", "open_reflection_nos", "listed_nodes")
OLD_KEYS = ("ancestor_nodes", "sibling_nodes", "open_reflection_nodes")


def _open(path: str, card_total: int = 4_000) -> SurfaceStage:
    return SurfaceStage(path, settings=stage_settings(card_total=card_total))


@pytest.fixture
def stage(tmp_path: Path) -> Iterator[SurfaceStage]:
    built = _open(str(tmp_path / "layered.sqlite3"))
    try:
        yield built
    finally:
        built.close()


def _tree(path: str, card_total: int = 4_000) -> Tuple[int, int, int]:
    """concept → structure → behaviour 한 줄을 심고 닫는다."""
    planted = _open(path, card_total)
    try:
        concept = planted.number_of(f"{TOPIC} 컨셉", CONCEPT)
        structure = planted.number_of(f"{TOPIC} 구조", STRUCTURE, concept)
        sibling = planted.number_of(f"{TOPIC} 형제 동작", BEHAVIOUR, structure)
        return concept, structure, sibling
    finally:
        planted.close()


def _report(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert answer["ok"], answer
    report = answer["result"]["similarity_report"]
    assert isinstance(report, dict)
    return report


def _nos(report: Dict[str, Any], key: str) -> List[int]:
    return [int(row["node_no"]) for row in report.get(key, [])]


def _listed(report: Dict[str, Any]) -> Dict[int, Dict[str, Any]]:
    return {int(row["node_no"]): row for row in report.get("listed_nodes", [])}


def _chain(report: Dict[str, Any]) -> List[str]:
    chain = next(one for one in report["notices"] if one["kind_tag"] == "parent_chain")
    indexes = chain["parent_chain"]
    assert isinstance(indexes, list)
    return indexes


# ------------------------------------------------------------------ 위치와 내용


def test_a_behaviour_draft_reads_its_chain_as_indexes_and_its_ancestor_bodies_as_rows(
    tmp_path: Path,
) -> None:
    """사슬은 루트부터 부모까지의 인덱스, 두 조상의 본문은 listed_nodes에."""
    path = str(tmp_path / "bodies.sqlite3")
    concept, structure, sibling = _tree(path)
    stage = _open(path)
    try:
        generation = stage.generation()
        report = _report(stage.draft(f"{TOPIC} 새 동작", BEHAVIOUR, structure))
    finally:
        stage.close()

    assert _chain(report) == ["0o", f"{generation}o", f"{concept}o", f"{structure}o"]
    rows = _listed(report)
    assert rows[structure].get("body_text") and rows[concept].get("body_text")
    assert "body_text" not in rows[sibling]
    assert index_nos(report["sibling_nos"]) == [sibling]
    assert not set(OLD_KEYS) & set(report)
    assert {concept, structure, sibling}.isdisjoint(_nos(report, "similar_nodes"))


def test_ancestors_shown_earlier_keep_their_place_in_the_chain(stage: SurfaceStage) -> None:
    """본문을 건넨 조상은 줄이 없고, 사슬과 already_shown_nos에 남는다."""
    concept = stage.number_of(f"{TOPIC} 컨셉", CONCEPT)
    structure = stage.number_of(f"{TOPIC} 구조", STRUCTURE, concept)
    # 형제를 심는 초안이 structure와 concept의 본문을 이 수명에 건넨다.
    stage.number_of(f"{TOPIC} 형제 동작", BEHAVIOUR, structure)

    report = _report(stage.draft(f"{TOPIC} 새 동작", BEHAVIOUR, structure))

    assert {concept, structure}.isdisjoint(_listed(report))
    assert {concept, structure} <= set(index_nos(report["already_shown_nos"]))
    assert index_nos(_chain(report))[-2:] == [concept, structure]


def test_sibling_nos_carries_every_same_stage_sibling_and_nothing_else(stage: SurfaceStage) -> None:
    """같은 stage 형제 전부를 번호 차례로, 다른 stage 자식(하위 concept)은 싣지 않는다."""
    concept = stage.number_of(f"{TOPIC} 컨셉", CONCEPT)
    first = stage.number_of(f"{TOPIC} 구조 하나", STRUCTURE, concept)
    nested = stage.number_of(f"{TOPIC} 하위 컨셉", CONCEPT, concept)
    second = stage.number_of(f"{TOPIC} 구조 둘", STRUCTURE, concept)

    report = _report(stage.draft(f"{TOPIC} 구조 셋", STRUCTURE, concept))

    assert index_nos(report["sibling_nos"]) == [first, second]
    assert nested not in index_nos(report["sibling_nos"])
    assert stage.generation() not in _listed(report)


def test_a_sibling_past_the_card_budget_has_a_position_but_no_row(tmp_path: Path) -> None:
    """card_total 0이면 sibling_nos에는 서고 listed_nodes에는 줄이 없다."""
    path = str(tmp_path / "tight.sqlite3")
    _, structure, sibling = _tree(path, card_total=0)
    stage = _open(path, card_total=0)
    try:
        report = _report(stage.draft(f"{TOPIC} 새 동작", BEHAVIOUR, structure))
    finally:
        stage.close()

    assert index_nos(report["sibling_nos"]) == [sibling]
    assert sibling not in _listed(report)


def test_sibling_indexes_carry_the_close_mark(stage: SurfaceStage) -> None:
    """아래가 verdict로 닫힌 형제는 c, 열린 형제는 o다."""
    concept = stage.number_of(f"{TOPIC} 컨셉", CONCEPT)
    closed = stage.number_of(f"{TOPIC} 닫힌 구조", STRUCTURE, concept)
    stage.verdict_under(closed)
    opened = stage.number_of(f"{TOPIC} 열린 구조", STRUCTURE, concept)

    report = _report(stage.draft(f"{TOPIC} 새 구조", STRUCTURE, concept))

    assert report["sibling_nos"] == [f"{closed}c", f"{opened}o"]


def test_a_closed_node_folded_earlier_keeps_its_mark(stage: SurfaceStage) -> None:
    """이번 수명에 접힌 닫힌 조상이 already_shown_nos에서 c를 단다."""
    concept = stage.number_of(f"{TOPIC} 컨셉", CONCEPT)
    structure = stage.number_of(f"{TOPIC} 구조", STRUCTURE, concept)
    stage.verdict_under(structure)

    report = _report(stage.draft(f"{TOPIC} 새 동작", BEHAVIOUR, structure))

    assert f"{structure}c" in report["already_shown_nos"]
    assert f"{concept}c" in report["already_shown_nos"]
    assert _chain(report)[-1] == f"{structure}c"


def test_a_commit_over_shown_ancestors_and_siblings_needs_no_answer(tmp_path: Path) -> None:
    """위 칸(사슬)과 옆 칸 번호는 보이기만 하고 답을 요구하지 않는다;
    옆 칸 형제와의 병립은 명시 인자(sibling_complement_nos)로 남긴다."""
    path = str(tmp_path / "answer.sqlite3")
    concept, structure, sibling = _tree(path)
    stage = _open(path)
    try:
        opened = stage.draft(f"{TOPIC} 새 동작", BEHAVIOUR, structure)
        assert sibling in index_nos(_report(opened)["sibling_nos"])
        committed = stage.write.commit_draft({
            "draft_no": opened["result"]["draft_no"],
            "parent_no": structure,
            "sibling_complement_nos": [sibling],
            "author_text": "시험",
        })
    finally:
        stage.close()

    assert committed["ok"], committed
    assert committed["result"]["sibling_complement_nos"] == [sibling]
    assert "related_nos" not in committed["result"] and concept not in committed["result"].get("cited_nos", [])


@pytest.mark.parametrize("stage_tag", [INTEGRATION, "idea"])
def test_conclusion_and_storehouse_drafts_carry_no_tree_keys(stage: SurfaceStage, stage_tag: str) -> None:
    """계획이 없는 stage의 초안에는 위치·내용 키가 없다."""
    concept = stage.number_of(f"{TOPIC} 컨셉", CONCEPT)
    *_, implementation = stage.ladder(concept, (STRUCTURE, BEHAVIOUR, IMPLEMENTATION), prefix=TOPIC)
    parent = implementation if stage_tag == INTEGRATION else None
    stage.number_of(f"{TOPIC} 앞선 것", stage_tag, parent)

    report = _report(stage.draft(f"{TOPIC} 새 것", stage_tag, parent))

    assert not set(TREE_KEYS) & set(report)
    assert not set(OLD_KEYS) & set(report)


# ------------------------------------------------------------------ concept 초안


def test_a_concept_draft_leaves_conclusions_out_of_similarity_and_keeps_ideas_apart(
    stage: SurfaceStage,
) -> None:
    """similar_nodes에 integration·reflection이 없고 idea는 unconfirmed_nodes에 선다."""
    concept = stage.number_of(f"{TOPIC} 컨셉", CONCEPT)
    *_, integration = stage.ladder(
        concept, (STRUCTURE, BEHAVIOUR, IMPLEMENTATION, INTEGRATION), prefix=TOPIC
    )
    reflection = stage.number_of(f"{TOPIC} 리뷰", REFLECTION, integration)
    idea = stage.number_of(f"{TOPIC} 착상", "idea")

    report = _report(stage.draft("정한다", CONCEPT, stage.other_generation(), body=f"{TOPIC} 새 컨셉의 본문"))

    similar = report.get("similar_nodes", [])
    assert all(row["stage_tag"] not in (INTEGRATION, REFLECTION) for row in similar)
    assert integration not in _nos(report, "similar_nodes")
    assert idea in _nos(report, "unconfirmed_nodes")
    assert reflection in index_nos(report["open_reflection_nos"])


def _reflection(stage: SurfaceStage, label: str, generation: Any = None, **kwargs: Any) -> int:
    concept = stage.number_of(f"{TOPIC} {label} 컨셉", CONCEPT, generation)
    *_, integration = stage.ladder(
        concept, (STRUCTURE, BEHAVIOUR, IMPLEMENTATION, INTEGRATION), prefix=f"{TOPIC} {label}"
    )
    return stage.number_of(f"{TOPIC} {label} 리뷰", REFLECTION, integration, **kwargs)


def test_only_open_reflections_stand_in_a_concept_draft(stage: SurfaceStage) -> None:
    """열린 reflection만 o로 서고, 요지 줄에 본문이 없다."""
    opened = _reflection(stage, "열린")
    closed = _reflection(stage, "판정", verdict="done")
    followed = _reflection(stage, "이어받힌")
    # legacy 닫힘은 이어받힌 옛 세대에서만 선다.
    old = stage.number_of("옛 세대", "generation", 0)
    legacy = _reflection(stage, "옛", old)
    home = stage.number_of(f"{TOPIC} 후속 컨셉", CONCEPT)
    draft = stage.draft(f"{TOPIC} 후속 구조", STRUCTURE, home)
    taken_over = stage.write.commit_draft({
        "draft_no": draft["result"]["draft_no"], "parent_no": home, "author_text": "시험",
        "cited_nos": [followed], "followed_up_reflection_nos": [followed],
    })
    assert taken_over["ok"], taken_over
    doors = stage.write.work_ledger_doors()
    new = stage.number_of("새 세대", "generation", 0)
    assert doors.mark_citation_as_takeover({"node_no": new, "cited_no": old})["ok"]
    assert doors.close_node_as_legacy({"node_no": legacy, "reason_text": "시험"})["ok"]

    report = _report(stage.draft("정한다", CONCEPT, stage.other_generation(), body=f"{TOPIC} 새 컨셉의 본문"))

    assert f"{opened}o" in report["open_reflection_nos"]
    assert all(index.endswith("o") for index in report["open_reflection_nos"])
    row = _listed(report)[opened]
    assert row["summary_text"] == f"{TOPIC} 열린 리뷰"
    assert "body_text" not in row
    shown = set(index_nos(report["open_reflection_nos"])) | set(_listed(report))
    assert not {closed, followed, legacy} & shown


def test_a_structure_draft_has_no_open_reflection_position(stage: SurfaceStage) -> None:
    _reflection(stage, "열린")
    concept = stage.number_of(f"{TOPIC} 컨셉", CONCEPT)

    report = _report(stage.draft(f"{TOPIC} 새 구조", STRUCTURE, concept))

    assert "open_reflection_nos" not in report


def test_a_concept_may_follow_up_a_reflection_it_was_shown(stage: SurfaceStage) -> None:
    """실린 번호를 followed_up_reflection_nos로 넣은 확정이 통과한다."""
    reflection = _reflection(stage, "열린")
    generation = stage.other_generation()
    opened = stage.draft("잇는다", CONCEPT, generation, body=f"{TOPIC} 후속 컨셉의 본문")
    assert reflection in index_nos(_report(opened)["open_reflection_nos"])

    committed = stage.write.commit_draft({
        "draft_no": opened["result"]["draft_no"], "parent_no": generation, "author_text": "시험",
        "cited_nos": [reflection], "followed_up_reflection_nos": [reflection],
    })

    assert committed["ok"], committed
    subtree = stage.read.get_subtree({"subtree_root_no": stage.generation()})
    assert subtree["ok"], subtree
    rows = {row["node_no"]: row for row in subtree["result"]["rows"]}
    assert rows[reflection]["close_basis"] == CLOSE_BASIS_FOLLOWUP
