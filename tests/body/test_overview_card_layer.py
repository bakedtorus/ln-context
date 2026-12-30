"""조망 카드 층 — 예산 밖 꼬리의 해상도.

과녁 넷:

- **현재 부모별로 묶는다** — 카드의 차례는 각 묶음 최고 구성원의 순위순이고,
  카드 안 구성원도 순위순이다.
- **담기는 카드 단위 탐욕** — 통째로 안 들어가면 그 카드를 **건너뛰고 다음
  카드로** 간다. 앞이 컸다는 이유로 뒤가 전부 사라지면 안 되고, 반쪽 카드는 «이
  부모 아래 이게 전부»라는 거짓이라 자르지도 않는다.
- **총량 0 = 층 부재** — 카드 이전의 응답 꼴 그대로다.
- **부모 한 줄의 문면은 Companion 것을 쓴다** — 두 자리에서 지으면 같은 부모가
  히트 줄과 카드에서 다른 얼굴을 갖는다.
"""

from __future__ import annotations

from typing import Optional

from read_stage import ReadStage
from write_stage import CONCEPT

from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.overview_card_layer import OverviewCardLayer

# ------------------------------------------------------------------ 잔손


def _hit(item_no: int, gist: str, parent: Optional[int]) -> ConfrontationHit:
    """꼬리 한 줄 — 카드 층이 읽는 것은 번호·요지·현재 부모뿐이다."""
    return ConfrontationHit(
        item_no=item_no,
        gist=gist,
        excerpt="",
        stage_tag=CONCEPT,
        current_parent=parent,
        similarity_ground="벡터",
    )


# ------------------------------------------------------------------ 묶기


def test_the_tail_groups_by_current_parent_in_rank_order() -> None:
    stage = ReadStage()
    alpha = stage.plant("컨셉 알파", CONCEPT)
    beta = stage.plant("컨셉 베타", CONCEPT)
    layer = OverviewCardLayer(stage.companion)

    cards = layer.build(
        (
            _hit(101, "첫째", alpha),
            _hit(102, "둘째", beta),
            _hit(103, "셋째", alpha),
            _hit(104, "넷째", beta),
        ),
        total=1_000,
    )

    # 카드의 차례 = 각 묶음이 **처음 열린** 자리 = 최고 구성원의 순위.
    assert [card.parent_no for card in cards] == [alpha, beta]
    assert cards[0].numbers() == (101, 103)
    assert cards[1].numbers() == (102, 104)


def test_the_parent_line_is_the_one_companion_writes() -> None:
    stage = ReadStage()
    alpha = stage.plant("컨셉 알파", CONCEPT)
    layer = OverviewCardLayer(stage.companion)

    card = layer.build((_hit(101, "첫째", alpha),), total=1_000)[0]

    assert card.parent_gist == stage.companion.parent_gist(alpha)
    assert card.parent_gist == "컨셉 알파"


def test_a_member_carries_its_number_and_gist_and_nothing_else() -> None:
    stage = ReadStage()
    alpha = stage.plant("컨셉 알파", CONCEPT)
    layer = OverviewCardLayer(stage.companion)

    card = layer.build((_hit(101, "첫째 요지", alpha),), total=1_000)[0]

    member = card.members[0]
    assert (member.item_no, member.gist) == (101, "첫째 요지")
    # 계량은 실리는 텍스트뿐 — 번호는 어느 해상도에서든 나가는 뼈대다.
    assert card.size() == len("컨셉 알파") + len("첫째 요지")


# ------------------------------------------------------------------ 탐욕


def test_a_card_that_does_not_fit_is_skipped_whole_and_the_next_is_tried(
) -> None:
    # 반쪽 카드는 «이 부모 아래 이게 전부»라는 거짓이라 자르지 않는다. 그리고
    # 앞 카드가 컸다는 이유로 멈추면 뒤의 작은 카드가 통째로 사라진다.
    stage = ReadStage()
    alpha = stage.plant("컨셉 알파", CONCEPT)
    beta = stage.plant("컨셉 베타", CONCEPT)
    layer = OverviewCardLayer(stage.companion)
    tail = (
        _hit(101, "가" * 40, alpha),
        _hit(102, "나" * 40, alpha),
        _hit(103, "다", beta),
    )

    cards = layer.build(tail, total=20)

    assert [card.parent_no for card in cards] == [beta]
    assert cards[0].numbers() == (103,)
    # 자르지 않았다 — 알파 카드는 통째로 없다(부분 목록이 서지 않는다).
    assert all(101 not in card.numbers() for card in cards)
    assert all(102 not in card.numbers() for card in cards)


def test_the_budget_is_the_sum_of_what_the_cards_actually_carry() -> None:
    stage = ReadStage()
    alpha = stage.plant("컨셉 알파", CONCEPT)
    beta = stage.plant("컨셉 베타", CONCEPT)
    layer = OverviewCardLayer(stage.companion)
    tail = (_hit(101, "가" * 10, alpha), _hit(102, "나" * 10, beta))

    exact = layer.build(tail, total=len("컨셉 알파") * 2 + 20)
    one_short = layer.build(tail, total=len("컨셉 알파") * 2 + 19)

    assert [card.parent_no for card in exact] == [alpha, beta]
    assert [card.parent_no for card in one_short] == [alpha]


# ------------------------------------------------------------------ 부재


def test_a_total_of_zero_means_the_layer_is_absent() -> None:
    stage = ReadStage()
    alpha = stage.plant("컨셉 알파", CONCEPT)
    layer = OverviewCardLayer(stage.companion)

    assert layer.build((_hit(101, "첫째", alpha),), total=0) == ()


def test_an_empty_tail_makes_no_card_at_all() -> None:
    stage = ReadStage()
    stage.plant("컨셉 알파", CONCEPT)
    layer = OverviewCardLayer(stage.companion)

    assert layer.build((), total=1_000) == ()
