"""항목 접기 — 옛 판을 걷고 살아 있는 가지에서 먼 구간을 마커 하나로 접는다.

과녁: **거리가 0보다 먼 구간만 접힌다** · **접는 순서는 거리 내림차순·시작 순서
오름차순** · **귀속된 접근점 그룹이 구간과 함께 진다** · **마커는 맨 앞 한
자리에만 서고 번호를 싣는다** · **번호를 안 나르는 구간은 좌표가 없어 보존된다**
· **옛 마커의 번호를 기계 칸에서 흡수한다** · **보호 메시지는 그 자리에 남는다**
· **예산 문
밖이되 번 토큰은 예산에 들어간다** · **같은 번호의 옛 판은 거리와 무관하게
지운다** · **판이 바뀐 결과는 마커로 바뀐다** · **판 수를 모르는 결과는 안
지운다** · **거리가 없는 구간은 보존된다** · **표가 비었거나 포트가 불가면
무동작**.
"""

from __future__ import annotations

from typing import List

from lncontext.window.filter_item_fold import ItemFoldFilter
from lncontext.window.fold_marker import (
    FOLD_ITEMS_KEY,
    MARKER_ROLE,
    FoldMarker,
)
from lncontext.window.message_ordinal import mark_protected
from window_stage import (
    assistant,
    block_stage,
    contents,
    deferred,
    fake_port,
    pinpoint_call,
    pinpoint_result,
    read_call,
    register_call,
    register_result,
    roles,
    tool_result,
    unavailable_port,
    user,
)

# 300 이 뿌리, 400 과 421 이 그 아래 두 가지, 500 이 400 아래.
_TREE = {421: 300, 500: 400, 400: 300, 300: None}


def _two_branches() -> List[dict]:
    """앞 가지(421)에서 한 작업 + 등재, 뒤 가지(500)에서 한 작업 + 등재."""
    return [
        user("옛 가지 작업"),
        assistant("눕힌다", calls=[register_call(call_id="r1")]),
        register_result("r1", item_no=421),
        user("새 가지 작업"),
        assistant("또 눕힌다", calls=[register_call(call_id="r2")]),
        register_result("r2", item_no=500),
        user("그 뒤"),
    ]


# ------------------------------------------------------------------ 구간 접기


def test_먼_구간이_귀속_그룹과_함께_마커_하나로_접힌다() -> None:
    """쓰기 그룹은 자기가 닫는 구간에 귀속된다 — 등재 앞의 작업이 그 내용이다."""
    ctx, _axes, seated = block_stage(_two_branches(), port=fake_port(_TREE))

    ItemFoldFilter().apply(ctx)

    assert roles(seated) == [
        MARKER_ROLE, "user", "assistant", "tool", "user"
    ]
    assert seated[0][FOLD_ITEMS_KEY] == [421]
    assert "work on the branch of nodes 421" in str(
        seated[0]["content"]
    )
    assert "Read it back with get_nodes." in str(
        seated[0]["content"]
    )
    assert contents(seated)[1] == "새 가지 작업"


def test_지연_도구_껍질로_온_창에서도_같은_마커가_선다() -> None:
    """호스트가 ``tool_call`` 껍질로 부르는 길 — 껍질을 못 벗기면 접기가 0회다."""
    wrapped = [
        user("옛 가지 작업"),
        assistant("눕힌다", calls=deferred([register_call(call_id="r1")])),
        register_result("r1", item_no=421),
        user("새 가지 작업"),
        assistant("또 눕힌다", calls=deferred([register_call(call_id="r2")])),
        register_result("r2", item_no=500),
        user("그 뒤"),
    ]
    ctx, _axes, seated = block_stage(wrapped, port=fake_port(_TREE))

    ItemFoldFilter().apply(ctx)

    assert roles(seated) == [MARKER_ROLE, "user", "assistant", "tool", "user"]
    assert seated[0][FOLD_ITEMS_KEY] == [421]
    assert contents(seated)[1] == "새 가지 작업"


def test_거리가_0인_구간은_안_접힌다() -> None:
    """살아 있는 가지 위의 연속 덩어리는 이 층이 아니라 뼈대 프룬의 몫이다."""
    ctx, _axes, seated = block_stage(
        _two_branches(), port=fake_port({500: 421, 421: 300, 300: None})
    )

    ItemFoldFilter().apply(ctx)

    assert not any(FoldMarker.is_marker(msg) for msg in seated)
    assert ctx.manifest().count() == 0


