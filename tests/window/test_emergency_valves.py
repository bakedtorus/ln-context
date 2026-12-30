"""비상 밸브 셋 — 절단·뼈대 프룬·최후 하드컷. **보호구역까지 본다.**

과녁: **예산이 찼으면 안 돈다** · **절단의 과녁은 도구 결과뿐**(유저의 말과
assistant의 사고는 안 자른다) · **큰 것부터 자르고 잘린 양을 문면에 적는다** ·
**보호구역도 밸브에게는 보인다** · **하드컷은 최신부터 목표까지 담고 나머지를
버린다** · **하드컷은 원자 경계에서만 자른다**(고아 결과를 안 남긴다) · **창을
통째로 비우지 않는다**(원자 하나는 남는다).

뼈대 프룬은 :mod:`test_skeleton_prune` 이 따로 잰다.
"""

from __future__ import annotations

from lncontext.window.filter_emergency_truncate import EmergencyTruncateFilter
from lncontext.window.filter_hard_cutoff import HardCutoffFilter
from lncontext.window.hard_cutoff_budget import HardCutoffBudget
from lncontext.window.matched_message import EMERGENCY_TRUNCATED_KEY
from window_stage import (
    assistant,
    call,
    contents,
    roles,
    tool_result,
    user,
    valve_stage as _valve_stage,
)
from lncontext.window.window_config import WindowConfig


# ------------------------------------------------------------------ 절단


def test_예산이_찼으면_절단이_안_돈다() -> None:
    ctx, window = _valve_stage(
        [], [tool_result("c1", "X" * 5000)], [], budget=0
    )

    EmergencyTruncateFilter().apply(ctx)

    assert ctx.manifest().count() == 0


def test_보호된_큰_도구_결과가_앞머리만_남는다() -> None:
    long_result = tool_result("c1", "X" * 5000)
    ctx, window = _valve_stage(
        [], [user("가운데")], [long_result],
        budget=10 ** 6, config=WindowConfig(emergency_tool_result_keep_chars=64),
    )

    EmergencyTruncateFilter().apply(ctx)

    out = window.reassemble(400)
    truncated = out[-1]
    assert truncated[EMERGENCY_TRUNCATED_KEY] is True
    assert str(truncated["content"]).startswith("X" * 64)
    assert "4936 chars truncated" in str(truncated["content"])


def test_절단은_유저의_말과_assistant를_안_자른다() -> None:
    ctx, window = _valve_stage(
        [],
        [user("긴 " * 3000), assistant("긴 " * 3000)],
        [],
        budget=10 ** 6,
        config=WindowConfig(emergency_tool_result_keep_chars=16),
    )

    EmergencyTruncateFilter().apply(ctx)

    assert ctx.manifest().count() == 0


def test_절단은_큰_것부터_한다() -> None:
    ctx, window = _valve_stage(
        [],
        [tool_result("c1", "작" * 200), tool_result("c2", "큼" * 5000)],
        [],
        budget=1,
        config=WindowConfig(emergency_tool_result_keep_chars=16),
    )

    EmergencyTruncateFilter().apply(ctx)

    records = ctx.manifest().records()
    assert len(records) == 1
    out = window.reassemble(400)
    assert out[0]["content"] == "작" * 200  # 작은 것은 안 건드렸다
    assert out[1][EMERGENCY_TRUNCATED_KEY] is True


def test_설정값이_밸브까지_그대로_흐른다() -> None:
    """v0.2에서 압축마다의 설정 재조립이 바로 이 값을 빠뜨렸다."""
    ctx, window = _valve_stage(
        [], [tool_result("c1", "X" * 900)], [],
        budget=10 ** 6,
        config=WindowConfig(emergency_tool_result_keep_chars=100),
    )

    EmergencyTruncateFilter().apply(ctx)

    assert str(window.reassemble(400)[0]["content"]).startswith("X" * 100)
    assert "X" * 101 not in str(window.reassemble(400)[0]["content"])


