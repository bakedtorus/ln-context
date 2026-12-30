"""뼈대 프룬 — 살아 있는 덩어리 안에서 **뼈대만 남긴다**. 밸브 둘째.

과녁: **예산이 찼으면 안 돈다** · **접근점 그룹의 멤버·보호 메시지·마커는
남는다** · **그 밖은 오래된 것부터 진다** · **도구 그룹은 한 원자로 진다**(고아
결과를 안 남긴다) · **멤버 하나가 보호되면 그룹 전체가 남는다** · **예산 문이
닫히면 멈춘다** · **지운 자리에 마커를 안 세운다** · **구간 표가 비었거나 포트가
불가면 무동작**(뼈대가 없는 창에서 돌면 창을 통째로 비운다).
"""

from __future__ import annotations

import logging
from typing import List

from lncontext.window.filter_skeleton_prune import SkeletonPruneFilter
from lncontext.window.fold_marker import FoldMarker
from lncontext.window.message_ordinal import mark_protected
from window_stage import (
    assistant,
    call,
    contents,
    fake_port,
    pinpoint_call,
    pinpoint_result,
    roles,
    tool_result,
    unavailable_port,
    user,
    valve_stage,
)

_TREE = {421: None}


def _living_chunk() -> List[dict]:
    """거리 0의 연속 덩어리 — 접근점 하나와 그 앞뒤의 대화·도구 결과."""
    return [
        user("사이 대화 1"),
        assistant("일반 도구", calls=[call("bash", {"cmd": "ls"}, "b1")]),
        tool_result("b1", "출력"),
        assistant("읽는다", calls=[pinpoint_call([421], "p1")]),
        pinpoint_result("p1", [(421, 1)]),
        user("사이 대화 2"),
    ]


def test_예산이_찼으면_안_돈다() -> None:
    ctx, window = valve_stage(
        [], _living_chunk(), [], budget=0, port=fake_port(_TREE)
    )

    SkeletonPruneFilter().apply(ctx)

    assert ctx.manifest().count() == 0


def test_접근점_결과와_보호와_마커만_남는다() -> None:
    middle = [FoldMarker.segment([777]), *_living_chunk()]
    ctx, window = valve_stage(
        [user("머리")], middle, [user("꼬리")],
        budget=10 ** 6, port=fake_port({**_TREE, 777: None}),
    )

    SkeletonPruneFilter().apply(ctx)

    out = window.reassemble(400)
    assert roles(out) == ["user", "assistant", "assistant", "tool", "user"]
    assert contents(out)[0] == "머리"          # head 는 보호
    assert FoldMarker.is_marker(out[1])        # 마커는 남는다
    assert contents(out)[2] == "읽는다"        # 접근점 그룹은 뼈대
    assert contents(out)[-1] == "꼬리"         # tail 은 보호


def test_지운_자리에_마커를_안_세운다() -> None:
    """남은 뼈대가 곧 그 구간의 결론이라 되읽을 자리가 없다."""
    ctx, window = valve_stage(
        [], _living_chunk(), [], budget=10 ** 6, port=fake_port(_TREE)
    )

    SkeletonPruneFilter().apply(ctx)

    assert not any(
        FoldMarker.is_marker(msg) for msg in window.reassemble(400)
    )


def test_도구_그룹은_한_원자로_진다() -> None:
    """호출만 지고 결과가 남으면 주인 없는 결과가 된다."""
    ctx, window = valve_stage(
        [], _living_chunk(), [], budget=10 ** 6, port=fake_port(_TREE)
    )

    SkeletonPruneFilter().apply(ctx)

    removed = [
        record.removed()
        for record in ctx.manifest().records()
    ]
    assert 2 in removed  # 일반 도구 그룹(호출+결과)이 한 거래로 졌다
    assert "tool" not in roles(window.reassemble(400))[:1]


def test_멤버_하나가_보호되면_그룹_전체가_남는다() -> None:
    middle = _living_chunk()
    ctx, window = valve_stage(
        [], middle, [], budget=10 ** 6, port=fake_port(_TREE)
    )
    mark_protected([middle[2]])  # 일반 도구의 **결과만** 보호

    SkeletonPruneFilter().apply(ctx)

    out = contents(window.reassemble(400))
    assert "일반 도구" in out and "출력" in out


def test_오래된_것부터_지우고_예산이_닫히면_멈춘다() -> None:
    ctx, window = valve_stage(
        [], _living_chunk(), [], budget=1, port=fake_port(_TREE)
    )

    SkeletonPruneFilter().apply(ctx)

    # 예산이 한 원자만 허락 → 가장 오래된 «사이 대화 1»이 지고 나머지는 남는다.
    out = contents(window.reassemble(400))
    assert "사이 대화 1" not in out
    assert "사이 대화 2" in out
    assert ctx.manifest().count() == 1


def test_구간_표가_비면_무동작이다(caplog) -> None:
    """뼈대가 없는 창에서 돌면 창을 통째로 비운다."""
    middle = [user("가"), assistant("나")]
    ctx, window = valve_stage(
        [], middle, [], budget=10 ** 6, port=fake_port({})
    )

    with caplog.at_level(logging.INFO):
        SkeletonPruneFilter().apply(ctx)

    assert len(window.reassemble(400)) == 2
    assert ctx.manifest().count() == 0
    assert "no access point in the window" in caplog.text


def test_포트가_불가면_무동작이다(caplog) -> None:
    ctx, window = valve_stage(
        [], _living_chunk(), [], budget=10 ** 6,
        port=unavailable_port("store absent"),
    )

    with caplog.at_level(logging.INFO):
        SkeletonPruneFilter().apply(ctx)

    assert len(window.reassemble(400)) == 6
    assert "store coordinates unavailable (store absent)" in caplog.text
