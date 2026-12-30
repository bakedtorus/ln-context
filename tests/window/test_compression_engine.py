"""엔진 한 바퀴 — 조립된 체인의 **불변식**.

과녁 아홉: **결과에 고아 도구 결과가 없다**(툴콜 그룹의 원자성이 끝까지 산다) ·
**보호 메시지는 원형 그대로 남는다** · **창이 실제로 줄어든다** · **원 리스트를
안 건드린다** · **위생 상한이 메시지 개수를 막는다** · **접을 것이 없으면 그대로
돌려준다** · **포트를 안 주면 좌표 층이 무동작하고 그 사실이 적힌다** · **포트를
주면 먼 구간이 마커 하나로 접힌다** · **네트워크도 생성 모델도 안 문다**(이 파일
전체가 그 증명이다 — 아무 서버도 안 띄운다).
"""

from __future__ import annotations

import copy
import logging
from typing import List

import pytest

from lncontext.window.compression_engine import WindowCompressionEngine
from lncontext.window.fold_marker import FOLD_ITEMS_KEY, FoldMarker
from lncontext.window.message_formatter import Msg
from lncontext.window.message_ordinal import ORDINAL_KEY
from lncontext.window.token_count import (
    ESTIMATOR_CHAR_FALLBACK,
    ESTIMATOR_TOKENIZER,
    TokenEstimator,
)
from lncontext.window.window_config import WindowConfig
from window_stage import (
    assistant,
    call,
    fake_port,
    read_call,
    register_call,
    register_result,
    roles,
    tool_result,
    user,
)


def _busy_session(turns: int = 8) -> List[Msg]:
    """읽고 쓰고 되풀이하는 보통의 작업 구간."""
    messages: List[Msg] = []
    for index in range(turns):
        messages.append(user("계속"))
        messages.append(
            assistant(
                f"{index}번 읽는다",
                calls=[read_call("/src/a.py", f"c{index}")],
                reasoning="생각 " * 100,
            )
        )
        messages.append(tool_result(f"c{index}", "본문 " * 400))
        messages.append(
            assistant(f"{index}번 판단", calls=[call("bash", {"cmd": "ls"},
                                                  f"b{index}")])
        )
        messages.append(tool_result(f"b{index}", "출력 " * 200))
    return messages


def _no_orphan_tool_results(messages: List[Msg]) -> bool:
    """모든 ``tool`` 메시지 앞에 툴콜을 나른 assistant가 있는가."""
    owning = False
    for msg in messages:
        role = msg.get("role")
        if role == "assistant":
            owning = bool(msg.get("tool_calls"))
        elif role == "tool":
            if not owning:
                return False
        else:
            owning = False
    return True


def test_결과에_고아_도구_결과가_없다() -> None:
    engine = WindowCompressionEngine(WindowConfig(protect_last_n=5))

    result = engine.compress(
        _busy_session(), context_length=8000, actual_tokens=7500
    )

    assert _no_orphan_tool_results(result)


def test_보호_메시지는_원형_그대로_남는다() -> None:
    messages = _busy_session()
    tail = copy.deepcopy(messages[-5:])
    engine = WindowCompressionEngine(WindowConfig(protect_last_n=5))

    result = engine.compress(
        messages, context_length=8000, actual_tokens=7500
    )

    kept = result[-5:]
    assert roles(kept) == roles(tail)
    for after, before in zip(kept, tail):
        assert after["content"] == before["content"]
        assert after.get("tool_calls") == before.get("tool_calls")


def test_창이_실제로_줄어든다() -> None:
    messages = _busy_session()
    engine = WindowCompressionEngine(WindowConfig(protect_last_n=5))

    result = engine.compress(
        messages, context_length=8000, actual_tokens=7500
    )

    assert len(result) < len(messages)
    assert engine.last_manifest().credit() > 0


