"""BoundedLines 공개 계약 — 예산 안에 앞에서부터 담기.

여기가 소유하는 개념은 **《담기》 하나**다: 어디까지 담기고, 잘렸는지, 얼마가
남았는지. 두 문(:meth:`headed` ⊥ :meth:`fitting`)이 *넘칠 때의 정직*에서
갈리는 것이 이 객체의 존재 이유라, 그 갈림을 여기서 고정한다.
"""

from lncontext.render.bounded_lines import BoundedLines


class TestHeaded:
    def test_lead_stands_even_with_no_lines(self) -> None:
        assert BoundedLines.headed("H:", (), 100).text() == "H:"

    def test_lines_ride_under_the_lead(self) -> None:
        bounded = BoundedLines.headed("H:", ("a", "b"), 100)
        assert bounded.text() == "H:\na\nb"
        assert not bounded.was_truncated()

    def test_the_first_line_survives_a_tiny_budget(self) -> None:
        # 빈 블록보다 잘린 한 줄이 정직하다(평탄 뼈대의 규율 그대로).
        bounded = BoundedLines.headed("H:", ("가" * 50, "b"), 1)
        assert bounded.each() == ("H:", "가" * 50)
        assert bounded.was_truncated()

    def test_the_tail_is_dropped_when_the_budget_runs_out(self) -> None:
        bounded = BoundedLines.headed("H:", ("aaaa", "bbbb", "cccc"), 10)
        assert bounded.each() == ("H:", "aaaa")
        assert bounded.was_truncated()

    def test_a_guaranteed_only_block_says_it_is_at_floor(self) -> None:
        assert BoundedLines.headed("H:", ("가" * 50,), 1).is_at_floor()

    def test_a_full_block_is_not_at_floor(self) -> None:
        assert not BoundedLines.headed("H:", ("a", "b"), 100).is_at_floor()


class TestFitting:
    def test_nothing_is_kept_when_the_first_line_does_not_fit(self) -> None:
        # 몫을 나눠 쓰는 절은 넘겨 싣지 않는다 — 넘기면 옆 절 몫을 먹는다.
        bounded = BoundedLines.fitting(("가" * 50,), 5)
        assert bounded.is_empty()
        assert bounded.was_truncated()

    def test_only_the_lines_that_fit_are_kept(self) -> None:
        bounded = BoundedLines.fitting(("aaaa", "bbbb"), 5)
        assert bounded.each() == ("aaaa",)

    def test_an_empty_offer_leaves_the_whole_room_spare(self) -> None:
        assert BoundedLines.fitting((), 600).spare() == 600


class TestSpare:
    def test_unused_room_is_reported(self) -> None:
        # "aaaa"+개행 = 5자 → 100 중 95가 남는다(옆 절이 이월받을 크기).
        assert BoundedLines.fitting(("aaaa",), 100).spare() == 95

    def test_a_truncated_block_leaves_nothing(self) -> None:
        assert BoundedLines.fitting(("aaaa", "bbbb"), 5).spare() == 0
