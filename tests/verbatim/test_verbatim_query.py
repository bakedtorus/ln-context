"""VerbatimQuery 공개 계약 — 말·문턱·순서.

두 축(진술·파일)이 **같은 규칙**을 쓰게 하려고 뽑은 값 객체다. 규칙이 두 벌이
되면 한쪽만 고쳐지고 그 어긋남은 조용하다 — 그래서 규칙 자체를 여기서 시험한다.
"""

from lncontext.verbatim.verbatim_query import VerbatimQuery


def _floor(query: str) -> int:
    """조건의 마지막 인자가 곧 **최소 겹침**이다(공개 계약의 일부)."""
    return int(str(VerbatimQuery(query).parameters()[-1]))


class TestWhichWordsCount:
    def test_one_letter_tokens_are_dropped(self) -> None:
        """한 글자는 어디에나 걸려 잡음이다."""
        assert VerbatimQuery("a b 가 나").is_empty() is True

    def test_two_letter_tokens_count(self) -> None:
        assert VerbatimQuery("가나").is_empty() is False

    def test_punctuation_is_not_a_word(self) -> None:
        assert VerbatimQuery("· — /").is_empty() is True

    def test_mixed_script_query_keeps_both(self) -> None:
        query = VerbatimQuery("recall 배선")
        assert query.parameters()[:2] == ("%recall%", "%배선%")


class TestThreshold:
    """★낱말 하나로 걸리는 것은 축어 일치가 아니라 우연이다."""

    def test_single_word_query_needs_that_one(self) -> None:
        assert _floor("배선") == 1

    def test_two_words_need_both(self) -> None:
        assert _floor("recall 배선") == 2

    def test_four_words_need_half(self) -> None:
        assert _floor("가나 다라 마바 사아") == 2

    def test_seven_words_need_ceiling_half(self) -> None:
        assert _floor("하나 둘셋 넷다 섯여 섯일 곱여 덟아") == 4


class TestCondition:
    def test_condition_has_one_like_per_word(self) -> None:
        condition = VerbatimQuery("recall 배선").condition("path")
        assert condition.count("path LIKE ?") == 2
        assert condition.endswith(">= ?")

    def test_parameters_pair_with_the_condition(self) -> None:
        """조건과 인자는 **짝**이다 — 개수가 어긋나면 조용히 깨진다."""
        query = VerbatimQuery("가나 다라 마바")
        assert query.condition("x").count("?") == len(query.parameters())


class TestOrder:
    def test_more_overlap_comes_first(self) -> None:
        query = VerbatimQuery("recall 배선")
        rows = ["배선만", "recall 배선 둘다", "recall만"]
        assert query.by_overlap(rows, lambda row: row)[0] == (
            "recall 배선 둘다"
        )

    def test_ties_keep_the_given_order(self) -> None:
        query = VerbatimQuery("recall 배선")
        rows = ["배선 하나", "recall 하나"]
        assert query.by_overlap(rows, lambda row: row) == rows

    def test_empty_query_orders_nothing_special(self) -> None:
        rows = ["가", "나"]
        assert VerbatimQuery("").by_overlap(rows, lambda r: r) == rows


class TestStrongest:
    """★하나를 고르는 짝 — 0 겹침은 «가장 가까운 것»이 아니라 «아무거나»다."""

    def test_most_overlap_is_chosen(self) -> None:
        query = VerbatimQuery("recall 배선")
        rows = ["배선만", "recall 배선 둘다", "recall만"]
        assert query.strongest(rows, lambda row: row) == "recall 배선 둘다"

    def test_nothing_overlapping_is_nothing(self) -> None:
        query = VerbatimQuery("recall 배선")
        assert query.strongest(["전혀 다른 말"], lambda row: row) is None

    def test_empty_query_picks_nothing(self) -> None:
        assert VerbatimQuery("").strongest(["가나", "다라"], lambda r: r) \
            is None

    def test_ties_keep_the_first(self) -> None:
        query = VerbatimQuery("recall 배선")
        rows = ["배선 하나", "recall 하나"]
        assert query.strongest(rows, lambda row: row) == "배선 하나"

    def test_no_rows_is_nothing(self) -> None:
        assert VerbatimQuery("recall").strongest([], lambda r: r) is None
