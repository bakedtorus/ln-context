"""RecallView 공개 계약 — 경계의 진술과 강등 셋.

과녁 셋:

- **0건은 거절이 아니라 경계의 진술이다** — 그리고 P=0(볼 것이 0)과 «P건 훑고
  0»(본 것이 0)이 **다른 문장**이어야 한다. 모집단 정의(물러난 항목은 이
  창에 없다)는 0건이든 아니든 실린다.
- **강등 셋은 뭉치지 않는다** — ``unindexed`` ⊥ ``indexing`` ⊥
  ``embedder_down``. 임베더가 죽어도 축어 몫이 창을 메운다.
- **어휘 오타를 «0건»으로 위장하지 않는다** — loud 거절 +
  허용 명칭 전량.
- **예산 밖 꼬리에는 조망 카드가 선다** — 그리고
  총량 0이면 그 층이 아예 없다(카드 이전의 응답 꼴).
- **수명 장부를 함께 문다** — 전문을 실으면 적고, 이미 준 판은 히트 줄이 아니라
  번호로 남는다. 장부를 안 주면 이 창구는 그것을 모른다.
"""

from __future__ import annotations

from typing import List, Tuple

import pytest
from read_stage import CountedRecall, ReadStage
from write_stage import CONCEPT, STRUCTURE

from lncontext.body.confrontation import LEXICAL_GROUND
from lncontext.interface_text import NOTICE_LEXICAL_FALLBACK, text
from lncontext.body.corpus_reading import (
    EMBEDDER_DOWN,
    INDEXING,
    UNINDEXED,
)
from lncontext.body.read_rejection import ReadRejection
from lncontext.interface_text import (
    INCOMPLETE_SCOPE,
    REFUSAL_FIX_ARGUMENT,
)
from lncontext.body.recall_view import RecallView
from lncontext.verbatim.quotation_budget import QuotationBudget


def test_zero_hits_on_an_empty_store_says_there_was_nothing_to_see() -> None:
    # P=0 — «볼 것이 0»이다. 훑고 못 찾은 것과 같은 문장이면 둘이 뭉친다.
    stage = ReadStage()

    report = stage.recall.build("아무 질의", stage.budget(), card_total=0)

    assert report.numbers() == ()
    assert report.population() == 0
    # «볼 것이 0»은 모집단 0으로 말해진다 — 훑고 못 찾은 것과 값이 다르다.
    boundary = report.boundary()
    assert boundary["population"] == 0
    assert boundary["above_threshold_count"] == 0


def test_zero_hits_with_a_population_says_how_many_were_swept() -> None:
    # «P건 훑고 0» — 본 것이 0이다. 이 구별이 «없다»와 «못 찾았다»를 가른다.
    stage = ReadStage()
    stage.plant("컨셉 알파", CONCEPT)
    stage.plant("컨셉 오메가", CONCEPT)

    report = stage.recall.build("전혀다른낱말 결코없음", stage.budget(), card_total=0)

    assert report.numbers() == ()
    assert report.population() == 3  # 기본 세대 + 컨셉 둘.
    # 훑은 모집단이 0이 아니라는 것이 «볼 것이 없었다»와의 유일한 갈림이다.
    assert report.boundary()["population"] == 3
    assert report.boundary()["above_threshold_count"] == 0


def test_a_hit_carries_its_origin_mark_and_the_boundary_still_speaks() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)

    report = stage.recall.build("알파 본문", stage.budget(), card_total=0)

    assert report.numbers() == (concept,)
    assert report.hits[0].origin != ""          # 출처 표식은 비지 않는다.
    assert report.degradation() is None         # 색인이 다 찼다.
    # 스코프가 안 걸렸으므로 경계에 스코프 칸 자체가 서지 않는다.
    assert "scope" not in report.boundary()
    assert report.boundary()["is_everything_flag"] is True


