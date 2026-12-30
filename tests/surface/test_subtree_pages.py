"""get_subtree의 출력 예산과 재개 좌표.

과녁: 작은 ``char_max`` 로 페이지를 끝까지 이으면 전량 순회의 행과 **정확히 같은
집합**(중복 0·누락 0)이 나오고, 각 페이지의 직렬화 결과가 예산 안이다. 좌표는
트리가 바뀌면 START_OVER(``tree_changed``), 손대면 FIX_ARGUMENT(``cursor_text``)로
거절된다. 커서 없는 호출은 첫 페이지다.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

import pytest
from surface_stage import BEHAVIOUR, CONCEPT, STRUCTURE, SurfaceStage

from lncontext.interface_text import (
    REASON_TREE_CHANGED,
    REFUSAL_FIX_ARGUMENT,
    REFUSAL_START_OVER,
    STOP_CHAR_MAX_REACHED,
    STOP_NODE_MAX_REACHED,
)
from lncontext.body.tree_state_watermark import TreeStateWatermark
from lncontextservice.surface.subtree_cursor import (
    CursorUnreadable,
    SubtreeCursor,
    SubtreeCursorCodec,
    SubtreeQuery,
)
from lncontextservice.surface.surface_settings import TREE_MAX_CHARS

SMALL = 1_000


def _size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def _forest(stage: SurfaceStage) -> int:
    """컨셉 하나 아래 하위 컨셉 둘, 각각 설계 여섯, 그 중 넷 아래 동작 둘씩 — 한 페이지에
    안 든다. 같은 stage 자식은 여덟까지라 설계 열둘을 두 갈래로 나눈다."""
    concept = stage.number_of("페이지 컨셉", CONCEPT)
    halves = [
        stage.number_of(f"페이지 하위 컨셉 {half}", CONCEPT, concept)
        for half in range(2)
    ]
    for index in range(12):
        design = stage.number_of(
            f"페이지 설계 {index} — 요지를 조금 길게 적어 한 행이 제법 크다",
            STRUCTURE,
            halves[index // 6],
        )
        if index % 3 == 0:
            for leaf in range(2):
                stage.number_of(
                    f"페이지 동작 {index}-{leaf}", BEHAVIOUR, design
                )
    return concept


def _pages(
    stage: SurfaceStage, payload: Dict[str, Any]
) -> List[Dict[str, Any]]:
    """커서를 따라 끝까지 — 각 페이지의 result 전량."""
    pages: List[Dict[str, Any]] = []
    asked = dict(payload)
    for _ in range(200):
        answer = stage.read.get_subtree(asked)
        assert answer["ok"], answer
        result = answer["result"]
        pages.append(result)
        if "next_cursor_text" not in result:
            return pages
        asked = {"cursor_text": result["next_cursor_text"]}
    raise AssertionError("the pages never ended")


def _fault(answer: Dict[str, Any]) -> Dict[str, Any]:
    assert not answer["ok"], answer
    fault = answer["rejection"]["faults"][0]
    assert isinstance(fault, dict)
    return fault


def _numbers(pages: List[Dict[str, Any]]) -> List[int]:
    return [row["node_no"] for page in pages for row in page["rows"]]


def test_small_pages_union_equals_the_whole_walk_exactly(
    stage: SurfaceStage,
) -> None:
    concept = _forest(stage)
    whole = stage.read.get_subtree({"subtree_root_no": concept})
    assert whole["ok"], whole
    assert whole["result"]["complete_flag"] is True
    assert "next_cursor_text" not in whole["result"]
    assert "stop_reason_tag" not in whole["result"]
    expected = [row["node_no"] for row in whole["result"]["rows"]]
    assert len(expected) == 1 + 2 + 12 + 8

    pages = _pages(stage, {"subtree_root_no": concept, "char_max": SMALL})

    assert len(pages) > 3
    numbers = _numbers(pages)
    assert len(numbers) == len(set(numbers)), "no row twice"
    assert sorted(numbers) == sorted(expected), "no row lost"
    for page in pages[:-1]:
        assert page["complete_flag"] is False
        assert page["stop_reason_tag"] == STOP_CHAR_MAX_REACHED
        assert page["rows"], "every page moves the walk on"
    assert pages[-1]["complete_flag"] is True
    for page in pages:
        assert _size(page) <= SMALL, _size(page)
    # 훑은 수는 페이지가 나눠 가진다 — 합이 전량 순회의 훑은 수다.
    assert sum(page["surveyed_count"] for page in pages) == (
        whole["result"]["surveyed_count"]
    )


def test_pages_joined_follow_the_walk_order(stage: SurfaceStage) -> None:
    """페이지를 이으면 너비 우선 순서다 — 깊이가 페이지를 거슬러 줄지 않는다."""
    concept = _forest(stage)
    pages = _pages(stage, {"subtree_root_no": concept, "char_max": SMALL})
    for earlier, later in zip(pages, pages[1:]):
        assert max(row["depth"] for row in earlier["rows"]) <= min(
            row["depth"] for row in later["rows"]
        )


def test_the_cursorless_call_is_the_first_page(stage: SurfaceStage) -> None:
    concept = _forest(stage)
    first = stage.read.get_subtree(
        {"subtree_root_no": concept, "char_max": SMALL}
    )
    again = stage.read.get_subtree(
        {"subtree_root_no": concept, "char_max": SMALL}
    )
    assert first["ok"] and again["ok"]
    assert first["result"]["rows"] == again["result"]["rows"]
    assert first["result"]["complete_flag"] is False
    assert first["result"]["next_cursor_text"] == (
        again["result"]["next_cursor_text"]
    )


def test_a_filtered_walk_pages_to_the_same_rows(stage: SurfaceStage) -> None:
    concept = _forest(stage)
    whole = stage.read.get_subtree(
        {"subtree_root_no": concept, "state_tags": ["open"]}
    )
    expected = sorted(row["node_no"] for row in whole["result"]["rows"])
    pages = _pages(
        stage,
        {"subtree_root_no": concept, "state_tags": ["open"], "char_max": SMALL},
    )
    assert sorted(_numbers(pages)) == expected


def test_node_max_cuts_the_whole_walk_not_each_page(
    stage: SurfaceStage,
) -> None:
    """노드 상한은 열거 전체의 상한이다 — 마지막 페이지가 node_max_reached를 말하고
    좌표를 싣지 않는다(이을 곳이 없다)."""
    concept = _forest(stage)
    whole = stage.read.get_subtree({"subtree_root_no": concept, "node_max": 9})
    assert whole["result"]["complete_flag"] is False
    assert whole["result"]["stop_reason_tag"] == STOP_NODE_MAX_REACHED
    assert "next_cursor_text" not in whole["result"]
    expected = sorted(row["node_no"] for row in whole["result"]["rows"])
    assert len(expected) == 9

    pages = _pages(
        stage, {"subtree_root_no": concept, "node_max": 9, "char_max": SMALL}
    )
    assert len(pages) > 1
    assert sorted(_numbers(pages)) == expected
    assert pages[-1]["stop_reason_tag"] == STOP_NODE_MAX_REACHED
    assert pages[-1]["complete_flag"] is False
    assert all(
        page["stop_reason_tag"] == STOP_CHAR_MAX_REACHED for page in pages[:-1]
    )


def test_a_tree_change_between_pages_asks_to_start_over(
    stage: SurfaceStage,
) -> None:
    concept = _forest(stage)
    first = stage.read.get_subtree(
        {"subtree_root_no": concept, "char_max": SMALL}
    )
    cursor = first["result"]["next_cursor_text"]

    stage.number_of("사이에 선 설계", STRUCTURE, concept)

    fault = _fault(stage.read.get_subtree({"cursor_text": cursor}))
    assert fault["code"] == REFUSAL_START_OVER
    assert fault["reason_tag"] == REASON_TREE_CHANGED
    # 응대: 좌표 없이 첫 페이지부터 — 새 노드까지 전부 나온다.
    pages = _pages(stage, {"subtree_root_no": concept, "char_max": SMALL})
    assert len(_numbers(pages)) == 1 + 2 + 13 + 8


def test_a_write_elsewhere_between_pages_is_a_tree_change_too(
    stage: SurfaceStage,
) -> None:
    """세대는 저장소 전체의 사건 끝이다 — 기점 밖의 쓰기도 좌표를 낡게 한다
    (보수적인 쪽: 거짓 재개보다 불필요한 재시작이 낫다)."""
    concept = _forest(stage)
    first = stage.read.get_subtree(
        {"subtree_root_no": concept, "char_max": SMALL}
    )
    cursor = first["result"]["next_cursor_text"]
    other = stage.number_of("다른 컨셉", CONCEPT)
    stage.number_of("다른 설계", STRUCTURE, other)
    fault = _fault(stage.read.get_subtree({"cursor_text": cursor}))
    assert fault["code"] == REFUSAL_START_OVER


@pytest.mark.parametrize(
    "tamper",
    [
        lambda text: text[:-2] + ("AA" if text[-2:] != "AA" else "BB"),
        lambda text: "x" + text,
        lambda text: text.split(".")[0],
        lambda text: "not a cursor",
        lambda text: text.replace(".", ".."),
    ],
    ids=["signature", "body", "no_signature", "garbage", "separator"],
)
def test_a_tampered_cursor_is_refused_as_an_argument(
    stage: SurfaceStage, tamper: Any
) -> None:
    concept = _forest(stage)
    first = stage.read.get_subtree(
        {"subtree_root_no": concept, "char_max": SMALL}
    )
    fault = _fault(
        stage.read.get_subtree(
            {"cursor_text": tamper(first["result"]["next_cursor_text"])}
        )
    )
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "cursor_text"


def test_char_max_below_one_thousand_is_refused(stage: SurfaceStage) -> None:
    concept = _forest(stage)
    fault = _fault(
        stage.read.get_subtree({"subtree_root_no": concept, "char_max": 999})
    )
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "char_max"
    assert fault["actual"] == 999

    over = _fault(
        stage.read.get_subtree(
            {"subtree_root_no": concept, "char_max": TREE_MAX_CHARS + 1}
        )
    )
    assert over["argument_name"] == "char_max"
    assert over["expected"] == {"min": 1_000, "max": TREE_MAX_CHARS}


def test_query_arguments_with_a_cursor_must_match_it(
    stage: SurfaceStage,
) -> None:
    """같은 인자를 되풀이하는 것은 된다 — 다른 값은 그 인자를 고치라는 거절이다."""
    concept = _forest(stage)
    first = stage.read.get_subtree(
        {"subtree_root_no": concept, "char_max": SMALL}
    )
    cursor = first["result"]["next_cursor_text"]

    repeated = stage.read.get_subtree(
        {"subtree_root_no": concept, "char_max": SMALL, "cursor_text": cursor}
    )
    assert repeated["ok"], repeated

    fault = _fault(
        stage.read.get_subtree(
            {"subtree_root_no": concept, "char_max": 2_000, "cursor_text": cursor}
        )
    )
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "char_max"
    assert fault["expected"] == SMALL
    assert fault["actual"] == 2_000


def test_the_whole_forest_pages_too(stage: SurfaceStage) -> None:
    """기점 없는 «뿌리 목록»도 같은 문법으로 나뉜다."""
    for index in range(8):
        stage.number_of(f"뿌리 곁 컨셉 {index}", CONCEPT)
    whole = stage.read.get_subtree({})
    expected = sorted(row["node_no"] for row in whole["result"]["rows"])
    pages = _pages(stage, {"char_max": SMALL})
    assert sorted(_numbers(pages)) == expected


# ------------------------------------------------------------ 봉인기 단위


def _cursor(position: int = 7) -> SubtreeCursor:
    return SubtreeCursor(
        query=SubtreeQuery(
            root_no=12,
            state_tags=("open",),
            depth_max=None,
            node_max=500,
            char_max=1_000,
        ),
        generation=TreeStateWatermark(
            birth=10, migration_seq=2, parallel_seq=3
        ),
        position=position,
    )


def _codecs() -> Tuple[SubtreeCursorCodec, SubtreeCursorCodec, SubtreeCursorCodec]:
    key = b"k" * 32
    return (
        SubtreeCursorCodec(key, "/store/a.sqlite3"),
        SubtreeCursorCodec(key, "/store/b.sqlite3"),
        SubtreeCursorCodec(b"j" * 32, "/store/a.sqlite3"),
    )


def test_a_cursor_round_trips_through_its_own_codec() -> None:
    codec, _, _ = _codecs()
    assert codec.opened(codec.sealed(_cursor())) == _cursor()


def test_a_cursor_from_another_store_or_lifetime_does_not_open() -> None:
    """다른 저장소 binding · 다른 서버 수명(키)의 좌표는 서명에서 떨어진다."""
    codec, other_store, other_lifetime = _codecs()
    text = codec.sealed(_cursor())
    with pytest.raises(CursorUnreadable):
        other_store.opened(text)
    with pytest.raises(CursorUnreadable):
        other_lifetime.opened(text)


def test_many_real_followups_fit_and_remain_retrievable(stage: SurfaceStage) -> None:
    from test_reflection_followup_surface import _commit_followup, _reflection

    reflection = _reflection(stage)
    top = stage.number_of("후속 설계 묶음", CONCEPT)
    # 같은 stage 자식은 여덟까지라 후속 설계를 묶음 두 층으로 나눠 단다.
    middles: List[int] = []
    homes: List[int] = []
    followups = []
    for index in range(180):
        if index % 8 == 0:
            if len(homes) % 8 == 0:
                middles.append(stage.number_of(f"후속 중간 {len(middles)}", CONCEPT, top))
            homes.append(stage.number_of(f"후속 자리 {len(homes)}", CONCEPT, middles[-1]))
        committed = _commit_followup(stage, reflection, parent=homes[-1])
        assert committed["ok"], committed
        followups.append(committed["result"]["node_no"])
    answer = stage.read.get_subtree(
        {"subtree_root_no": reflection, "char_max": SMALL}
    )
    assert answer["ok"], answer
    page = answer["result"]
    assert _size(page) <= SMALL
    assert page["complete_flag"] is True
    row = page["rows"][0]
    assert row["close_basis"] == "followup"
    assert row["state_tag"] == "resolved"
    assert row["followup_count"] == 180
    assert "followup_nos" not in row
    assert "followup_nos" in row["omitted_fields"]
    assert row["next_tool"] == "get_nodes"
    reread = stage.read.get_nodes({"node_nos": [row["node_no"]]})
    assert reread["ok"], reread
    assert reread["result"]["entries"][0]["item"]["node_state"]["followup_nos"] == followups


def test_extreme_row_details_fit_between_pages(stage: SurfaceStage, monkeypatch: Any) -> None:
    from dataclasses import replace
    from lncontext.body.hierarchy_traversal import HierarchyTraversal

    concept = _forest(stage)
    original = HierarchyTraversal._row

    def huge_row(self: Any, walked: Any) -> Any:
        row = original(self, walked)
        if row is None:
            return row
        return replace(
            row, gist=('한글🙂"\\\n' * 100),
            followup_nos=tuple(range(10_000)), close_basis="followup",
            anomalies=("cycle",) * 500,
        )

    monkeypatch.setattr(HierarchyTraversal, "_row", huge_row)
    pages = _pages(stage, {"subtree_root_no": concept, "char_max": SMALL})
    numbers = _numbers(pages)
    assert len(numbers) == len(set(numbers)) == 23
    for page in pages:
        assert _size(page) <= SMALL
        assert page["rows"]
        row = page["rows"][0]
        assert row["followup_count"] == 10_000
        assert row["anomaly_count"] == 500
        assert row["close_basis"] == "followup"
        assert {"summary_text", "followup_nos", "anomalies"} <= set(row["omitted_fields"])
    assert pages[-1]["complete_flag"] is True


def test_minimal_page_overflow_is_an_explicit_argument_refusal(stage: SurfaceStage, monkeypatch: Any) -> None:
    from lncontextservice.surface.subtree_cursor import SubtreeCursorCodec

    concept = _forest(stage)
    monkeypatch.setattr(SubtreeCursorCodec, "sealed", lambda *_: "x" * 2_000)
    fault = _fault(stage.read.get_subtree({"subtree_root_no": concept, "char_max": SMALL}))
    assert fault["code"] == REFUSAL_FIX_ARGUMENT
    assert fault["argument_name"] == "char_max"
    assert fault["expected"]["min"] > SMALL
    assert fault["actual"] == SMALL


def test_page_anomalies_are_counted_when_details_are_omitted(stage: SurfaceStage, monkeypatch: Any) -> None:
    from dataclasses import replace
    from lncontext.body.hierarchy_traversal import HierarchyTraversal

    concept = stage.number_of('한글🙂"\\' * 20, CONCEPT)
    original = HierarchyTraversal._step

    def marked(self: Any, position: int, walked: Any) -> Any:
        return replace(original(self, position, walked), anomalies=("cycle",) * 1_000)

    monkeypatch.setattr(HierarchyTraversal, "_step", marked)
    answer = stage.read.get_subtree({"subtree_root_no": concept, "char_max": SMALL})
    assert answer["ok"], answer
    page = answer["result"]
    assert _size(page) <= SMALL
    assert page["complete_flag"] is True
    assert page["anomaly_count"] == 1_000
    assert page["omitted_fields"] == ["anomalies"]
    assert "anomalies" not in page
    assert page["next_tool"] == "get_subtree"
    assert page["rows"][0]["summary_text"] == '한글🙂"\\' * 20
