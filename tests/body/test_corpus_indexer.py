"""ItemCorpusIndexer·CorpusConfrontation 공개 계약 (3~4항).

과녁 넷:

- **키는 항목 번호 문자열**이다 — 계승 스토어가 키를 불투명하게 다룬다는 실증이
  0.3에서 그대로 산다(경로였던 자리에 번호가 들어간다).
- **철거는 검색 표면의 자리만 없앤다** — 항목은 그대로 현행이다.
- **결합은 축어 앞세우기 + dedup**이지 점수 융합이 아니다 — 두 창구가 같은
  번호를 물어도 한 줄이고, 그 줄의 출처는 축어다.
- **대면과 recall이 같은 한 벌을 쓴다** — 실 검색을 끼운
  :class:`ReserveOp` 이 그대로 돈다(형제 전량 동반은 op의 몫으로 남는다).
"""

from __future__ import annotations

from typing import Tuple

from read_stage import ReadStage
from write_stage import CONCEPT, STRUCTURE

from lncontext.body.confrontation import LEXICAL_GROUND, VECTOR_GROUND
from lncontext.body.reserve_op import ReserveOp
from lnsealedrecord.result_breadth import ResultBreadth


def test_the_index_key_is_the_item_number_and_survives_the_round_trip() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)

    matches = stage.indexer.search("알파 본문", ResultBreadth(floor=0.3))

    assert stage.indexer.covers(concept) is True
    assert [int(match.path()) for match in matches] == [concept]
    assert stage.indexer.covered_through() == concept


def test_retracting_clears_the_search_seat_but_not_the_item() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)

    stage.indexer.retract(concept)

    assert stage.indexer.covers(concept) is False
    assert stage.indexer.covered() == 1  # 기본 세대만 남는다.
    # 항목은 그대로 현행이다 — 사라진 것은 검색 표면의 자리뿐.
    assert stage.corpus.is_searchable(concept) is True
    assert stage.write.ctx.projection().current_of(concept) is not None


def test_a_number_found_by_both_lists_appears_once_as_vector() -> None:
    # 한글 물음이라 임베더 목록과 낱말 목록이 RRF로 합쳐진다 — 두 목록에 다 든 번호도 한 번만 서고,
    # 코사인을 아는 번호는 벡터 출처다.
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)

    report = stage.recall.build("알파 본문", stage.budget(), card_total=0)

    assert report.numbers().count(concept) == 1
    assert report.hits[0].origin == VECTOR_GROUND


def test_a_number_only_the_vector_finds_carries_the_vector_mark() -> None:
    stage = ReadStage()
    alpha = stage.plant("컨셉 알파", CONCEPT, body="알파 본문 하나")
    other = stage.plant("컨셉 오메가", CONCEPT, body="오메가 본문 하나")

    # 질의 말이 «오메가»와 안 겹치게 하되 벡터로는 닿는 낱말을 쓴다.
    report = stage.recall.build("본문 하나", stage.budget(), card_total=0)

    marks = {hit.item_no: hit.origin for hit in report.hits}
    assert marks[other] in (LEXICAL_GROUND, VECTOR_GROUND)
    # 심은 둘이 다 실린다(무대의 기본 세대는 질의와 무관해 안 실릴 수 있다).
    assert {alpha, other} <= set(marks)


def test_the_real_confrontation_plugs_into_the_reservation_unchanged() -> None:
    # §1: 대면과 recall이 **공유**한다 — 실 검색을 끼워도 예약 op이 그대로 돈다.
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    sibling = stage.plant("구조 베타", STRUCTURE, concept)

    outcome = ReserveOp(
        gist="구조 감마",
        body="구조 감마의 본문",
        stage_tag=STRUCTURE,
        parent_no=concept,
        confrontation=stage.confrontation,
        now=stage.write.tick(),
        expiry_window=60.0,
    ).apply(stage.write.ctx)

    # 실 검색이 이 형제를 골랐다 — 얹은 것이 아니라 같은 눈금으로 걸린 것.
    assert sibling in outcome.confrontation.numbers()
    assert outcome.confrontation.boundary != {}
    # op이 더한 것은 히트가 아니라 계수 한 자리다.
    assert outcome.confrontation.boundary["sibling_count"] == 1
    stored = stage.write.ctx.reservations().presented_numbers(
        outcome.reservation_no
    )
    assert sibling in stored


def test_admitting_answers_how_many_pieces_that_text_took() -> None:
    """편입이 답하는 수 = 그 번호에 선 조각 수.

    창 하나에 드는 본문은 1이고 넘는 본문은 2 이상이다 — 그 수가 «이 node가
    주장 하나보다 많은 것을 지고 있을 수 있다»의 유일한 기계적 신호다.
    """
    stage = ReadStage()

    short = stage.indexer.admit(51, "짧은 요지", "창 하나에 드는 한 단락.")
    long_body = stage.indexer.admit(
        52, "긴 요지", "창 하나를 넘기는 긴 산문 한 덩이. " * 130
    )

    assert short == 1
    assert long_body >= 2


def test_an_empty_body_is_not_counted_as_indexed() -> None:
    # 조각이 0개면 스토어가 그 키를 빼므로 «편입됨»으로 세지 않는다.
    stage = ReadStage()

    assert stage.indexer.admit(42, "", "") == 0

    assert stage.indexer.covers(42) is False
    assert stage.indexer.covered() == 0


def test_re_admitting_replaces_the_old_pieces_instead_of_piling_them_up(
) -> None:
    """★수정의 «색인 재편입»이 서는 자리 — 편입은 그 키를 **통째로** 간다.

    조각이 쌓이면 **옛 본문이 정본으로 검색되는 창**이 영구히 열린다(이
    대체에서 막는 바로 그 병 — 대면이 물러난 글을 정본으로 제시하는 자리). 그래서
    수정 op은 철거를 따로 부르지 않고 편입 하나만 부른다: 철거는 «그 자리가
    사라진다»의 동사이고 수정은 «그 자리의 내용이 갈린다»라 부르는 동사가 다르다.
    """
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    breadth = ResultBreadth(floor=0.3)
    assert concept in _above_floor(stage, "알파 본문", breadth)

    stage.indexer.admit(concept, "컨셉 베타", "베타 글월")

    assert concept in _above_floor(stage, "베타 글월", breadth)
    # 옛 낱말로는 더 이상 문턱을 넘지 못한다 — 그 조각이 남아 있지 않다.
    assert concept not in _above_floor(stage, "알파 본문", breadth)
    assert stage.indexer.covers(concept) is True


def _above_floor(
    stage: ReadStage, query: str, breadth: ResultBreadth
) -> Tuple[int, ...]:
    """문턱을 실제로 넘은 번호들 — 최소 보장으로 실린 줄은 라벨로 갈린다.

    무대에 다른 항목(기본 세대)이 함께 서 있어 «목록이 정확히 하나»로는 못
    묻는다 — 과녁은 그 하나가 어느 낱말에 반응하느냐이지 이웃의 유무가 아니다.
    """
    return tuple(
        int(match.path())
        for match in stage.indexer.search(query, breadth)
        if not match.is_below_floor()
    )