def test_예산이_수렴한다() -> None:
    """벌 목표를 세웠으면 실제로 그만큼 벌거나 밸브가 마저 벌어야 한다."""
    messages = _busy_session(12)
    engine = WindowCompressionEngine(WindowConfig(protect_last_n=5))

    engine.compress(messages, context_length=8000, actual_tokens=7800)

    # 목표와 번 것은 같은 내부 눈금으로 잰다 — tiktoken이든 char/4든.
    audit = engine.last_audit()
    assert audit is not None and audit.removal_target > 0
    assert audit.credited >= audit.removal_target


def test_외부_예산과_잔존목표를_같은_내부_눈금으로_환산한다(
    monkeypatch, caplog,
) -> None:
    """한쪽만 환산하면 최후 하드컷과 앞 필터가 서로 다른 저울을 쓴다."""
    monkeypatch.setattr(
        "lncontext.window.compression_engine.count_messages_tokens",
        lambda _messages: 400,
    )
    monkeypatch.setattr(
        "lncontext.window.compression_engine.token_estimator",
        lambda: TokenEstimator(
            mode=ESTIMATOR_CHAR_FALLBACK,
            label="char/4",
            fallback_reason="tiktoken absent (ImportError)",
        ),
    )
    engine = WindowCompressionEngine(
        WindowConfig(threshold=0.5, target_ratio=0.4, protect_last_n=1)
    )

    with caplog.at_level(logging.INFO):
        engine.compress(
            [user("한 메시지")],
            context_length=1000,
            actual_tokens=500,
            token_source="rough_manual",
        )

    coordinates = [
        record.getMessage() for record in caplog.records
        if "token coordinates" in record.getMessage()
    ]
    assert coordinates == [
        "token coordinates — external[rough_manual] 500 · "
        "internal[char/4 fallback: tiktoken absent (ImportError)] 400 · "
        "token scale 0.800 · "
        "removal budget[external] 100 · removal budget[internal] 80 · "
        "remaining cap[external] 400 · remaining cap[internal] 320"
    ]


def test_압축_감사는_무동작_이유와_앞뒤_토큰을_함께_말한다(
    monkeypatch, caplog,
) -> None:
    counts = iter((400, 390))
    monkeypatch.setattr(
        "lncontext.window.compression_engine.count_messages_tokens",
        lambda _messages: next(counts),
    )
    engine = WindowCompressionEngine(
        WindowConfig(threshold=0.5, target_ratio=0.4, protect_last_n=1)
    )

    with caplog.at_level(logging.INFO):
        engine.compress(
            [user("한 메시지")],
            context_length=1000,
            actual_tokens=350,
            token_source="rough_manual",
            request_reason="manual_force",
        )

    said = "\n".join(record.getMessage() for record in caplog.records)
    assert "request=manual_force" in said
    assert "trigger 500 (0.500)" in said
    assert "remaining target 400 (0.400)" in said
    assert "input 350 is at or below the remaining target 400" in said
    assert "internal tokens 400→390" in said
    assert "verdict=idle (input at or below the remaining target)" in said
    audit = engine.last_audit()
    assert audit is not None
    assert audit.internal_input == 400
    assert audit.internal_output == 390
    assert audit.external_target == 400


def test_준_리스트는_안_줄어들고_새_리스트가_나온다() -> None:
    """호스트가 같은 리스트를 계속 들고 있어도 안전해야 한다.

    편집은 엔진이 만든 작업 리스트 위에서 일어나므로, 부르는 쪽의 리스트는
    길이도 순서도 그대로다.
    """
    messages = _busy_session(4)
    before = list(messages)
    engine = WindowCompressionEngine(WindowConfig(protect_last_n=5))

    result = engine.compress(
        messages, context_length=6000, actual_tokens=5800
    )

    assert messages == before
    assert result is not messages


