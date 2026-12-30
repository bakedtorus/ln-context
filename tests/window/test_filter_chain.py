"""체인 조립 — **슬롯은 성질로, 위치 마법은 0**.

과녁 다섯: **목록 끝에 필터를 더해도 그 필터가 특별한 자리를 안 가진다**(v0.2의
«마지막 원소 = 주입 필터»가 그 마법이었다) · **분할기가 없거나 둘이면 조립이
거절된다** · **한 필터가 두 자리를 겸할 수 없다** · **블록 필터는 블록마다
순서대로 돈다** · **밸브는 블록 순회가 닫힌 뒤에 돈다**.
"""

from __future__ import annotations

from typing import List

import pytest

from lncontext.window.compression_context import CompressionContext
from lncontext.window.filter_chain import FilterChain
from lncontext.window.filter_structure_splitter import StructureSplitter
from lncontext.window.window_config import WindowConfig
from lncontext.window.window_filter import WindowFilter
from lncontext.window.earned_budget import EarnedBudget
from window_stage import UNBOUNDED, assistant, formatter, user


class _Recorder(WindowFilter):
    """돌 때마다 자기 이름과 «지금 블록에 앉아 있나»를 적는 필터."""

    def __init__(self, label: str, log: List[str]) -> None:
        self._label = label
        self._log = log

    @property
    def name(self) -> str:
        return self._label

    def apply(self, ctx: CompressionContext) -> None:
        seated = "블록" if ctx.block_axes() is not None else "전창"
        self._log.append(f"{self._label}:{seated}")


class _Valve(_Recorder):
    @property
    def is_emergency(self) -> bool:
        return True


class _Splitter(_Recorder):
    @property
    def is_splitter(self) -> bool:
        return True


class _Both(_Recorder):
    @property
    def is_splitter(self) -> bool:
        return True

    @property
    def is_emergency(self) -> bool:
        return True


def _ctx(messages: list) -> CompressionContext:
    return CompressionContext(
        messages,
        WindowConfig(protect_last_n=0),
        formatter(),
        EarnedBudget(UNBOUNDED),
        0,
    )


def test_목록_끝의_필터는_특별한_자리를_안_가진다() -> None:
    """위치 마법 0 — 끝에 더한 것도 그냥 블록 필터다."""
    log: List[str] = []
    chain = FilterChain(
        [StructureSplitter(), _Recorder("가", log), _Recorder("나중에_더함", log)]
    )

    assert chain.block_filter_names() == ["가", "나중에_더함"]
    assert chain.emergency_names() == []


def test_분할기가_없으면_조립이_거절된다() -> None:
    log: List[str] = []

    with pytest.raises(ValueError) as raised:
        FilterChain([_Recorder("가", log)])

    assert "splitter" in str(raised.value)


def test_분할기가_둘이면_조립이_거절된다() -> None:
    log: List[str] = []

    with pytest.raises(ValueError):
        FilterChain([_Splitter("첫", log), _Splitter("둘째", log)])


def test_한_필터가_두_자리를_겸할_수_없다() -> None:
    log: List[str] = []

    with pytest.raises(ValueError) as raised:
        FilterChain([_Both("겸직", log)])

    assert "겸직" in str(raised.value)


def test_블록_필터는_블록마다_밸브는_전창에서_돈다() -> None:
    log: List[str] = []
    chain = FilterChain(
        [StructureSplitter(), _Recorder("블록가", log), _Valve("밸브", log),
         _Recorder("블록나", log)]
    )
    messages = [user("가"), assistant("나"), user("다"), assistant("라")]

    chain.run(_ctx(messages))

    # 블록 필터는 목록 순서대로, 밸브는 블록 순회가 닫힌 뒤에.
    assert log[:2] == ["블록가:블록", "블록나:블록"]
    assert log[-1] == "밸브:전창"


def test_블록_순회가_닫히면_축이_사라진다() -> None:
    log: List[str] = []
    ctx = _ctx([user("가"), assistant("나")])

    FilterChain([StructureSplitter(), _Recorder("블록", log)]).run(ctx)

    assert ctx.block_axes() is None


def test_분할기_전에는_창을_못_읽는다() -> None:
    """구조 위배는 조용한 None이 아니라 올라오는 실패다."""
    ctx = _ctx([user("가")])

    with pytest.raises(RuntimeError) as raised:
        ctx.window()

    assert "splitter" in str(raised.value)