def test_an_empty_index_degrades_to_unindexed_and_word_matching_fills_it(
) -> None:
    # 색인이 덮지 못한 번호는 BM25가 RRF에 섞여 답하고, 경고가 맨 앞에 선다.
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    stage.strip_index()

    report = stage.recall.build("알파 본문", stage.budget(), card_total=0)

    assert report.degradation() == UNINDEXED
    # 낱말이 겹치는 기본 세대도 설 수 있다 — 가장 많이 겹치는 컨셉이 맨 앞이다.
    assert report.numbers()[0] == concept
    assert report.hits[0].origin == LEXICAL_GROUND
    first = report.reading.notices[0]
    assert first.kind == NOTICE_LEXICAL_FALLBACK
    assert first.values["reason_tag"] == "indexing" and first.values["severity_tag"] == "warning"


def test_a_partly_filled_index_degrades_to_indexing_not_unindexed() -> None:
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    stage.plant("컨셉 오메가", CONCEPT)
    stage.strip_index(keep=[concept])

    report = stage.recall.build("알파 본문", stage.budget(), card_total=0)

    assert report.degradation() == INDEXING     # 콜드와 «차는 중»은 다른 사유다.
    assert report.boundary()["index_reach_no"] == concept


def test_a_dead_embedder_degrades_to_embedder_down_and_answers_by_word_matching(
) -> None:
    # 임베더가 죽으면 같은 스코프의 BM25 상위 출력 수가 답하고 리랭크하지 않는다.
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    stage.embedder.fails = True

    report = stage.recall.build("알파 본문", stage.budget(), card_total=0)

    assert report.degradation() == EMBEDDER_DOWN
    assert report.numbers()[0] == concept
    assert all(hit.origin == LEXICAL_GROUND for hit in report.hits)
    assert report.boundary()["degradation"] == EMBEDDER_DOWN
    assert report.boundary()["reranked_flag"] is False
    first = report.reading.notices[0]
    assert first.kind == NOTICE_LEXICAL_FALLBACK
    assert first.values["reason_tag"] == "embedder_down"
    assert first.values["notice_text"] == text("notice.lexical_fallback.embedder_down")


def test_a_layer_typo_is_loud_not_zero_hits() -> None:
    stage = ReadStage()
    stage.plant("컨셉 알파", CONCEPT)

    with pytest.raises(ReadRejection) as raised:
        stage.recall.build(
            "알파", stage.budget(), stage_tags=["컨셉설계"], card_total=0
        )

    refusal = raised.value.refusal()
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert refusal.values["argument_name"] == "stage_names"
    assert refusal.values["actual"] == ["컨셉설계"]
    assert CONCEPT in refusal.values["expected"]
    assert STRUCTURE in refusal.values["expected"]


def test_the_scope_axes_and_the_incomplete_mark_ride_the_boundary() -> None:
    stage = ReadStage()
    stage.plant("컨셉 알파", CONCEPT)

    report = stage.recall.build(
        "전혀다른낱말 결코없음",
        stage.budget(),
        stage_tags=[CONCEPT],
        card_total=0,
    )

    assert report.scope().stage_tags == (CONCEPT,)
    boundary = report.boundary()
    assert boundary["scope"] == {"stage_names": [CONCEPT]}
    # 좁힌 만큼 못 본 것이 있다 — 그 사실이 사유 목록으로 선다.
    assert boundary["is_everything_flag"] is False
    assert INCOMPLETE_SCOPE in boundary["incomplete_parts"]


def test_a_light_hit_carries_one_hop_but_never_two() -> None:
    # 5항: 한 홉(부모 요지 + 인용) — 자식·피인용은 싣지 않는다.
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    stage.plant("구조 베타", STRUCTURE, concept, body="베타 알파 본문")

    report = stage.recall.build("알파 본문", stage.budget(), card_total=0)
    design_hit = next(hit for hit in report.hits if hit.item_no != concept)

    assert design_hit.current_parent == concept
    assert design_hit.parent_gist == "컨셉 알파"
    assert design_hit.state is None             # 가벼운 꼴에는 상태가 없다.


