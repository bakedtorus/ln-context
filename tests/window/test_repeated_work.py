"""반복 유저 턴 — **마커만 걷고 응답은 불가침**.

과녁 넷: **같은 내용의 유저 턴 중 최신만 남는다** · **assistant 응답은 언제나
남는다**(«계속» 같은 무해한 반복 뒤의 고유한 작업이 사라지면 안 된다) · **한
번만 나온 턴은 안 묶인다**(선별자가 반복 그 자체다) · **보호된 마커는 남는다**.
"""

from __future__ import annotations

from lncontext.window.filter_repeated_work import RepeatedWorkStaleFilter
from lncontext.window.message_ordinal import mark_protected
from window_stage import assistant, block_stage, contents, roles, user


def test_같은_유저_턴_중_최신만_남는다() -> None:
    block = [
        user("계속"),
        assistant("첫 작업"),
        user("계속"),
        assistant("둘째 작업"),
        user("계속"),
        assistant("셋째 작업"),
    ]
    ctx, _axes, seated = block_stage(block)

    RepeatedWorkStaleFilter().apply(ctx)

    assert contents(seated) == [
        "첫 작업", "둘째 작업", "계속", "셋째 작업",
    ]


def test_assistant_응답은_불가침이다() -> None:
    """뭉치를 통째로 걷으면 반복 뒤의 고유한 작업이 함께 사라진다."""
    block = [user("계속"), assistant("고유한 일 A"), user("계속"),
             assistant("고유한 일 B")]
    ctx, _axes, seated = block_stage(block)

    RepeatedWorkStaleFilter().apply(ctx)

    assert "고유한 일 A" in contents(seated)
    assert "고유한 일 B" in contents(seated)


def test_한_번만_나온_턴은_안_묶인다() -> None:
    """사람이 설계를 말하는 턴은 내용이 매번 달라 애초에 묶이지 않는다."""
    block = [user("설계 A를 보자"), assistant("가"), user("설계 B는?"),
             assistant("나")]
    ctx, _axes, seated = block_stage(block)

    RepeatedWorkStaleFilter().apply(ctx)

    assert len(seated) == 4
    assert ctx.manifest().count() == 0


def test_보호된_마커는_남는다() -> None:
    block = [user("계속"), assistant("가"), user("계속"), assistant("나")]
    ctx, _axes, seated = block_stage(block)
    mark_protected([seated[0]])

    RepeatedWorkStaleFilter().apply(ctx)

    assert contents(seated) == ["계속", "가", "계속", "나"]


def test_첫_유저_턴_앞의_메시지는_어느_뭉치에도_안_든다() -> None:
    block = [assistant("서두"), user("계속"), assistant("가"), user("계속")]
    ctx, _axes, seated = block_stage(block)

    RepeatedWorkStaleFilter().apply(ctx)

    assert roles(seated) == ["assistant", "assistant", "user"]
