"""접근점 구간 표 — 창을 여닫는 뼈대와 그 좌표.

과녁: **접근점 그룹은 인접성으로 묶이고 섞여도 접근점이다** · **번호는 인자·결과·
옛 마커 셋에서 줍는다** · **판 수는 번호와 함께 줍는다** · **쓰기는 앞 구간을
닫고 pinpoint는 뒤 구간을 연다** · **살아 있는 가지는 마지막 접근점의 사슬이다** ·
**거리는 그 사슬까지의 걸음이고 물러남은 후계로 걷는다** · **삭제됨·미상뿐인
구간은 거리가 없다** · **접근점이 없으면 표가 비고 포트를 안 부른다** · **포트가
불가면 좌표 없이 선다**.
"""

from __future__ import annotations

import logging

import pytest

from lncontext.window.access_segment_table import (
    GROUP_PINPOINT,
    GROUP_WRITE,
    AccessSegmentTable,
)
from lncontext.window.fold_marker import FoldMarker
from lncontext.window.message_ordinal import stamp_ordinals
from window_stage import (
    assistant,
    deferred,
    fake_port,
    formatter,
    modify_call,
    pinpoint_call,
    pinpoint_result,
    read_call,
    recall_call,
    recall_result,
    register_call,
    register_result,
    tool_result,
    unavailable_port,
    user,
)


def _table(messages: list, port=None) -> AccessSegmentTable:
    stamp_ordinals(messages)
    return AccessSegmentTable.of(
        messages, formatter(), port if port is not None else fake_port({})
    )


# ------------------------------------------------------------------ 그룹


def test_접근점_그룹은_호출과_인접_결과로_묶인다() -> None:
    messages = [
        user("가"),
        assistant("읽는다", calls=[pinpoint_call([421])]),
        pinpoint_result(items=[(421, 3)]),
        user("나"),
    ]

    table = _table(messages, fake_port({421: None}))

    (group,) = table.groups()
    assert group.kind() == GROUP_PINPOINT
    assert group.ordinals() == (1, 2)
    assert group.numbers() == (421,)
    assert group.revision_of(421) == 3


def test_다른_도구가_섞여도_그룹_전체가_접근점이다() -> None:
    """원자성이 부류보다 강하다 — 반쪽 그룹을 남기는 쪽이 언제나 더 나쁘다."""
    messages = [
        assistant(
            "같이 부른다",
            calls=[read_call("/a.py", "c1"), pinpoint_call([421], "p1")],
        ),
        tool_result("c1", "본문"),
        pinpoint_result("p1", [(421, 1)]),
    ]

    table = _table(messages, fake_port({421: None}))

    (group,) = table.groups()
    assert group.ordinals() == (0, 1, 2)


def test_pinpoint와_쓰기를_같이_부른_그룹은_쓰기다() -> None:
    messages = [
        assistant(
            "읽고 눕힌다",
            calls=[pinpoint_call([421], "p1"), register_call(call_id="r1")],
        ),
        register_result("r1", item_no=500),
    ]

    table = _table(messages, fake_port({421: None, 500: None}))

    assert table.groups()[0].kind() == GROUP_WRITE


def test_탐색_그룹은_접근점이_아니다() -> None:
    """질의 하나에 여러 가지의 히트가 섞여 오므로 눈금이 흐려진다."""
    messages = [
        assistant("찾는다", calls=[recall_call()]),
        recall_result(numbers=[7, 8, 9]),
    ]

    table = _table(messages)

    assert table.groups() == ()
    assert table.is_empty() is True


def test_번호는_인자에서도_줍는다() -> None:
    """결과가 없어도(앞선 층이 접었어도) 좌표가 선다."""
    messages = [assistant("고친다", calls=[modify_call(421)])]

    table = _table(messages, fake_port({421: None}))

    assert table.groups()[0].numbers() == (421,)


# ------------------------------------------------------ 지연 도구 껍질


