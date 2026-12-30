"""분할기 — 보호구역·블록 나누기·창 유래 표를 **한 번에** 세운다.

과녁: **``protect_last_n=0`` 이 창을 통째로 복제하지 않는다**(``[-0:]`` 함정)
· **마지막 짝이 보호된다** · **skill 그룹이 보호된다** · **전부 보호 범위면
블록이 빈다** · **순서가 찍히고 지난 판의 보호 표식이 초기화된다** · **창 유래
표 둘이 같은 순간의 창을 본다**(파일 최신성·접근점 구간) · **보호 무리가
여럿이어도 아무것도 안 잃고 순서가 안 뒤집힌다**(연속 구간 분해).
"""

from __future__ import annotations

from lncontext.window.compression_context import CompressionContext
from lncontext.window.earned_budget import EarnedBudget
from lncontext.window.filter_structure_splitter import StructureSplitter
from lncontext.window.message_ordinal import (
    ORDINAL_KEY,
    PROTECTED_KEY,
    is_protected,
)
from lncontext.window.window_config import WindowConfig
from window_stage import (
    UNBOUNDED,
    assistant,
    call,
    contents,
    fake_port,
    formatter,
    read_call,
    register_call,
    register_result,
    tool_result,
    user,
)


def _split(
    messages: list, config: WindowConfig, port=None
) -> CompressionContext:
    ctx = CompressionContext(
        messages,
        config,
        formatter(),
        EarnedBudget(UNBOUNDED),
        0,
        port if port is not None else fake_port({421: None}),
    )
    StructureSplitter().apply(ctx)
    return ctx


def _blocks(ctx: CompressionContext) -> list:
    return [block for _index, block in ctx.window().compressible_blocks()]


def test_protect_last_n이_0이면_창이_복제되지_않는다() -> None:
    """``messages[-0:]`` 은 전체 리스트다 — 그 함정에 빠지면 압축이 창을 불린다."""
    messages = [user("가"), assistant("나"), user("다"), assistant("라")]

    ctx = _split(messages, WindowConfig(protect_last_n=0))

    assert len(ctx.window().reassemble(400)) == 4


def test_마지막_짝이_보호된다() -> None:
    messages = [user("옛"), assistant("옛 답"), user("최근"),
                assistant("최근 답", calls=[read_call("/a.py", "c1")]),
                tool_result("c1", "결과")]

    ctx = _split(messages, WindowConfig(protect_last_n=0))

    protected = contents(ctx.window().protected_messages())
    assert protected == ["최근", "최근 답", "결과"]
    assert all(is_protected(msg) for msg in ctx.window().protected_messages())


def test_skill_그룹이_보호된다() -> None:
    messages = [
        user("가"),
        assistant("절차를 읽는다", calls=[call("skill_view", {}, "s1")]),
        tool_result("s1", "절차 본문"),
        user("나"),
        assistant("한다"),
    ]

    ctx = _split(messages, WindowConfig(protect_last_n=0))

    protected = contents(ctx.window().protected_messages())
    assert "절차 본문" in protected


def test_전부_보호_범위면_접을_블록이_없다() -> None:
    messages = [user("가"), assistant("나")]

    ctx = _split(messages, WindowConfig(protect_last_n=5))

    assert all(not block for block in _blocks(ctx))
    assert len(ctx.window().reassemble(400)) == 2


def test_순서가_찍히고_지난_판의_보호_표식이_초기화된다() -> None:
    """잔재가 남으면 그 메시지는 영영 보호구역이 되어 아무도 못 접는다."""
    stale = dict(user("지난 판의 잔재"), **{PROTECTED_KEY: True})
    messages = [stale, user("가"), assistant("나"), user("다"),
                assistant("라")]

    _split(messages, WindowConfig(protect_last_n=0))

    assert [msg[ORDINAL_KEY] for msg in messages] == [0, 1, 2, 3, 4]
    assert is_protected(stale) is False


# -------------------------------------------------- 보호 무리가 여럿일 때

