"""접힘 마커 — 사람이 읽는 문면과 기계가 읽는 칸.

과녁 다섯: **문면 셋이 각자 되읽는 길을 적는다** · **번호가 없으면 없다고
적는다**(빈 목록을 숨기지 않는다) · **기계 칸의 이름은 안 바뀐다**
(지난 판이 심은 칸을 이번 판이 못 읽으면 흡수의 사슬이 끊긴다) · **칸이 문자열로
돌아와도 읽는다** · **흡수는 합집합이다**.
"""

from __future__ import annotations

import pytest

from lncontext.window.fold_marker import (
    FOLD_ITEMS_KEY,
    FOLD_MARK_KEY,
    LEGACY_MARKER_ROLE,
    MARKER_PREFIX,
    MARKER_ROLE,
    FoldMarker,
)


@pytest.mark.parametrize("kind", ["segment", "search", "revision"])
@pytest.mark.parametrize("numbers", [[], [7, 12]])
def test_fold_annotation_is_valid_inside_a_conversation(kind, numbers) -> None:
    marker = getattr(FoldMarker, kind)(numbers)
    messages = [
        {"role": "system", "content": "Instructions"},
        {"role": "user", "content": "Earlier work"},
        marker,
        {"role": "user", "content": "Continue"},
    ]
    # The serving template rejects any system message after the first one.
    assert all(msg["role"] != "system" for msg in messages[1:])
    assert marker["role"] == "assistant"
    assert FoldMarker.is_marker(marker)
    assert FoldMarker.numbers_in(marker) == tuple(numbers)


def test_기계_칸의_이름은_안_바뀐다() -> None:
    """지난 판의 칸을 못 읽으면 번호 흡수의 사슬이 조용히 끊긴다."""
    assert FOLD_MARK_KEY == "_ln_context_documentation_fold"
    assert FOLD_ITEMS_KEY == "_ln_context_folded_items"


def test_구간_마커는_번호와_되읽는_길을_적는다() -> None:
    marker = FoldMarker.segment([500, 421])

    assert marker["role"] == MARKER_ROLE
    assert marker[FOLD_MARK_KEY] is True
    assert marker[FOLD_ITEMS_KEY] == [421, 500]
    assert marker["content"] == (
        "[ln_context] This stretch was work on the branch of nodes 421, 500, "
        "so it is folded. Read it back with get_nodes."
    )


def test_탐색_마커는_같은_질의도_길로_적는다() -> None:
    marker = FoldMarker.search([7])

    assert marker["content"] == (
        "[ln_context] A search result is folded. It carried nodes 7. Read it "
        "back with get_nodes, or repeat the same query."
    )
    assert marker[FOLD_ITEMS_KEY] == [7]


def test_판_변경_마커는_그_뒤_판이_바뀌었다고_적는다() -> None:
    marker = FoldMarker.revision([421])

    assert marker["content"] == (
        "[ln_context] Nodes 421 have been revised since. Read them back with "
        "get_nodes."
    )


def test_번호가_없으면_없다고_적는다() -> None:
    """«번호가 안 보이는 것»과 «번호가 없는 것»은 다른 상태다."""
    assert "carried no node numbers" in str(
        FoldMarker.segment([])["content"]
    )
    assert FoldMarker.segment([])[FOLD_ITEMS_KEY] == []
    assert "A node shown here" in str(FoldMarker.revision([])["content"])
    assert "It carried nodes" not in str(FoldMarker.search([])["content"])


def test_칸이_문자열로_돌아와도_읽는다() -> None:
    """호스트의 저장·복원을 지나며 모양이 바뀌는 경우가 있다."""
    assert FoldMarker.numbers_of(["421", 500, True, "가"]) == (421, 500)
    assert FoldMarker.numbers_of("리스트가 아님") == ()
    assert FoldMarker.numbers_of(None) == ()


def test_마커가_아닌_메시지는_번호를_안_나른다() -> None:
    assert FoldMarker.is_marker({"role": "user", "content": "말"}) is False
    assert FoldMarker.numbers_in({"role": "user"}) == ()


def test_흡수는_합집합이다() -> None:
    assert FoldMarker.absorbed([421], (500, 421), []) == (421, 500)


# ------------------------------------------------------------ 옛 역할의 이행


def _legacy(kind: str, numbers: list) -> dict:
    """앞선 판이 system 으로 나른 마커 — 기계 칸까지 그대로."""
    marker = getattr(FoldMarker, kind)(numbers)
    marker["role"] = LEGACY_MARKER_ROLE
    return marker


def test_only_verifiable_markers_move_from_the_legacy_role() -> None:
    """기계 칸이 있거나 문면이 정확히 맞는 system 마커만 assistant 가 된다."""
    stripped = {"role": "system", "content": FoldMarker.search_text([4, 9])}  # 칸이 벗겨진 마커
    instruction = {"role": "system", "content": "You are a careful assistant."}
    lookalike = {"role": "system", "content": MARKER_PREFIX + "something else entirely"}
    trailing = {"role": "system", "content": FoldMarker.segment_text([1]) + " and more"}
    messages = [
        instruction,
        {"role": "user", "content": "a"},
        _legacy("segment", [1, 2]),
        stripped,
        lookalike,
        trailing,
        _legacy("revision", []),
        {"role": "user", "content": "b"},
    ]

    migrated, changed = FoldMarker.migrated_roles(messages)

    assert changed == 3
    assert [msg["role"] for msg in migrated] == [
        "system", "user", "assistant", "assistant", "system", "system", "assistant", "user",
    ]
    assert migrated[2][FOLD_ITEMS_KEY] == [1, 2]  # 기계 칸은 그대로다
    assert messages[2]["role"] == LEGACY_MARKER_ROLE  # 원 리스트는 안 건드린다
    assert FoldMarker.is_marker_text(FoldMarker.segment_text([10, 11, 12]))
    assert not FoldMarker.is_marker_text(FoldMarker.segment_text([10]) + "\n")


def test_the_engine_migrates_stored_markers_in_every_compression() -> None:
    """저장된 세션의 system 마커가 압축 출력에서 user·system·user 로 남지 않는다."""
    from lncontext.window.compression_engine import WindowCompressionEngine

    engine = WindowCompressionEngine()
    window = [
        {"role": "system", "content": "Instructions"},
        {"role": "user", "content": "earlier"},
        _legacy("segment", [7]),
        {"role": "user", "content": "now"},
    ]

    result = engine.compress(window, context_length=32768, actual_tokens=100)

    roles = [msg["role"] for msg in result]
    assert "system" not in roles[1:]
    assert roles[0] == "system"
    assert any(FoldMarker.is_marker(msg) and msg["role"] == MARKER_ROLE for msg in result)
    assert window[2]["role"] == LEGACY_MARKER_ROLE
