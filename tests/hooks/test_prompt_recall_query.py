"""The prompt recall hook's pure core: which parts of a message it searches, how hits are merged.
"""

from __future__ import annotations

import pytest

from lncontextservice.hooks.prompt_recall_query import (
    BLOCK_TITLE,
    PromptRecallHit,
    extract_recall_segments,
    format_prompt_recall_block,
    is_automated_prompt,
    merge_segment_hits,
)

FIRST = "프롬프트 리콜 훅의 분할 규칙을 정하기"
SECOND = "도커 릴레이 허용 목록을 다시 확인하기"
THIRD = "설치기 배선의 상한 값을 맞추기"


@pytest.mark.parametrize("text", [
    "", "  \n", "<task-notification>done</task-notification>",
    "<system-reminder>x</system-reminder>", "<command-name>/clear</command-name>", "<local-command-stdout>x", " /review",
])
def test_automated_turns_are_not_searched(text: str) -> None:
    assert is_automated_prompt(text)
    if text.strip():
        assert extract_recall_segments(text + " and enough further words to pass the length threshold") == ()


def test_a_short_message_is_not_searched_and_white_space_does_not_count() -> None:
    assert extract_recall_segments("네, 진행해 주세요") == ()
    assert extract_recall_segments("가 " * 19) == ()
    assert extract_recall_segments("가 " * 20) == (("가 " * 20).strip(),)


@pytest.mark.parametrize("prompt", [
    f"1. {FIRST}\n2. {SECOND}\n3. {THIRD}",
    f"1. {FIRST} 2. {SECOND} 3. {THIRD}",
    f"1) {FIRST} 2) {SECOND}\n3) {THIRD}",
    f"(1) {FIRST} (2) {SECOND} (3) {THIRD}",
    f"1.{FIRST} 2.{SECOND} 3.{THIRD}",
    f"- {FIRST}\n* {SECOND}\n• {THIRD}",
    f"{FIRST}\n\n{SECOND}\n \n{THIRD}",
])
def test_every_separator_splits_the_same_three_items(prompt: str) -> None:
    assert extract_recall_segments(prompt) == (FIRST, SECOND, THIRD)


@pytest.mark.parametrize("prompt", [
    "ln_context 0.4 판과 Claude Code 2.1.354 판의 차이를 정리해 주세요",
    "python 3.x 와 4.x 에서 도는지 확인하고 알려 주세요",
    "지난번 결정 가운데 3. 항목만 다시 살펴봐 주세요",
])
def test_versions_and_a_single_number_do_not_split(prompt: str) -> None:
    assert extract_recall_segments(prompt) == (prompt,)


def test_numbers_that_go_down_are_not_a_list() -> None:
    prompt = f"항목 7. {FIRST} 그리고 3. {SECOND}"
    assert extract_recall_segments(prompt) == (prompt,)


def test_a_nested_list_does_not_cut_its_item() -> None:
    inner = f"{FIRST} (1) 번호 (2) 불릿"
    assert extract_recall_segments(f"1. {inner} 2. {SECOND}") == (inner, SECOND)
    assert extract_recall_segments(f"1. {inner}\n2. {SECOND}") == (inner, SECOND)


def test_an_inline_item_after_line_start_items_is_its_own_part() -> None:
    assert extract_recall_segments("1. AAAAAAAAAAAA\n2. BBBBBBBBBBBB 3. CCCCCCCCCCCC") == ("A" * 12, "B" * 12, "C" * 12)


def test_a_number_said_inside_an_item_does_not_cut_it() -> None:
    assert extract_recall_segments("1. fix 2. bug\n2. update docs", min_segment_chars=1) == (
        "fix 2. bug", "update docs")
    assert extract_recall_segments(f"1. {FIRST} 2. 번\n2. {SECOND}") == (f"{FIRST} 2. 번", SECOND)


def test_markers_of_mixed_shapes_split_only_when_they_count_one_by_one() -> None:
    assert extract_recall_segments("1. abcdefghij 2) klmnopqrst") == ()
    assert extract_recall_segments(f"1. {FIRST} 2) {SECOND} (3) {THIRD}") == (FIRST, SECOND, THIRD)
    for prompt in (f"1. {FIRST} 3) {SECOND}", f"2. {FIRST} 1) {SECOND}", f"1. {FIRST} (1) {SECOND}"):
        assert extract_recall_segments(prompt) == (prompt,)