def _skill_group(tag: str) -> list:
    """skill 호출 + 그 결과 — 분할기가 한 무리로 보호하는 최소 단위."""
    return [
        assistant(f"{tag} 절차를 읽는다", calls=[call("skill_view", {}, tag)]),
        tool_result(tag, f"{tag} 절차 본문"),
    ]


def test_보호_무리_사이의_대화를_잃지_않는다() -> None:
    """앞쪽 skill 그룹과 뒤쪽 마지막 짝 **사이**가 통째로 사라지던 자리다.

    배치를 «앞 블록·뒤 블록·짝 하나»로 읽으면 두 무리 사이의 비보호 메시지가
    pre에도 post에도 짝에도 못 들어가 조용히 유실된다(v0.2 계승 결함).
    """
    messages = [
        user("머리"),                       # head
        user("앞 대화"),                    # 가운데 0 — 비보호
        *_skill_group("s1"),                # 가운데 1·2 — 보호 무리 하나
        user("사이 대화 — 잃으면 안 됨"),   # 가운데 3 — 비보호
        assistant("사이 답 — 잃으면 안 됨"),  # 가운데 4 — 비보호
        user("짝의 user"),                  # 가운데 5 — 보호 무리 둘
        assistant("마지막 답"),             # 가운데 6 — 보호 무리 둘
        user("짝 뒤의 말"),                 # 가운데 7 — 비보호
        user("꼬리 1"),
        user("꼬리 2"),
    ]

    ctx = _split(messages, WindowConfig(protect_first_n=1, protect_last_n=2))

    assert contents(ctx.window().reassemble(UNBOUNDED)) == contents(messages)
    assert len(_blocks(ctx)) == 3  # 무리 둘 사이·앞·뒤
    assert "protect=[2, 2]" in ctx.window().summary()


def test_가운데_첫_자리가_보호여도_순서가_안_뒤집힌다() -> None:
    """무리 둘을 한 짝으로 뭉치면 뒤 무리가 사이 대화 **앞으로** 올라온다."""
    messages = [
        *_skill_group("s1"),                # 가운데 0·1 — 첫 자리가 보호
        user("사이 대화"),                  # 가운데 2
        assistant("사이 답"),               # 가운데 3
        user("짝의 user"),                  # 가운데 4 — 보호
        assistant("마지막 답"),             # 가운데 5 — 보호
        user("짝 뒤의 말"),                 # 가운데 6
    ]

    ctx = _split(messages, WindowConfig(protect_first_n=0, protect_last_n=0))

    assert contents(ctx.window().reassemble(UNBOUNDED)) == contents(messages)
    assert _blocks(ctx)[0] == []  # 첫 블록은 비어 있을 뿐, 자리는 있다


def test_보호_무리가_셋_이상이어도_교대가_유지된다() -> None:
    messages = [
        user("앞"),
        *_skill_group("s1"),
        user("사이 하나"),
        *_skill_group("s2"),
        user("사이 둘"),
        *_skill_group("s3"),
        user("사이 셋"),
        user("짝의 user"),
        assistant("마지막 답"),
        user("뒤"),
    ]

    ctx = _split(messages, WindowConfig(protect_first_n=0, protect_last_n=0))

    assert contents(ctx.window().reassemble(UNBOUNDED)) == contents(messages)
    assert "protect=[2, 2, 2, 2]" in ctx.window().summary()
    assert len(_blocks(ctx)) == 5


def test_창_유래_표_둘이_같은_순간의_창을_본다() -> None:
    messages = [
        assistant("옛 읽기", calls=[read_call("/a.py", "c1")]),
        tool_result("c1", "본문"),
        assistant("눕힌다", calls=[register_call()]),
        register_result(item_no=421),
        assistant("새 읽기", calls=[read_call("/a.py", "c2")]),
        tool_result("c2", "본문2"),
        user("뒤"),
    ]

    ctx = _split(messages, WindowConfig(protect_last_n=0))

    assert ctx.recency().latest_of("/a.py") == 4
    assert ctx.recency().is_superseded(0, "/a.py") is True
    assert ctx.segments().harvested_numbers() == (421,)
    assert ctx.segments().segments()[0].contains(1) is True
