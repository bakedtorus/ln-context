"""chunk_partition — split의 완전 동치 검사."""

from __future__ import annotations

from lncontext.body.chunk_partition import (
    FAULT_AMBIGUOUS,
    FAULT_CHUNK_LEFT,
    FAULT_EMPTY_CHUNK,
    FAULT_TEXT_LEFT,
    FAULT_UNMATCHED,
    joined,
    partition_fault,
)

ORIGINAL = "첫 문장이다. 둘째 문장이다.\n셋째 문장이다. 넷째 문장이다."


def test_interleaved_chunks_that_cover_the_original_exactly_are_a_partition() -> None:
    first = ["첫 문장이다.", "셋째 문장이다."]
    second = ["둘째 문장이다.", "넷째 문장이다."]
    assert partition_fault(ORIGINAL, first, second) is None
    assert joined(first) == "첫 문장이다. 셋째 문장이다."


def test_a_chunk_with_surrounding_whitespace_still_matches() -> None:
    assert partition_fault(ORIGINAL, ["  첫 문장이다. 둘째 문장이다.\n"], ["셋째 문장이다. 넷째 문장이다.  "]) is None


def test_one_part_may_take_the_whole_original_when_the_other_adds_only_explanation() -> None:
    assert partition_fault(ORIGINAL, [ORIGINAL], []) is None


def test_a_dropped_sentence_is_refused_at_the_cursor_with_the_pending_chunk() -> None:
    fault = partition_fault(ORIGINAL, ["첫 문장이다."], ["셋째 문장이다. 넷째 문장이다."])
    assert fault is not None
    assert fault.kind == FAULT_UNMATCHED
    assert fault.cursor == len("첫 문장이다. ")
    assert fault.snippet.startswith("둘째 문장이다.")
    assert (fault.part_index, fault.chunk_index) == (2, 0)
    assert fault.chunk_text == "셋째 문장이다. 넷째 문장이다."
    assert fault.pending == ((2, 0, "셋째 문장이다. 넷째 문장이다."),)


def test_when_both_parts_still_wait_the_fault_shows_both_pending_chunks() -> None:
    fault = partition_fault(ORIGINAL, ["첫 문장이다.", "넷째 문장이다."], ["셋째 문장이다."])
    assert fault is not None and fault.kind == FAULT_UNMATCHED
    assert (fault.part_index, fault.chunk_index) == (1, 1)
    assert fault.pending == ((1, 1, "넷째 문장이다."), (2, 0, "셋째 문장이다."))


def test_a_changed_word_is_refused_not_tolerated() -> None:
    fault = partition_fault(ORIGINAL, ["첫 문장이다.", "둘째 문장이었다."], ["셋째 문장이다. 넷째 문장이다."])
    assert fault is not None and fault.kind == FAULT_UNMATCHED
    assert (fault.part_index, fault.chunk_index) == (1, 1)


def test_text_left_after_all_chunks_is_refused() -> None:
    fault = partition_fault(ORIGINAL, ["첫 문장이다."], ["둘째 문장이다."])
    assert fault is not None
    assert fault.kind == FAULT_TEXT_LEFT
    assert fault.snippet.startswith("셋째 문장이다.")
    assert fault.part_index is None


def test_a_chunk_left_after_the_original_ends_is_refused() -> None:
    fault = partition_fault(ORIGINAL, [ORIGINAL], ["덧붙인 문장."])
    assert fault is not None
    assert fault.kind == FAULT_CHUNK_LEFT
    assert (fault.part_index, fault.chunk_index, fault.chunk_text) == (2, 0, "덧붙인 문장.")


def test_both_parts_matching_at_the_cursor_is_ambiguous_and_refused() -> None:
    fault = partition_fault("같다. 같다.", ["같다."], ["같다."])
    assert fault is not None
    assert fault.kind == FAULT_AMBIGUOUS
    assert fault.cursor == 0


def test_an_empty_chunk_is_refused_before_walking() -> None:
    fault = partition_fault(ORIGINAL, ["첫 문장이다.", "   "], [ORIGINAL])
    assert fault is not None
    assert fault.kind == FAULT_EMPTY_CHUNK
    assert (fault.part_index, fault.chunk_index) == (1, 1)


def test_reordered_chunks_are_not_a_partition() -> None:
    # 임베딩 유사도가 0.967을 주던 순서 바꿈은 글자 검사에서 떨어진다.
    fault = partition_fault(ORIGINAL, ["둘째 문장이다.", "첫 문장이다."], ["셋째 문장이다. 넷째 문장이다."])
    assert fault is not None and fault.kind == FAULT_UNMATCHED and fault.cursor == 0