def test_거리가_없는_구간은_보존된다() -> None:
    """삭제됨·미상뿐인 좌표 — 모르는 것을 지우지 않는다."""
    ctx, _axes, seated = block_stage(
        _two_branches(), port=fake_port({500: None}, deleted=[421])
    )

    ItemFoldFilter().apply(ctx)

    assert contents(seated)[0] == "옛 가지 작업"
    assert not any(FoldMarker.is_marker(msg) for msg in seated)


def test_접는_순서는_먼_것부터_같은_거리면_오래된_것부터() -> None:
    messages = [
        user("아주 먼 가지"),
        assistant("눕힌다", calls=[register_call(call_id="r1")]),
        register_result("r1", item_no=700),   # 거리 2
        user("덜 먼 가지"),
        assistant("눕힌다", calls=[register_call(call_id="r2")]),
        register_result("r2", item_no=421),   # 거리 1
        user("살아 있는 가지"),
        assistant("눕힌다", calls=[register_call(call_id="r3")]),
        register_result("r3", item_no=500),
    ]
    port = fake_port({700: 421, 421: 300, 500: 400, 400: 300, 300: None})
    ctx, _axes, seated = block_stage(messages, port=port)

    ItemFoldFilter().apply(ctx)

    # 먼 구간(700·거리 2)이 먼저 접히고 그 다음이 421 구간이다.
    first, second = ctx.manifest().records()[:2]
    assert first.ordinals[0] == 0
    assert second.ordinals[0] == 3
    assert [msg[FOLD_ITEMS_KEY] for msg in seated
            if FoldMarker.is_marker(msg)] == [[700], [421, 700]]


def test_번호를_안_나르는_구간은_좌표가_없어_보존된다() -> None:
    """좌표를 못 만드는 사건만 있던 구간 — 접을 눈금이 없다.

    ``export_backup`` 이 경계이던 종전 규칙이 사라진 자리다: 번호를 안 나르는
    호출은 구간을 못 열고 못 닫는다.
    """
    messages = [
        user("옛 작업"),
        assistant("고친다", calls=[register_call(
            "mcp__ln-context__modify_item", "m1"
        )]),
        tool_result("m1", '{"ok": true}'),
        user("새 작업"),
        assistant("눕힌다", calls=[register_call(call_id="r2")]),
        register_result("r2", item_no=500),
    ]
    ctx, _axes, seated = block_stage(
        messages, port=fake_port({500: 400, 400: 300, 300: None})
    )

    ItemFoldFilter().apply(ctx)

    assert contents(seated)[0] == "옛 작업"
    assert not any(FoldMarker.is_marker(msg) for msg in seated)


def test_옛_마커의_번호를_기계_칸에서_흡수한다() -> None:
    messages = [
        FoldMarker.segment([777]),
        user("옛 가지 작업"),
        assistant("눕힌다", calls=[register_call(call_id="r1")]),
        register_result("r1", item_no=421),
        user("새 가지 작업"),
        assistant("또 눕힌다", calls=[register_call(call_id="r2")]),
        register_result("r2", item_no=500),
    ]
    ctx, _axes, seated = block_stage(
        messages, port=fake_port({**_TREE, 777: 300})
    )

    ItemFoldFilter().apply(ctx)

    assert seated[0][FOLD_ITEMS_KEY] == [421, 777]


def test_흡수는_문면이_아니라_키에서_한다() -> None:
    """문면을 고쳐도 이력이 안 끊긴다 — 키만이 진실이다."""
    stale_text = dict(
        FoldMarker.segment([777]), content="문면을 사람이 고쳐 놨다"
    )
    messages = [
        stale_text,
        assistant("눕힌다", calls=[register_call(call_id="r1")]),
        register_result("r1", item_no=421),
        assistant("또 눕힌다", calls=[register_call(call_id="r2")]),
        register_result("r2", item_no=500),
    ]
    ctx, _axes, seated = block_stage(
        messages, port=fake_port({**_TREE, 777: 300})
    )

    ItemFoldFilter().apply(ctx)

    assert seated[0][FOLD_ITEMS_KEY] == [421, 777]