# ------------------------------------------------------------------ 하드컷


def test_하드컷은_최신부터_목표까지_담고_나머지를_버린다() -> None:
    # 턴 하나는 어느 계수기(tiktoken·char/4)로도 목표 1000 안이고, 여섯은 넘는다.
    turns = [user(f"턴 {i} " + "word " * 300) for i in range(6)]
    ctx, window = _valve_stage(
        [], turns, [], budget=10 ** 6, context_length=1000,
        config=WindowConfig(target_ratio=0.3),
    )

    HardCutoffFilter().apply(ctx)

    remaining = contents(window.reassemble(400))
    assert remaining and remaining[-1].startswith("턴 5")
    assert len(remaining) < len(turns)
    assert all("턴 0" not in text for text in remaining)


def test_압박이_없으면_비용_0으로_지나간다() -> None:
    turns = [user(f"턴 {i}") for i in range(4)]
    ctx, window = _valve_stage(
        [], turns, [], budget=10 ** 6, context_length=100000
    )

    HardCutoffFilter().apply(ctx)

    assert contents(window.reassemble(400)) == contents(turns)


def test_창_크기를_모르면_목표를_안_지어낸다() -> None:
    turns = [user("긴 " * 500) for _ in range(4)]
    ctx, window = _valve_stage([], turns, [], budget=10 ** 6, context_length=0)

    HardCutoffFilter().apply(ctx)

    assert len(window.reassemble(400)) == 4


def test_예산이_찼으면_하드컷이_안_돈다() -> None:
    turns = [user("긴 " * 500) for _ in range(4)]
    ctx, window = _valve_stage(
        [], turns, [], budget=0, context_length=100
    )

    HardCutoffFilter().apply(ctx)

    assert len(window.reassemble(400)) == 4


def test_창을_통째로_비우지_않는다() -> None:
    """가장 새 것 하나는 목표가 0이어도 남는다 — 이어 붙일 문맥이 필요하다."""
    budget = HardCutoffBudget(0)

    assert budget.admit(999) is True
    assert budget.admit(1) is False


def test_하드컷_한_개만_남아도_기록은_남는다() -> None:
    turns = [user("긴 " * 2000) for _ in range(3)]
    ctx, window = _valve_stage(
        [], turns, [], budget=10 ** 6, context_length=10,
    )

    HardCutoffFilter().apply(ctx)

    assert len(window.reassemble(400)) == 1
    assert ctx.manifest().by_filter() == {"hard_cutoff": 2}


def test_하드컷은_원자_경계에서만_자른다() -> None:
    """메시지 하나씩 버리면 절단선이 그룹 안에 떨어져 고아 결과가 남는다."""
    middle = [
        user("옛 말 " + "글" * 300),
        assistant("부른다", calls=[call("bash", {"cmd": "ls"}, "t1")]),
        tool_result("t1", "결과 " * 2000),
    ]
    ctx, window = _valve_stage(
        [], middle, [], budget=10 ** 6, context_length=1000,
        config=WindowConfig(target_ratio=0.3),
    )

    HardCutoffFilter().apply(ctx)

    out = window.reassemble(400)
    assert roles(out) == ["assistant", "tool"]  # 그룹은 통째로 남았다
    assert ctx.manifest().records()[0].removed() == 1


def test_하드컷은_가장_새_원자를_통째로_남긴다() -> None:
    """목표가 아무리 작아도 그룹의 반쪽만 남기지 않는다."""
    middle = [
        user("옛 말"),
        assistant("부른다", calls=[call("bash", {"cmd": "ls"}, "t1")]),
        tool_result("t1", "결과 " * 2000),
    ]
    ctx, window = _valve_stage(
        [], middle, [], budget=10 ** 6, context_length=10
    )

    HardCutoffFilter().apply(ctx)

    assert roles(window.reassemble(400)) == ["assistant", "tool"]