def _access_window(*, wrapped: bool) -> list:
    """같은 창 하나 — 호출을 직접 이름으로 싣거나 지연 껍질로 싸서 싣는다."""

    def shaped(calls: list) -> list:
        return deferred(calls) if wrapped else list(calls)

    return [
        user("가"),
        assistant("읽는다", calls=shaped([pinpoint_call([421, 500], "p1")])),
        pinpoint_result("p1", [(421, 3), (500, 1)]),
        user("나"),
        assistant(
            "눕힌다",
            calls=shaped(
                [register_call("mcp__ln-context__register_reserved_item", "r1")]
            ),
        ),
        register_result("r1", item_no=564),
        user("다"),
    ]


def _group_shapes(table: AccessSegmentTable) -> list:
    return [(g.kind(), g.ordinals(), g.numbers()) for g in table.groups()]


def test_지연_도구_껍질로_와도_접근점_판별과_번호가_같다() -> None:
    """호스트가 ln-context 도구를 ``tool_call`` 껍질로 부르는 길 — 설계.

    껍질을 못 벗기면 부류가 전부 «일반»이 되어 표가 통째로 비고, 구간 접기·옛 판
    제거가 그 세션에서 무동작한다.
    """
    tree = {421: 300, 500: 300, 564: 300, 300: None}
    direct = _table(_access_window(wrapped=False), fake_port(tree))
    wrapped = _table(_access_window(wrapped=True), fake_port(tree))

    assert _group_shapes(direct) == [
        (GROUP_PINPOINT, (1, 2), (421, 500)),
        (GROUP_WRITE, (4, 5), (564,)),
    ]
    assert _group_shapes(wrapped) == _group_shapes(direct)
    assert [s.numbers() for s in wrapped.segments()] == [
        s.numbers() for s in direct.segments()
    ]
    assert wrapped.live_branch() == direct.live_branch()


# ------------------------------------------------------------------ 구간


def _two_writes() -> list:
    return [
        user("앞 작업"),
        assistant("눕힌다", calls=[register_call(call_id="r1")]),
        register_result("r1", item_no=421),
        user("뒤 작업"),
        assistant("또 눕힌다", calls=[register_call(call_id="r2")]),
        register_result("r2", item_no=500),
        user("그 뒤"),
    ]


def test_구간의_좌표는_여는_그룹과_닫는_그룹의_합이다() -> None:
    table = _table(_two_writes(), fake_port({421: None, 500: None}))

    first, middle, last = table.segments()
    assert first.numbers() == (421,)          # 닫는 쪽만 있다
    assert middle.numbers() == (421, 500)     # 여는 쪽 + 닫는 쪽
    assert last.numbers() == (500,)           # 여는 쪽만 있다


def test_쓰기는_자기가_닫는_구간에_귀속된다() -> None:
    """등재 앞의 작업이 등재된 내용이다."""
    table = _table(_two_writes(), fake_port({421: None, 500: None}))

    first, middle, last = table.segments()
    assert [g.numbers() for g in first.attributed_groups()] == [(421,)]
    assert [g.numbers() for g in middle.attributed_groups()] == [(500,)]
    assert last.attributed_groups() == ()


def test_pinpoint는_자기가_여는_구간에_귀속된다() -> None:
    """읽고 나서 하는 작업이 그 항목에 대한 것이다."""
    messages = [
        user("앞"),
        assistant("읽는다", calls=[pinpoint_call([421])]),
        pinpoint_result(items=[(421, 1)]),
        user("뒤"),
    ]

    table = _table(messages, fake_port({421: None}))

    first, second = table.segments()
    assert first.attributed_groups() == ()
    assert [g.numbers() for g in second.attributed_groups()] == [(421,)]


def test_옛_마커의_번호가_그_구간의_좌표에_보태진다() -> None:
    messages = [
        FoldMarker.segment([300]),
        user("작업"),
        assistant("눕힌다", calls=[register_call(call_id="r1")]),
        register_result("r1", item_no=421),
    ]

    table = _table(messages, fake_port({300: None, 421: None}))

    assert table.segments()[0].numbers() == (300, 421)


# ------------------------------------------------------------ 살아 있는 가지


def test_살아_있는_가지는_마지막_접근점의_사슬이다() -> None:
    messages = _two_writes()

    table = _table(messages, fake_port({421: 300, 300: None, 500: 400,
                                        400: None}))

    assert table.live_branch() == (400, 500)