def test_mixed_shapes_that_count_one_by_one_win_over_one_shape_with_a_gap() -> None:
    assert extract_recall_segments("1. abcdefghij 2) klmnopqrst 3. uvwxyzabcd") == ()
    assert extract_recall_segments(f"1. {FIRST} 2) {SECOND} 3. {THIRD}") == (FIRST, SECOND, THIRD)


def test_one_shape_with_a_gap_is_still_a_list() -> None:
    assert extract_recall_segments("1. AAAAAAAAAAAA\n3. CCCCCCCCCCCC") == ("A" * 12, "C" * 12)
    assert extract_recall_segments(f"1. {FIRST} 3. {SECOND} (7) 번") == (FIRST, f"{SECOND} (7) 번")


def test_numbers_that_repeat_are_not_a_list() -> None:
    prompt = f"1. {FIRST} 2. {SECOND} 2. {THIRD}"
    assert extract_recall_segments(prompt) == (prompt,)


def test_short_items_are_dropped_and_never_replaced_by_the_whole_message() -> None:
    assert extract_recall_segments(f"1. 네. 2. {SECOND}") == (SECOND,)
    assert extract_recall_segments("1. 네. 2. 추천대로. 3. 좋아요. 4. 그대로. 5. 진행해요.") == ()
    assert extract_recall_segments("- 네 좋아요\n- 추천대로 해요\n- 그건 다음에요") == ()


def test_the_text_before_the_list_is_searched_after_the_items() -> None:
    assert extract_recall_segments(f"{THIRD}\n1. {FIRST}\n2. {SECOND}") == (FIRST, SECOND, THIRD)


def test_duplicates_the_cap_and_the_cut() -> None:
    assert extract_recall_segments(f"1. {FIRST}\n2. {FIRST.replace(' ', '  ')}\n3. {SECOND}") == (FIRST, SECOND)
    many = "\n".join(f"{number}. {FIRST} {number}번째" for number in range(1, 8))
    assert len(extract_recall_segments(many)) == 4
    assert len(extract_recall_segments("긴" * 900)[0]) == 500


def _hits(*numbers: int, excerpt: str = "본문") -> list[PromptRecallHit]:
    return [PromptRecallHit(number, "concept", f"요지 {number}", excerpt) for number in numbers]


def test_the_merge_takes_turns_between_the_parts() -> None:
    merged = merge_segment_hits([_hits(1, 2, 3, 4, 5, 6), _hits(11), _hits(21, 22)])
    assert [(hit.node_no, hit.segment_index) for hit in merged] == [(1, 0), (11, 1), (21, 2), (2, 0), (22, 2)]


def test_the_merge_passes_over_excluded_and_repeated_nodes() -> None:
    merged = merge_segment_hits([_hits(1, 2, 3), _hits(2, 3, 4)], excluded_nos={1})
    assert [hit.node_no for hit in merged] == [2, 3, 4]


def test_the_merge_makes_one_line_excerpts_and_the_block_stays_within_its_length() -> None:
    long = [_hits(number, excerpt="가\n나 " * 400)[0] for number in range(1, 9)]
    merged = merge_segment_hits([long], max_hits=8, max_chars=1200, excerpt_chars=100)
    assert merged and all(len(hit.excerpt) <= 100 and "\n" not in hit.excerpt for hit in merged)
    assert merged[0].excerpt.endswith("…")
    assert len(merged) < 8 and len(format_prompt_recall_block(merged)) <= 1200


def test_the_merge_counts_the_item_marks_of_parts_that_were_not_searched() -> None:
    whole = len(format_prompt_recall_block(_hits(1), segment_count=2))
    for limit, taken in ((whole, 1), (whole - 1, 0)):
        merged = merge_segment_hits([_hits(1)], max_chars=limit, segment_count=2)
        assert len(merged) == taken and len(format_prompt_recall_block(merged, segment_count=2)) <= limit
    assert len(merge_segment_hits([_hits(1)], max_chars=whole - 1)) == 1  # one part alone has no marks


def test_the_block_names_each_node_and_the_part_it_answers() -> None:
    assert format_prompt_recall_block([]) == ""
    one = format_prompt_recall_block(_hits(7))
    assert one.startswith(BLOCK_TITLE) and "get_nodes" in one and "[item" not in one
    assert one.splitlines()[1] == "- #7 [concept] 요지 7 — 본문"
    several = format_prompt_recall_block(merge_segment_hits([_hits(7), _hits(8, excerpt="")]), segment_count=2)
    assert several.splitlines()[1:] == ["- [item 1] #7 [concept] 요지 7 — 본문", "- [item 2] #8 [concept] 요지 8"]