def test_메시지에는_내부_좌표가_찍힌다() -> None:
    """순서는 밖의 표가 아니라 메시지 안에 산다 — 사본 교체를 넘어 살기 위해.

    그래서 부르는 쪽이 준 dict에는 칸이 하나 는다. 이것은 숨은 부작용이 아니라
    설계다(:mod:`~lncontext.window.message_ordinal`).
    """
    messages = [user("가"), assistant("나")]
    engine = WindowCompressionEngine(WindowConfig(protect_last_n=5))

    engine.compress(messages, context_length=100000, actual_tokens=10)

    assert [msg[ORDINAL_KEY] for msg in messages] == [0, 1]


def test_접을_것이_없으면_그대로_돌려준다() -> None:
    messages = [user("가"), assistant("나")]
    engine = WindowCompressionEngine(WindowConfig(protect_last_n=5))

    result = engine.compress(
        messages, context_length=100000, actual_tokens=10
    )

    assert [msg["content"] for msg in result] == ["가", "나"]


def test_빈_열은_빈_열이다() -> None:
    engine = WindowCompressionEngine()

    assert engine.compress([], context_length=1000, actual_tokens=0) == []


def test_위생_상한이_메시지_개수를_막는다() -> None:
    tiny = [user(str(index)) for index in range(60)]
    engine = WindowCompressionEngine(
        WindowConfig(protect_last_n=5, hygiene_hard_message_limit=20)
    )

    result = engine.compress(tiny, context_length=100000, actual_tokens=10)

    assert len(result) <= 20


def _documented_session() -> List[Msg]:
    """앞 가지에서 한 작업 + 등재 + 다른 가지의 새 작업 + 그 가지의 등재."""
    return [
        *_busy_session(3),
        assistant("눕힌다", calls=[register_call(call_id="r1")]),
        register_result("r1", item_no=421),
        user("다음 화제"),
        assistant("또 눕힌다", calls=[register_call(call_id="r2")]),
        register_result("r2", item_no=500),
        user("이어서"),
        assistant("계속"),
    ]


def test_먼_구간은_마커_하나로_접힌다() -> None:
    """421 은 300 아래의 다른 가지 — 살아 있는 500 의 가지에서 한 걸음 멀다."""
    engine = WindowCompressionEngine(
        WindowConfig(protect_last_n=2),
        port=fake_port({421: 300, 500: 400, 400: 300, 300: None}),
    )

    result = engine.compress(
        _documented_session(), context_length=8000, actual_tokens=7500
    )

    markers = [msg for msg in result if FoldMarker.is_marker(msg)]
    assert markers
    assert 421 in markers[0][FOLD_ITEMS_KEY]
    assert "Read it back with get_nodes." in str(markers[0]["content"])
    assert [msg["content"] for msg in result[-2:]] == ["이어서", "계속"]


def test_포트를_안_주면_좌표_층이_무동작하고_그_사실이_적힌다(
    caplog,
) -> None:
    """조용한 기본값이 아니라 **소리 나는 부재**다 — 규칙 13의 그 자리."""
    engine = WindowCompressionEngine(WindowConfig(protect_last_n=2))

    with caplog.at_level(logging.WARNING):
        result = engine.compress(
            _documented_session(), context_length=8000, actual_tokens=7500
        )

    assert not any(FoldMarker.is_marker(msg) for msg in result)
    assert "port not injected" in caplog.text
    assert "segment fold, old revision removal and skeleton prune are" in (
        caplog.text
    )


def test_두_번_돌려도_같은_창이_나온다() -> None:
    """압축된 창을 다시 압축해도 더 접을 것이 없으면 그대로다(멱등의 자리)."""
    engine = WindowCompressionEngine(WindowConfig(protect_last_n=5))
    once = engine.compress(
        _busy_session(4), context_length=100000, actual_tokens=10
    )

    twice = engine.compress(once, context_length=100000, actual_tokens=10)

    assert [msg.get("content") for msg in twice] == [
        msg.get("content") for msg in once
    ]