def test_거리는_살아_있는_가지까지의_걸음이다() -> None:
    # 500(살아 있음) ← 400 ← 루트 300 ; 421 은 300 아래의 다른 가지
    port = fake_port({500: 400, 400: 300, 300: None, 421: 300})
    table = _table(_two_writes(), port)

    assert table.distance_of(500) == 0
    assert table.distance_of(421) == 1  # 421 → 300(살아 있는 가지 안)
    first, middle, last = table.segments()
    assert last.distance() == 0
    assert first.distance() == 1
    assert middle.distance() == 0  # 좌표 번호들의 거리 중 최솟값


def test_물러난_번호는_후계로_걷는다() -> None:
    port = fake_port(
        {500: 300, 300: None}, superseded={421: 500}
    )
    table = _table(_two_writes(), port)

    assert table.distance_of(421) == 0  # 후계가 곧 살아 있는 가지다


def test_삭제됨과_미상은_거리에서_빠진다() -> None:
    """좌표가 전부 그런 번호뿐인 구간은 거리가 없다 — 접기가 보존한다."""
    port = fake_port({500: None}, deleted=[421])
    table = _table(_two_writes(), port)

    assert table.distance_of(421) is None
    assert table.segments()[0].distance() is None
    assert table.unresolved_numbers() == (421,)


# ------------------------------------------------------------------ 부재


def test_접근점이_없으면_표가_비고_포트를_안_부른다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class _Refusing:
        def coordinates(self, numbers):  # pragma: no cover - 부르면 실패다
            raise AssertionError("접근점이 없는 창에서 저장소를 물었다")

        def classify_tool(self, bare_name: str) -> str:
            return "일반"

    with caplog.at_level(logging.INFO):
        table = _table([user("가"), assistant("나")], _Refusing())

    assert table.is_empty() is True
    assert table.active() is False
    assert "no access point in the window" in caplog.text


def test_포트가_불가면_좌표_없이_선다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        table = _table(_two_writes(), unavailable_port("저장소 없음"))

    assert table.available() is False
    assert table.active() is False
    assert "저장소 없음" in table.inactive_reason()
    assert len(table.groups()) == 2  # 그룹과 구간은 그대로 선다
    assert all(segment.distance() is None for segment in table.segments())
    assert "segment fold, old revision removal and skeleton prune are" in (
        caplog.text
    )


# ------------------------------------------------------------ 관측: 벗겨진 칸


def _stripped_marker() -> dict:
    marker = dict(FoldMarker.segment([421]))
    marker.pop("_ln_context_documentation_fold")
    marker.pop("_ln_context_folded_items")
    return marker


def test_마커의_기계_칸이_벗겨지면_크게_말한다(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """번호 흡수의 사슬이 이 판에서 끊긴다 — 조용히 지나가면 아무도 모른다."""
    messages = [_stripped_marker(), user("가")]

    with caplog.at_level(logging.WARNING):
        _table(messages)

    said = [
        record.getMessage()
        for record in caplog.records
        if record.levelno >= logging.WARNING
    ]
    assert len(said) == 1
    assert "stripped the machine fields from 1 markers" in said[0]


def test_칸이_성하면_침묵한다(caplog: pytest.LogCaptureFixture) -> None:
    """정상마다 «이상 없음»을 한 줄씩 쌓으면 진짜 한 줄이 그 안에 묻힌다."""
    with caplog.at_level(logging.WARNING):
        _table([FoldMarker.segment([421]), user("가")])

    assert [
        record for record in caplog.records
        if record.levelno >= logging.WARNING
    ] == []


def test_벗겨진_칸을_문면_파싱으로_대체하지_않는다() -> None:
    messages = [
        _stripped_marker(),
        assistant("눕힌다", calls=[register_call(call_id="r1")]),
        register_result("r1", item_no=500),
    ]

    table = _table(messages, fake_port({500: None}))

    assert table.segments()[0].numbers() == (500,)  # 421 은 끊긴 사슬 저편이다
