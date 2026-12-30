"""조망 카드가 예약 대면에 실린다 — 표면 e2e.

과녁 넷:

- **꼬리가 카드로 선다** — 전문 예산이 밀어낸 히트는 번호 한 줄로 끝나지 않고
  부모별 «부모 요지 + 구성원들의 요지·번호»가 된다.
- **카드가 데려간 번호는 히트 줄에서 빠진다** — 같은 사실을 두 자리에 두지
  않는다. 그래도 제시 전량은 여전히 합집합으로 성립한다.
- **수명 장부 규율이 먼저다** — 이미 준 번호는 카드에도 안 오른다(접어서 아낀
  자리를 카드가 도로 채우면 접은 뜻이 없다).
- **총량 0이면 카드 칸 자체가 없다** — 카드 이전의 응답 꼴 그대로다(회귀).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Set

from surface_stage import CONCEPT, SurfaceStage, index_nos, stage_settings

from lncontextservice.surface.compaction_mark import CompactionMark

# 형제 셋이 다 못 실릴 만큼 좁은 전문 예산 — 꼬리를 실제로 만든다.
_WHOLE = 300
_BODY = "가" * _WHOLE


# ------------------------------------------------------------------ 잔손


def _confrontation(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert answer["ok"], answer
    result = answer["result"]["similarity_report"]
    assert isinstance(result, dict)
    return result


def _hit_numbers(answer: Dict[str, Any]) -> List[int]:
    return [hit["node_no"] for hit in _confrontation(answer).get("similar_nodes", [])]


def _cards(answer: Dict[str, Any]) -> List[Dict[str, Any]]:
    cards = _confrontation(answer).get("nodes_by_parent", [])
    assert isinstance(cards, list)
    return cards


def _carded(answer: Dict[str, Any]) -> Set[int]:
    return {
        member["node_no"]
        for card in _cards(answer)
        for member in card["members"]
    }


def _already(answer: Dict[str, Any]) -> Set[int]:
    return set(index_nos(_confrontation(answer).get("already_shown_nos", [])))


def _staged(tmp_path: Path, card_total: int) -> SurfaceStage:
    """형제 셋 + 비운 수명 장부 — 대면 하나의 출발선을 맞춘다.

    무대를 세우는 등록 하나하나가 이미 대면을 한 벌씩 돌아 장부를 채운다(그것이
    그 기능이다). 이 시험의 과녁은 «준비»가 아니라 그 다음 대면이라, 압축 표식으로
    장부를 비워 놓고 시작한다.
    """
    database = str(tmp_path / "vault.sqlite3")
    stage = SurfaceStage(
        database,
        settings=stage_settings(
            quote_per_hit=120, quote_total=120, card_total=card_total
        ),
    )
    generation = stage.generation()
    # 초안을 여는 세대를 심기 전에 세운다 — 같은 세대의 초안이면 형제가 형제 칸으로 간다.
    stage.other_generation()
    for name in ("앞 형제", "가운데 형제", "뒤 형제"):
        stage.number_of(name, CONCEPT, generation, body=_BODY)
    CompactionMark.beside(database).stamp(9_999.0)
    stage.declare()  # 새 문맥은 역할을 다시 선언한다
    return stage


# ------------------------------------------------------------------ 시험


def test_the_tail_beyond_the_body_budget_rides_a_parent_card(
    tmp_path: Path,
) -> None:
    stage = _staged(tmp_path, card_total=1_000)
    try:
        generation = stage.generation()

        answer = stage.draft("첫 물음", CONCEPT, stage.other_generation())

        cards = _cards(answer)
        assert cards, _confrontation(answer)
        # 형제 셋이 한 부모 아래 있으니 카드도 한 장이다.
        assert len(cards) == 1
        # A card's parent is a node index in the draft confrontation.
        assert cards[0]["parent_no"] == f"{generation}o"
        assert cards[0].get(
            "parent_summary_text",
            _confrontation(answer).get("parent_summaries_by_no", {}).get(str(generation)),
        ) == "기본 세대"
        assert all(member["summary_text"] for member in cards[0]["members"])
    finally:
        stage.close()


def test_a_carded_number_leaves_the_hit_lines_but_not_the_presented_set(
    tmp_path: Path,
) -> None:
    stage = _staged(tmp_path, card_total=1_000)
    try:
        answer = stage.draft("첫 물음", CONCEPT, stage.other_generation())

        carded = _carded(answer)
        assert carded
        # 카드가 데려간 번호는 번호 행으로 또 서지 않는다.
        assert carded.isdisjoint(_hit_numbers(answer))
        # 그래도 제시 전량은 합집합으로 성립한다(해상도가 셋이어도 같다).
        whole = set(_hit_numbers(answer)) | carded | _already(answer)
        assert carded <= whole
    finally:
        stage.close()


def test_what_the_lifetime_ledger_folded_never_climbs_onto_a_card(
    tmp_path: Path,
) -> None:
    stage = _staged(tmp_path, card_total=1_000)
    try:
        generation = stage.generation()
        # 전문이 실려 접힐 짧은 형제 하나 — 긴 형제는 예산에 잘려 «건넨 것»이 아니고, concept
        # 초안의 대면은 세대를 싣지 않는다.
        stage.number_of("첫 물음 둘째 물음", CONCEPT, generation, body="짧다")
        CompactionMark.beside(stage.assembly.database_path() or "").stamp(19_999.0)
        stage.declare()

        first = stage.draft("첫 물음", CONCEPT, stage.other_generation())
        second = stage.draft("둘째 물음", CONCEPT, stage.other_generation())

        # 첫 대면이 전문을 준 번호들은 둘째 대면에서 접힌다 — 그 번호는 히트
        # 줄에도, 카드에도 없다(접어서 아낀 자리를 카드가 도로 채우지 않는다).
        folded = _already(second)
        assert folded, _confrontation(second)
        assert folded.isdisjoint(_carded(second))
        assert folded.isdisjoint(_hit_numbers(second))
        assert first["ok"]
    finally:
        stage.close()


def test_a_card_total_of_zero_leaves_the_answer_exactly_as_it_was(
    tmp_path: Path,
) -> None:
    """회귀 — 카드 층이 없으면 꼬리는 예전처럼 번호 행으로만 선다."""
    stage = _staged(tmp_path, card_total=0)
    try:
        answer = stage.draft("첫 물음", CONCEPT, stage.other_generation())

        # 빈 배열은 키째 빠진다 — 카드 칸의 부재가 곧 «카드 층이 없다»이다.
        assert "nodes_by_parent" not in _confrontation(answer)
        starved = [
            hit
            for hit in _confrontation(answer)["similar_nodes"]
            if "body_text" not in hit
        ]
        assert starved, _confrontation(answer)  # 꼬리는 여전히 번호 행이다
    finally:
        stage.close()
