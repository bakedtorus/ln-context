"""블록 필터 넷의 핵심 성질 — 저가치·reasoning·툴콜·문서 stale.

과녁: **툴콜 그룹은 원자**(예산이 닫혀도 반쪽이 안 남는다) · **접근점 그룹은
이 층이 안 건드린다** · **탐색 그룹은 번호를 마커로 남기고 접힌다** · **접는
순서가 정책**(T1 → T2-stale → T2-fresh) · **stale 판정은 창 유래 표에서
온다**(블록 재스캔이 아니다) · **보호된 것은 어느 층도 안 건드린다** · **문서
stale은 예산 밖이다** · **reasoning은 지우기가 아니라 바꿔 놓기다**.

★**todo stale 층은 은퇴했다**: 호스트 todo 리스트는 이제 **일반 도구 결과**라
툴콜 접기와 뼈대 프룬이 다룬다(그 사실은 아래 «todo 리스트는 일반 도구다»가 잰다).
"""

from __future__ import annotations

from lncontext.window.filter_doc_stale import DocStaleFilter
from lncontext.window.filter_low_value import LowValueFilter
from lncontext.window.filter_reasoning import ReasoningFilter
from lncontext.window.filter_tool_prune import ToolPruneFilter
from lncontext.window.fold_marker import FOLD_ITEMS_KEY, FoldMarker
from lncontext.window.matched_message import PRUNED_TOOL_CALLS_KEY
from lncontext.window.message_ordinal import mark_protected
from window_stage import (
    assistant,
    block_stage,
    call,
    contents,
    fake_port,
    patch_call,
    pinpoint_call,
    pinpoint_result,
    read_call,
    recall_call,
    recall_result,
    register_call,
    register_result,
    roles,
    todo_call,
    todo_result,
    tool_result,
    user,
    write_call,
)

# ------------------------------------------------------------------ 저가치


def test_저가치는_합성_비계부터_걷는다() -> None:
    scaffold = dict(assistant("비계"), _thinking_prefill=True)
    block = [user("가"), scaffold, assistant(""), assistant("진짜")]
    ctx, axes, seated = block_stage(block)

    LowValueFilter().apply(ctx)

    assert contents(seated) == ["가", "진짜"]
    assert ctx.manifest().by_filter() == {"low_value": 2}


def test_저가치_예산이_하나만_허락하면_비계가_먼저_간다() -> None:
    scaffold = dict(assistant("비계"), _thinking_prefill=True)
    block = [assistant(""), scaffold]
    ctx, axes, seated = block_stage(block, budget=1)

    LowValueFilter().apply(ctx)

    assert contents(seated) == [""]


def test_저가치는_툴콜을_나르는_빈_assistant를_안_걷는다() -> None:
    """호출이 곧 내용이다 — 걷으면 뒤따르는 결과가 주인 없는 고아가 된다.

    도구를 부르는 assistant는 산문이 비는 것이 보통이라, content만 보고
    «빈 비계»로 판정하면 툴 그룹 원자성이 이 층에서 먼저 깨진다.
    """
    block = [
        user("가"),
        assistant("", calls=[read_call("/a.py", "t1")]),
        tool_result("t1", "본문"),
    ]
    ctx, axes, seated = block_stage(block)

    LowValueFilter().apply(ctx)

    assert roles(seated) == ["user", "assistant", "tool"]
    assert ctx.manifest().count() == 0


def test_툴콜을_나르는_빈_assistant는_그룹째_원자로_접힌다() -> None:
    """저가치를 지나 살아남은 그룹은 툴콜 층이 **한 거래로** 접는다."""
    block = [
        user("가"),
        assistant("", calls=[call("bash", {"cmd": "ls"}, "t1")]),
        tool_result("t1", "본문"),
    ]
    ctx, axes, seated = block_stage(block)

    LowValueFilter().apply(ctx)
    ToolPruneFilter().apply(ctx)

    assert roles(seated) == ["user", "assistant"]
    assert "tool_calls" not in seated[1]
    assert seated[1][PRUNED_TOOL_CALLS_KEY] is True
    assert ctx.manifest().by_filter() == {"tool_prune": 1}
    assert ctx.manifest().records()[0].removed() == 2


def test_저가치는_보호된_것을_안_건드린다() -> None:
    block = [dict(assistant("비계"), _thinking_prefill=True), user("가")]
    ctx, axes, seated = block_stage(block)
    mark_protected([seated[0]])

    LowValueFilter().apply(ctx)

    assert contents(seated) == ["비계", "가"]