def test_문턱이_판단을_설정에_맡긴다() -> None:
    engine = WindowCompressionEngine(WindowConfig(threshold=0.9))

    assert engine.needs_compression(8000, 10000) is False
    assert engine.needs_compression(9000, 10000) is True


# ------------------------------------------------------------ 계수기의 출처


def _estimator(mode: str) -> TokenEstimator:
    if mode == ESTIMATOR_TOKENIZER:
        return TokenEstimator(mode=mode, label="tiktoken:cl100k_base")
    return TokenEstimator(
        mode=mode, label="char/4", fallback_reason="tiktoken absent (ImportError)"
    )


def test_외부_값이_0이면_내부_계수기와_폴백을_따로_적는다(
    monkeypatch, caplog,
) -> None:
    """외부 눈금이 없다는 사실과 내부가 무엇으로 셌는지는 다른 칸이다."""
    monkeypatch.setattr(
        "lncontext.window.compression_engine.token_estimator",
        lambda: _estimator(ESTIMATOR_CHAR_FALLBACK),
    )
    engine = WindowCompressionEngine(WindowConfig(protect_last_n=5))

    with caplog.at_level(logging.INFO):
        engine.compress(
            _busy_session(4), context_length=8000, actual_tokens=0,
            token_source="none",
        )

    said = [
        record.getMessage() for record in caplog.records
        if "token coordinates" in record.getMessage()
    ]
    assert len(said) == 1
    assert "external[none] absent" in said[0]
    assert (
        "internal[char/4 fallback: tiktoken absent (ImportError)] " in said[0]
    )
    audit = engine.last_audit()
    assert audit is not None
    assert audit.token_source == "none"
    assert audit.internal_estimator.startswith("char/4 fallback: ")
    assert audit.estimated_external_output() == 0


@pytest.mark.parametrize(
    "mode", [ESTIMATOR_TOKENIZER, ESTIMATOR_CHAR_FALLBACK]
)
def test_계수기_갈래는_환산을_한_번_더_하지_않는다(monkeypatch, mode) -> None:
    """출처 표시는 표시일 뿐이다 — 어느 갈래든 배율은 «내부 ÷ 외부» 한 번이다."""
    monkeypatch.setattr(
        "lncontext.window.compression_engine.count_messages_tokens",
        lambda _messages: 400,
    )
    monkeypatch.setattr(
        "lncontext.window.compression_engine.token_estimator",
        lambda: _estimator(mode),
    )
    engine = WindowCompressionEngine(
        WindowConfig(threshold=0.5, target_ratio=0.4, protect_last_n=1)
    )

    engine.compress(
        [user("한 메시지")], context_length=1000, actual_tokens=500,
        token_source="provider_usage",
    )

    audit = engine.last_audit()
    assert audit is not None
    assert audit.scale == pytest.approx(0.8)
    assert audit.removal_target == 80
    assert audit.internal_target == 320
    assert audit.token_source == "provider_usage"
    assert audit.internal_estimator == _estimator(mode).describe()


def test_글자_폴백으로_세도_압축이_발동해_잔존_목표까지_줄인다(
    monkeypatch,
) -> None:
    """폴백 눈금 위에서도 예산과 잔존 목표는 같은 저울이다."""
    from lncontext.window import token_count

    monkeypatch.setattr(token_count, "_encoder", None)
    monkeypatch.setattr(token_count, "_encoder_checked", True)
    monkeypatch.setattr(
        token_count, "_fallback_reason", "tiktoken absent (ImportError)"
    )
    engine = WindowCompressionEngine(WindowConfig(protect_last_n=5))
    messages = _busy_session()

    assert engine.needs_compression(7500, 8000)
    engine.compress(messages, context_length=8000, actual_tokens=7500)

    audit = engine.last_audit()
    assert audit is not None
    assert audit.internal_estimator.startswith("char/4 fallback: ")
    assert audit.internal_output < audit.internal_input
    assert audit.internal_output <= audit.internal_target
