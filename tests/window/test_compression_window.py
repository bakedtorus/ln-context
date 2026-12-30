"""창의 재조립과 **위생 상한** — 마지막 방벽이 무엇을 남기고 무엇을 버리는가.

과녁 넷: **상한 아래면 배치를 그대로 편다** · **상한을 넘으면 head·모든 보호
짝·tail은 남고 오래된 비보호부터 진다**(하드컷 밸브와 같은 방향) · **남은
비보호는 최신 쪽이되 원 순서를 지킨다** · **버리는 단위는 원자다**(툴콜 그룹이
경계에 걸려도 고아 결과가 안 남는다).

★상한이 «첫 블록의 앞머리만 남긴다»였을 때는 보호 무리가 여럿이면 첫 짝
말고는 전부 잃었고, 남기는 쪽도 가장 오래된 앞머리라 예산층(최신을 남긴다)과
방향이 정반대였다.
"""

from __future__ import annotations

from lncontext.window.compression_context import CompressionContext
from lncontext.window.earned_budget import EarnedBudget
from lncontext.window.filter_structure_splitter import StructureSplitter
from lncontext.window.window_config import WindowConfig
from window_stage import (
    UNBOUNDED,
    assistant,
    call,
    contents,
    fake_port,
    formatter,
    roles,
    tool_result,
    user,
)


def _skill_group(tag: str) -> list:
    return [
        assistant(f"{tag} 절차", calls=[call("skill_view", {}, tag)]),
        tool_result(tag, f"{tag} 절차 본문"),
    ]


def _wide_window() -> CompressionContext:
    """head 1 · 블록 둘(각 10) · 보호 무리 둘 · tail 2 = 27개의 창."""
    messages = [
        user("머리"),
        *[user(f"블록A {index}") for index in range(10)],
        *_skill_group("s1"),
        *[user(f"블록B {index}") for index in range(10)],
        user("짝의 user"),
        assistant("마지막 답"),
        user("꼬리 1"),
        user("꼬리 2"),
    ]
    ctx = CompressionContext(
        messages,
        WindowConfig(protect_first_n=1, protect_last_n=2),
        formatter(),
        EarnedBudget(UNBOUNDED),
        0,
        fake_port({}),
    )
    StructureSplitter().apply(ctx)
    return ctx


def test_상한_아래면_배치를_그대로_편다() -> None:
    ctx = _wide_window()

    assert len(ctx.window().reassemble(UNBOUNDED)) == 27


def test_상한을_넘으면_보호는_전부_남고_오래된_비보호부터_진다() -> None:
    ctx = _wide_window()

    out = contents(ctx.window().reassemble(12))

    assert out == [
        "머리",
        "s1 절차",
        "s1 절차 본문",
        "블록B 5",
        "블록B 6",
        "블록B 7",
        "블록B 8",
        "블록B 9",
        "짝의 user",
        "마지막 답",
        "꼬리 1",
        "꼬리 2",
    ]


def test_상한이_보호보다_작아도_보호는_안_버린다() -> None:
    """보호만으로 상한을 넘으면 넘긴 채로 낸다 — 조용히 보호를 깨지 않는다."""
    ctx = _wide_window()

    out = contents(ctx.window().reassemble(3))

    # head 1 + 보호 짝 4 + tail 2 = 7 (비보호는 전부 졌다)
    assert out == [
        "머리",
        "s1 절차",
        "s1 절차 본문",
        "짝의 user",
        "마지막 답",
        "꼬리 1",
        "꼬리 2",
    ]


def test_상한은_원자_경계에서만_자른다() -> None:
    """메시지 하나씩 버리면 호출만 지고 결과가 남아 주인 없는 결과가 된다."""
    messages = [
        user("옛 말"),
        assistant("부른다", calls=[call("bash", {"cmd": "ls"}, "t1")]),
        tool_result("t1", "결과"),
        user("새 말"),      # 마지막 짝(보호)
        assistant("답"),    # 마지막 짝(보호)
    ]
    ctx = CompressionContext(
        messages,
        WindowConfig(protect_first_n=0, protect_last_n=0),
        formatter(),
        EarnedBudget(UNBOUNDED),
        0,
        fake_port({}),
    )
    StructureSplitter().apply(ctx)

    out = ctx.window().reassemble(3)

    # 원자(호출+결과)가 통째로 지므로 결과가 상한보다 작아질 수 있다 —
    # 원자성이 정확한 개수보다 앞선다.
    assert roles(out) == ["user", "assistant"]
    assert contents(out) == ["새 말", "답"]