def test_보호된_메시지는_접히지_않고_마커는_맨_앞_한_자리에만() -> None:
    messages = _two_branches()
    ctx, _axes, seated = block_stage(messages, port=fake_port(_TREE))
    mark_protected([seated[0]])  # 접힐 구간의 유저 말을 보호

    ItemFoldFilter().apply(ctx)

    assert contents(seated)[0] == "옛 가지 작업"
    assert sum(1 for msg in seated if FoldMarker.is_marker(msg)) == 1


def test_예산이_닫혀_있어도_접고_번_것은_예산에_들어간다() -> None:
    ctx, _axes, seated = block_stage(
        _two_branches(), budget=0, port=fake_port(_TREE)
    )

    ItemFoldFilter().apply(ctx)

    assert FoldMarker.is_marker(seated[0])
    assert ctx.manifest().credit() > 0


# ------------------------------------------------------------------ 옛 판


def test_같은_번호의_옛_판은_거리와_무관하게_지운다() -> None:
    """파일 최신성 표와 같은 문법 — 키가 경로에서 번호로 바뀐 것뿐이다."""
    messages = [
        assistant("눕힌다", calls=[register_call(call_id="r1")]),
        register_result("r1", item_no=421),
        user("중간 작업"),
        assistant("또 만진다", calls=[register_call(call_id="r2")]),
        register_result("r2", item_no=421),
    ]
    ctx, _axes, seated = block_stage(messages, port=fake_port({421: None}))

    ItemFoldFilter().apply(ctx)

    assert contents(seated) == ["중간 작업", "또 만진다", '{"item_no": 421}']
    assert not any(FoldMarker.is_marker(msg) for msg in seated)  # 마커 없음


def test_판이_바뀐_결과는_마커_하나로_바뀐다() -> None:
    """창에 그 번호의 더 새 결과가 없으면 되읽는 길을 남긴다."""
    messages = [
        assistant("읽는다", calls=[pinpoint_call([421])]),
        pinpoint_result(items=[(421, 2)]),
        user("그 뒤"),
    ]
    ctx, _axes, seated = block_stage(
        messages, port=fake_port({421: None}, revisions={421: 5})
    )

    ItemFoldFilter().apply(ctx)

    assert roles(seated) == [MARKER_ROLE, "user"]
    assert seated[0][FOLD_ITEMS_KEY] == [421]
    assert "Nodes 421 have been revised since" in str(
        seated[0]["content"]
    )


def test_판_수를_모르는_결과는_안_지운다() -> None:
    """판정 불가는 판정이 아니다 — 여기서 접으면 모르는 것이 먼저 지워진다."""
    messages = [
        assistant("읽는다", calls=[pinpoint_call([421])]),
        pinpoint_result(items=[(421, None)]),
        user("그 뒤"),
    ]
    ctx, _axes, seated = block_stage(
        messages, port=fake_port({421: None}, revisions={421: 5})
    )

    ItemFoldFilter().apply(ctx)

    assert len(seated) == 3
    assert ctx.manifest().count() == 0


def test_현재를_말하는_번호가_하나라도_있으면_그룹은_남는다() -> None:
    """번호 하나가 낡았다고 그룹째 지우면 나머지 번호의 좌표를 잃는다."""
    messages = [
        assistant("읽는다", calls=[pinpoint_call([421, 500])]),
        pinpoint_result(items=[(421, 2), (500, 3)]),
        user("그 뒤"),
    ]
    ctx, _axes, seated = block_stage(
        messages,
        port=fake_port({421: None, 500: None}, revisions={421: 9, 500: 3}),
    )

    ItemFoldFilter().apply(ctx)

    assert len(seated) == 3


# ------------------------------------------------------------------ 무동작


def test_접근점이_없으면_아무것도_안_한다() -> None:
    """아직 접근점이 없는 세션 — 기본 동작으로 물러나는 것이지 실패가 아니다."""
    ctx, _axes, seated = block_stage(
        [user("가"), assistant("나", calls=[read_call("/a.py", "c1")]),
         tool_result("c1", "본문")],
        port=fake_port({}),
    )

    ItemFoldFilter().apply(ctx)

    assert len(seated) == 3
    assert ctx.manifest().count() == 0


def test_포트가_불가면_아무것도_안_한다() -> None:
    ctx, _axes, seated = block_stage(
        _two_branches(), port=unavailable_port("저장소 없음")
    )

    ItemFoldFilter().apply(ctx)

    assert len(seated) == 7
    assert ctx.manifest().count() == 0