# ---------------------------------------------------------------- reasoning


def test_reasoning은_지우기가_아니라_바꿔_놓기다() -> None:
    block = [assistant("결론", calls=[read_call("/a.py")], reasoning="생각")]
    ctx, axes, seated = block_stage(block)

    ReasoningFilter().apply(ctx)

    assert len(seated) == 1
    assert seated[0]["content"] == "결론"
    assert "reasoning" not in seated[0]
    assert seated[0]["tool_calls"]  # 호출은 남는다.


def test_reasoning은_보호된_것을_안_건드린다() -> None:
    block = [assistant("결론", reasoning="생각")]
    ctx, axes, seated = block_stage(block)
    mark_protected(seated)

    ReasoningFilter().apply(ctx)

    assert seated[0]["reasoning"] == "생각"


# ------------------------------------------------------------------ 툴콜


def _tool_turn(path: str, tag: str, *, general: bool = False) -> list:
    calls = (
        [call("bash", {"cmd": "ls"}, tag)]
        if general
        else [read_call(path, tag)]
    )
    return [
        assistant(f"{tag} 호출", calls=calls),
        tool_result(tag, f"{tag} 결과"),
    ]


def test_툴콜_그룹은_한_거래로_접힌다() -> None:
    block = [user("가"), *_tool_turn("/a.py", "t1")]
    ctx, axes, seated = block_stage(block)

    ToolPruneFilter().apply(ctx)

    assert roles(seated) == ["user", "assistant"]
    assert seated[1][PRUNED_TOOL_CALLS_KEY] is True
    assert "tool_calls" not in seated[1]
    assert ctx.manifest().records()[0].removed() == 2


def test_예산이_그룹_하나만_허락해도_반쪽이_안_남는다() -> None:
    block = [*_tool_turn("/a.py", "t1", general=True),
             *_tool_turn("/b.py", "t2", general=True)]
    ctx, axes, seated = block_stage(block, budget=1)

    ToolPruneFilter().apply(ctx)

    # 한 그룹만 접히고, 남은 그룹은 호출과 결과가 **둘 다** 남는다.
    assert roles(seated) == ["assistant", "assistant", "tool"]
    assert seated[1].get("tool_calls")


def test_접는_순서는_T1_다음_stale_다음_fresh다() -> None:
    """같은 파일을 나중에 또 읽은 그룹(stale)이 신선한 그룹보다 먼저 간다."""
    block = [
        *_tool_turn("/stale.py", "t1"),
        *_tool_turn("/fresh.py", "t2"),
        *_tool_turn("/stale.py", "t3"),
    ]
    ctx, axes, seated = block_stage(block, budget=1)

    ToolPruneFilter().apply(ctx)

    # 예산이 한 그룹만 허락 → 가장 먼저인 t1(stale)이 접힌다.
    assert [msg.get("content") for msg in seated][0] == "t1 호출"
    assert "tool_calls" not in seated[0]
    assert seated[1]["content"] == "t2 호출" and seated[1].get("tool_calls")


def test_stale_판정은_창_유래_표에서_온다() -> None:
    """같은 경로의 나중 조작이 **다른 블록에 있어도** 낡음으로 잡힌다.

    블록만 재스캔하면 뒤 조작이 안 보여 낡은 것이 최신으로 둔갑한다.
    """
    later = [assistant("나중", calls=[write_call("/a.py", "t9")]),
             tool_result("t9", "썼다")]
    whole = [*_tool_turn("/a.py", "t1"), *later]
    ctx, axes, _seated = block_stage(whole)
    # 앞 그룹만 블록으로 앉힌다 — 나중 조작은 이 블록 밖이다.
    axes = ctx.seat_block(whole[:2])
    groups = axes.view().tool_groups()

    assert groups[0].is_stale(axes.recency()) is True


def test_주인_없는_도구_결과는_하나씩_걷힌다() -> None:
    block = [user("가"), tool_result("없는것", "잔해")]
    ctx, axes, seated = block_stage(block)

    ToolPruneFilter().apply(ctx)

    assert roles(seated) == ["user"]
    assert ctx.manifest().records()[0].reason == "orphan_tool_result"


def test_멤버_하나가_보호되면_그룹_전체가_남는다() -> None:
    block = [*_tool_turn("/a.py", "t1", general=True)]
    ctx, axes, seated = block_stage(block)
    mark_protected([seated[1]])  # 결과만 보호

    ToolPruneFilter().apply(ctx)

    assert roles(seated) == ["assistant", "tool"]
    assert seated[0].get("tool_calls")


