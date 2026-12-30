"""항목 좌표 포트 — **전체 성공 아니면 불가**, 그리고 **부류는 저장소 없이도**.

과녁 여섯: **부류 표는 접근점·탐색·일반을 가른다** · **부류는 저장소가 없어도
답한다**(접근점 면제와 탐색 마커가 저장소 부재에도 서야 한다) · **불가는 부분
좌표를 안 낸다** · **사슬은 가까운 순으로 루트까지이고 자기는 뺀다** · **물러남은
후계의 자리로 걷는다** · **삭제됨과 미상은 사슬도 판 수도 없다**.
"""

from __future__ import annotations

import pytest

from lncontext.window.item_coordinate_port import (
    ITEM_DELETED,
    ITEM_LIVING,
    ITEM_SUPERSEDED,
    ITEM_UNKNOWN,
    REASON_NOT_RECORDED,
    TOOL_ACCESS,
    TOOL_GENERAL,
    TOOL_SEARCH,
    InMemoryItemCoordinatePort,
    ItemCoordinateAnswer,
    UnavailableItemCoordinatePort,
)


# ------------------------------------------------------------------ 부류


# ★이 표가 아는 것은 **은퇴한 옛 이름**뿐이다 — 지금 열려 있는
# 문의 부류는 표면 카탈로그의 부류 열이 답하고, 창에 남아 있는 옛 전사만이
# 이 이름들을 나른다.
@pytest.mark.parametrize(
    "name",
    [
        "pinpoint",
        "register_reserved_item",
        "register_edited_item",
        "register_item",
        "modify_item",
        "supersede_with_existing",
        "relocate_item",
        "delete_item",
    ],
)
def test_옛_접근점은_번호를_지목한_문들이다(name: str) -> None:
    assert UnavailableItemCoordinatePort("없음").classify_tool(name) == (
        TOOL_ACCESS
    )


@pytest.mark.parametrize(
    "name",
    ["recall", "hierarchy", "link_graph", "history", "recent_activity",
     "reserve_item"],
)
def test_옛_탐색은_질의로_재현되는_스냅샷들이다(name: str) -> None:
    assert UnavailableItemCoordinatePort("없음").classify_tool(name) == (
        TOOL_SEARCH
    )


@pytest.mark.parametrize(
    "name",
    [
        "export_backup",
        "cancel_reservation",
        "version",
        # 지금 열려 있는 이름들은 이 표 밖이라 «표 밖 = 일반» 규칙이 답한다.
        "export_to_backup",
        "discard_draft",
        "bash",
        "",
    ],
)
def test_번호를_안_나르는_문은_일반_도구다(name: str) -> None:
    """백업 문은 좌표를 못 만든다 — 경계이던 종전 규칙은 사라졌다."""
    assert UnavailableItemCoordinatePort("없음").classify_tool(name) == (
        TOOL_GENERAL
    )


def test_부류는_저장소가_없어도_답한다() -> None:
    """부류 표가 저장소 밖에 사는 이유 — 접근점 면제는 부재에도 서야 한다."""
    port = UnavailableItemCoordinatePort("저장소 없음")

    assert port.coordinates([421]).available is False
    assert port.classify_tool("pinpoint") == TOOL_ACCESS


# ------------------------------------------------------------------ 좌표


def test_불가는_부분_좌표를_안_낸다() -> None:
    answer = UnavailableItemCoordinatePort("연결 실패").coordinates([1, 2])

    assert answer.available is False
    assert answer.reason == "연결 실패"
    assert answer.coordinate(1) is None
    assert answer.resolved_numbers() == ()


def test_사슬은_가까운_순으로_루트까지고_자기는_뺀다() -> None:
    port = InMemoryItemCoordinatePort({500: 400, 400: 300, 300: None})

    coordinate = port.coordinates([500]).coordinate(500)

    assert coordinate is not None
    assert coordinate.status == ITEM_LIVING
    assert coordinate.chain == (400, 300)
    assert coordinate.walk() == (500, 400, 300)


def test_물러남은_후계의_자리로_걷는다() -> None:
    """물러난 번호는 계층에 없다 — 그 자리를 물려받은 것이 후계다."""
    port = InMemoryItemCoordinatePort(
        {500: 300, 300: None}, superseded={421: 500}
    )

    coordinate = port.coordinates([421]).coordinate(421)

    assert coordinate is not None
    assert coordinate.status == ITEM_SUPERSEDED
    assert coordinate.successor == 500
    assert coordinate.walk() == (500, 300)


def test_삭제됨과_미상은_사슬도_판_수도_없다() -> None:
    port = InMemoryItemCoordinatePort({300: None}, deleted=[9])

    answer = port.coordinates([9, 77])

    deleted = answer.coordinate(9)
    unknown = answer.coordinate(77)
    assert deleted is not None and deleted.status == ITEM_DELETED
    assert unknown is not None and unknown.status == ITEM_UNKNOWN
    for coordinate in (deleted, unknown):
        assert coordinate.chain == ()
        assert coordinate.revision_count is None
        assert coordinate.walk() == ()
        assert coordinate.resolvable() is False
    assert answer.resolved_numbers() == ()


def test_판_수는_현행에만_실린다() -> None:
    port = InMemoryItemCoordinatePort({421: None}, revisions={421: 4})

    coordinate = port.coordinates([421]).coordinate(421)

    assert coordinate is not None
    assert coordinate.revision_count == 4


def test_순환_부모는_한_바퀴에서_끊는다() -> None:
    """가짜라도 무한 루프로 시험을 멈추게 하지 않는다."""
    port = InMemoryItemCoordinatePort({1: 2, 2: 1})

    coordinate = port.coordinates([1]).coordinate(1)

    assert coordinate is not None
    assert coordinate.chain == (2,)


def test_답은_성공이거나_불가이고_그_사이가_없다() -> None:
    ok = ItemCoordinateAnswer.of({})
    bad = ItemCoordinateAnswer.unavailable("")

    assert ok.available is True and ok.reason == ""
    assert bad.available is False and bad.reason == REASON_NOT_RECORDED
