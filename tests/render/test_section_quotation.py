"""SectionQuotation 공개 계약 — 본문 탑재의 **값들**.

공개-IF 시험(테스트 SSOT): 생성 경로 전량과 개념 읽기(``text``·``state``·
``chars_shown``·``chars_total``·``revision_ordinal``·``carrier_no``·
``is_partial``·``length``)만 본다. ★핵심은 **못 한 것도 값**이라는 것 — 인용
실패가 빈 문자열로 뭉개지면 표면이 그것을 말할 재료를 잃는다. 그리고 그 값이
문장이 아니라 **토큰과 수치**라는 것: 옛 꼴은 「절 1240자 중 앞 3자」 같은 한 줄을
실었고, 받는 쪽은 «전문인가»를 알려면 그 문면을 파싱해야 했다.
"""

from lncontext.interface_text import (
    BODY_BEYOND_BUDGET,
    BODY_PREFIX,
    BODY_SHOWN_IN_THIS_RESPONSE,
    BODY_SHOWN_THIS_LIFETIME,
    BODY_WHOLE,
)
from lncontext.render.section_quotation import SectionQuotation


def test_unattempted_says_nothing() -> None:
    """인용 층이 안 돈 자리 — 사유를 지어내지 않는다."""
    quotation = SectionQuotation.unattempted()
    assert quotation.state() == ""
    assert quotation.text() == ""
    # 모르는 길이는 0이 아니다 — 0은 실제로 빈 본문의 길이다.
    assert quotation.chars_total() is None


def test_whole_body_is_not_partial() -> None:
    quotation = SectionQuotation.quoted("본문 전문입니다", 8)
    assert quotation.state() == BODY_WHOLE
    assert quotation.text() == "본문 전문입니다"
    assert not quotation.is_partial()
    assert quotation.chars_shown() == 8
    assert quotation.chars_total() == 8


def test_cut_quote_says_how_much_of_how_much() -> None:
    """잘린 것을 통짜로 위장하지 않는다 — 두 계수가 그것을 수로 말한다."""
    quotation = SectionQuotation.quoted("앞부분", 1240)
    assert quotation.state() == BODY_PREFIX
    assert quotation.is_partial()
    assert quotation.chars_shown() == 3
    assert quotation.chars_total() == 1240


def test_quoted_text_carries_no_ellipsis_of_ours() -> None:
    """원문 그대로. 부분 표기는 상태와 계수가 따로 진다."""
    assert SectionQuotation.quoted("원문", 99).text() == "원문"


def test_a_silent_place_leaves_the_state_empty() -> None:
    """실을 것이 없던 자리 — 사유는 **부르는 줄의 상태 칸**이 이미 말한다.

    본문 칸에서 그 사유를 한 번 더 말하면 같은 사실이 두 자리에 산다.
    """
    quotation = SectionQuotation.silent()
    assert quotation.state() == ""
    assert quotation.text() == ""
    assert not quotation.is_partial()


def test_beyond_budget_is_its_own_state() -> None:
    beyond = SectionQuotation.beyond_budget()
    assert beyond.state() == BODY_BEYOND_BUDGET
    assert beyond.text() == ""
    assert beyond.chars_total() is None
    assert beyond.revision_ordinal() is None


def test_beyond_budget_keeps_a_length_and_revision_already_read() -> None:
    """이미 읽은 본문의 길이·판은 예산 밖에서도 버리지 않는다."""
    known = SectionQuotation.beyond_budget(whole_chars=417, ordinal=2)
    assert known.state() == BODY_BEYOND_BUDGET
    assert known.chars_shown() == 0
    assert known.chars_total() == 417
    assert known.revision_ordinal() == 2
    empty = SectionQuotation.beyond_budget(whole_chars=0, ordinal=1)
    assert empty.chars_total() == 0


def test_a_length_that_is_not_a_known_non_negative_integer_is_loud() -> None:
    """미상은 ``None`` 하나로만 선다 — 음수·비정수를 조용히 받지 않는다."""
    for broken in (-1, 1.5, True, "3"):
        try:
            SectionQuotation(section_length=broken)  # type: ignore[arg-type]
        except ValueError as refused:
            assert "non-negative integer" in str(refused)
        else:  # pragma: no cover — 여기 오면 그 자체가 실패다.
            raise AssertionError(f"length {broken!r} was accepted")


def test_the_two_folded_states_say_where_the_body_already_is() -> None:
    """이미 준 글은 «어디에 있는가»가 값으로 선다 — 수명 ⊥ 이 응답.

    수명 장부가 접은 자리는 크기를 모른다(알아내려면 안 싣기로 한 자리에서
    저장소를 읽어야 한다) — 미상은 ``None`` 이고, 부르는 쪽이 이미 읽어 둔
    길이만 실린다. 이 응답이 접은 자리는 크기도 실어 준 번호도 안다.
    """
    lifetime = SectionQuotation.shown_this_lifetime(3)
    assert lifetime.state() == BODY_SHOWN_THIS_LIFETIME
    assert lifetime.revision_ordinal() == 3
    assert lifetime.chars_total() is None
    assert lifetime.carrier_no() is None
    assert SectionQuotation.shown_this_lifetime(3, 88).chars_total() == 88

    within = SectionQuotation.shown_in_this_response(
        whole_chars=729, ordinal=2, carrier_no=41
    )
    assert within.state() == BODY_SHOWN_IN_THIS_RESPONSE
    assert within.chars_total() == 729
    assert within.revision_ordinal() == 2
    assert within.carrier_no() == 41
    # 제 순위로 선 자리는 번호가 같아 싣지 않는다(같은 값의 두 번째 사본이다).
    assert (
        SectionQuotation.shown_in_this_response(9, 1).carrier_no() is None
    )


def test_a_state_outside_the_vocabulary_is_loud() -> None:
    """어휘 밖의 상태를 조용히 실으면 받는 쪽의 분기가 그 자리에서 샌다."""
    try:
        SectionQuotation(state="어쩌다")
    except ValueError as refused:
        assert "outside the vocabulary" in str(refused)
    else:  # pragma: no cover — 여기 오면 그 자체가 실패다.
        raise AssertionError("an unknown body state was accepted")


def test_length_is_what_the_budget_pays_for() -> None:
    assert SectionQuotation.quoted("네 글자다", 50).length() == 5
    assert SectionQuotation.beyond_budget().length() == 0
    assert SectionQuotation.unattempted().length() == 0