# ---------------------------------------------------------------- 문서 stale


def test_문서_stale은_경로별_최신본만_남긴다() -> None:
    block = [
        assistant("옛판", calls=[read_call("/doc.md", "d1")]),
        assistant("딴것", calls=[read_call("/other.md", "d2")]),
        assistant("새판", calls=[write_call("/doc.md", "d3")]),
    ]
    ctx, axes, seated = block_stage(block)

    DocStaleFilter().apply(ctx)

    assert contents(seated) == ["딴것", "새판"]


def test_문서_stale은_예산_밖이다() -> None:
    """낡은 판은 자리를 아껴서가 아니라 **틀렸기 때문에** 걷는다."""
    block = [
        assistant("옛판", calls=[read_call("/doc.md", "d1")]),
        assistant("더_옛판이_아닌_두번째", calls=[read_call("/doc.md", "d2")]),
        assistant("새판", calls=[write_call("/doc.md", "d3")]),
    ]
    ctx, axes, seated = block_stage(block, budget=0)

    DocStaleFilter().apply(ctx)

    assert contents(seated) == ["새판"]


def test_문서_stale은_patch도_최신성의_근거로_센다() -> None:
    block = [
        assistant("옛판", calls=[read_call("/doc.md", "d1")]),
        assistant("고침", calls=[patch_call("/doc.md", "d2")]),
    ]
    ctx, axes, seated = block_stage(block)

    DocStaleFilter().apply(ctx)

    assert contents(seated) == ["고침"]


# ------------------------------------------------------------------ 부류


def test_접근점_그룹은_툴콜_접기가_안_건드린다() -> None:
    """그 결과가 번호를 나르므로 되읽을 수 있고, 그 자체가 그 작업의 결론이다."""
    block = [
        assistant("읽는다", calls=[pinpoint_call([421], "p1")]),
        pinpoint_result("p1", [(421, 2)]),
        *_tool_turn("/a.py", "t1", general=True),
    ]
    ctx, axes, seated = block_stage(block, port=fake_port({421: None}))

    ToolPruneFilter().apply(ctx)

    assert roles(seated) == ["assistant", "tool", "assistant"]
    assert seated[0].get("tool_calls")   # 접근점 호출은 그대로 남는다
    assert "tool_calls" not in seated[2]  # 일반 그룹은 접혔다


def test_등재_그룹도_접근점이라_안_접힌다() -> None:
    block = [
        assistant("눕힌다", calls=[register_call(call_id="r1")]),
        register_result("r1", item_no=500),
    ]
    ctx, axes, seated = block_stage(block, port=fake_port({500: None}))

    ToolPruneFilter().apply(ctx)

    assert ctx.manifest().count() == 0


def test_탐색_그룹은_실렸던_번호를_마커로_남긴다() -> None:
    """질의를 다시 던지면 재현되므로 원문을 들고 있을 이유가 없다."""
    block = [
        assistant("찾는다", calls=[recall_call()]),
        recall_result(numbers=[7, 9]),
    ]
    ctx, axes, seated = block_stage(block)

    ToolPruneFilter().apply(ctx)

    assert roles(seated) == ["assistant", "assistant"]
    assert seated[1][FOLD_ITEMS_KEY] == [7, 9]
    assert "A search result is folded." in str(seated[1]["content"])
    assert "or repeat the same query." in str(seated[1]["content"])


def test_번호가_없는_탐색_결과에는_마커도_없다() -> None:
    block = [
        assistant("찾는다", calls=[recall_call()]),
        tool_result("q1", '{"hits": []}'),
    ]
    ctx, axes, seated = block_stage(block)

    ToolPruneFilter().apply(ctx)

    assert roles(seated) == ["assistant"]
    assert not any(FoldMarker.is_marker(msg) for msg in seated)


def test_todo_리스트는_일반_도구다() -> None:
    """추적 단위가 항목이 된 뒤로 «리스트가 끝났나»는 유지 가치의 눈금이 아니다."""
    block = [
        assistant("정리", calls=[todo_call("t1")]),
        todo_result("t1", ["completed", "in_progress"]),
    ]
    ctx, axes, seated = block_stage(block)

    ToolPruneFilter().apply(ctx)

    # 살아 있는 리스트든 끝난 리스트든 일반 그룹으로 한 거래에 접힌다.
    assert roles(seated) == ["assistant"]
    assert ctx.manifest().by_filter() == {"tool_prune": 1}