# ------------------------------------------------------ 조망 카드


def _crowded() -> ReadStage:
    """한 부모 아래 형제 셋 — 전문 예산이 반드시 꼬리를 남기는 무대."""
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    for name in ("구조 하나", "구조 둘", "구조 셋"):
        stage.plant(name, STRUCTURE, concept, body="감마 낱말 본문 하나")
    return stage


def test_the_tail_beyond_the_body_budget_becomes_a_parent_card() -> None:
    stage = _crowded()

    report = stage.recall.build(
        "감마 낱말", QuotationBudget(per_quote=8, total=8), card_total=1_000
    )

    tail = {hit.item_no for hit in report.hits if hit.beyond_budget}
    assert tail                                   # 예산이 실제로 밀어냈다
    assert report.cards
    assert report.carded_numbers() == tail
    # 카드가 데려간 번호는 줄에서 빠지되 번호 목록에는 그대로 남는다.
    assert tail.isdisjoint(hit.item_no for hit in report.listed_hits())
    assert tail <= set(report.numbers())


def test_a_card_total_of_zero_leaves_recall_exactly_as_it_was() -> None:
    """회귀 — 카드 층이 없으면 꼬리는 예전처럼 번호만 남는다."""
    stage = _crowded()

    report = stage.recall.build(
        "감마 낱말", QuotationBudget(per_quote=8, total=8), card_total=0
    )

    assert report.cards == ()
    assert report.listed_hits() == report.hits
    assert any(hit.beyond_budget for hit in report.hits)


# ---------------------------------------------------------------- 수명 장부


class _수명장부:
    """수명 장부의 자리 — 적힌 것을 그대로 보여 주는 시험용 한 벌."""

    def __init__(self) -> None:
        self.적힌것: List[Tuple[int, int]] = []

    def remembers(self, item_no: int, ordinal: int) -> bool:
        return (item_no, ordinal) in self.적힌것

    def record(self, item_no: int, ordinal: int) -> None:
        self.적힌것.append((item_no, ordinal))


def _bound(stage: ReadStage, ledger: _수명장부) -> CountedRecall:
    """같은 부품 위에 장부만 물린 창구 — 배선 하나가 이 시험의 과녁이다. 수 셋은 무대의 것이다."""
    return CountedRecall(
        RecallView(
            stage.write.ctx,
            stage.confrontation,
            stage.companion,
            stage.levels,
            lifetime=ledger,
        ),
        stage.counts,
    )


def test_a_whole_body_served_by_recall_is_written_to_the_lifetime_ledger(
) -> None:
    # 컨텍스트에 들어간 것은 **어느 문으로 갔든** 적힌다(설계의 불변식).
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    ledger = _수명장부()

    _bound(stage, ledger).build("알파 본문", stage.budget(), card_total=0)

    assert (concept, 1) in ledger.적힌것


def test_a_body_given_this_lifetime_leaves_a_number_not_a_hit_row() -> None:
    # 이미 준 판은 줄을 세우지 않는다 — 요지·자리까지 전부 이미 준 것이다.
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)
    ledger = _수명장부()
    ledger.record(concept, 1)

    report = _bound(stage, ledger).build(
        "알파 본문", stage.budget(), card_total=0
    )

    assert report.already == (concept,)
    assert concept not in [hit.item_no for hit in report.hits]
    # 접혀도 «만난 것»은 그대로다 — 해상도가 번호를 지우지 않는다.
    assert concept in report.numbers()


def test_recall_without_a_ledger_does_not_know_this_lifetime() -> None:
    """회귀 — 장부를 안 주면 접힘이 없다(단발 조립·시험의 정상 형태)."""
    stage = ReadStage()
    concept = stage.plant("컨셉 알파", CONCEPT)

    report = stage.recall.build("알파 본문", stage.budget(), card_total=0)

    assert report.already == ()
    assert [hit.item_no for hit in report.hits] == [concept]
