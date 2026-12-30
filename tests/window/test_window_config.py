"""설정 — **모르는 키는 거절하고**, 만든 값은 끝까지 그대로 흐른다.

과녁 넷: **유령 노브를 못 적는다**(배선 없는 기능에는 노브가 없다) · **오타는
기본값으로 조용히 되돌아가지 않는다** · **역전 설정은 거절된다**(조기 발동 +
거의 미압축이 정상처럼 보이는 것을 막는다) · **예산 산술의 4단 폴백이 0을 안
낸다**.
"""

from __future__ import annotations

import pytest

from lncontext.window.window_config import (
    DEFAULT_EMERGENCY_TOOL_RESULT_KEEP_CHARS,
    WindowConfig,
    target_token_count,
)


def test_모르는_키는_거절한다() -> None:
    """v0.2의 유령 노브 이름을 적으면 그 자리에서 막힌다."""
    with pytest.raises(ValueError) as raised:
        WindowConfig.from_mapping({"memory_injection": {"enabled": True}})

    assert "memory_injection" in str(raised.value)
    assert "threshold" in str(raised.value)  # 아는 키 목록을 함께 싣는다.


def test_오타는_기본값으로_되돌아가지_않는다() -> None:
    with pytest.raises(ValueError) as raised:
        WindowConfig.from_mapping({"target_rasio": 0.5})

    assert "target_rasio" in str(raised.value)


def test_아는_키만_있으면_그_값이_선다() -> None:
    config = WindowConfig.from_mapping(
        {"protect_last_n": 3, "emergency_tool_result_keep_chars": 64}
    )

    assert config.protect_last_n == 3
    assert config.emergency_tool_result_keep_chars == 64
    assert config.threshold == WindowConfig().threshold  # 안 적은 것은 기본값


def test_기본값은_한_자리에서_온다() -> None:
    assert (
        WindowConfig().emergency_tool_result_keep_chars
        == DEFAULT_EMERGENCY_TOOL_RESULT_KEEP_CHARS
    )


def test_문턱이_목표보다_낮으면_거절한다() -> None:
    """두 값이 뒤바뀐 설정 — 조용히 clamp하면 미압축이 정상처럼 보인다."""
    with pytest.raises(ValueError) as raised:
        WindowConfig(threshold=0.5, target_ratio=0.8)

    assert "threshold" in str(raised.value)


@pytest.mark.parametrize(
    "value", [0.0, -0.1, 1.5],
)
def test_비율은_0과_1_사이여야_한다(value: float) -> None:
    with pytest.raises(ValueError):
        WindowConfig(target_ratio=value)


def test_보호수는_음수가_안_된다() -> None:
    with pytest.raises(ValueError):
        WindowConfig(protect_last_n=-1)


# ---------------------------------------------------------------- 예산 산술


def test_예산_1단_창크기와_실제토큰을_다_알면_차이다() -> None:
    config = WindowConfig()

    assert config.removal_budget(9000, 10000, 0) == 9000 - int(10000 * 0.6)


def test_예산_2단_창크기만_알면_문턱과_목표의_차이다() -> None:
    config = WindowConfig()

    assert config.removal_budget(0, 10000, 0) == int(10000 * (0.8 - 0.6))


def test_예산_3단_실제토큰만_알면_상대_축소비로_깎는다() -> None:
    config = WindowConfig()

    assert config.removal_budget(8000, 0, 0) == int(8000 * (1.0 - 0.75))


def test_예산_4단_아무것도_모르면_글자로_추정한다() -> None:
    config = WindowConfig()

    assert config.removal_budget(0, 0, 40000) == int(10000 * (1.0 - 0.75))


def test_잴_것이_있으면_어느_단에서도_0을_안_낸다() -> None:
    """0이면 압축이 발동한 채 아무것도 안 하고 끝나는데, 그 무동작은 조용하다.

    잴 것이 정말 아무것도 없을 때(창 크기·토큰·글자 전부 0)만 0이다 — 그때는
    접을 것도 없으므로 0이 정직한 답이다.
    """
    config = WindowConfig()

    assert config.removal_budget(9000, 10000, 0) > 0
    assert config.removal_budget(0, 10000, 0) > 0
    assert config.removal_budget(8000, 0, 0) > 0
    assert config.removal_budget(0, 0, 40000) > 0
    assert config.removal_budget(0, 0, 0) == 0


def test_목표_보유량_공식의_자리는_하나다() -> None:
    config = WindowConfig()

    assert config.target_tokens(10000) == target_token_count(10000, 0.6)


def test_창_크기를_모르면_압축을_안_판단한다() -> None:
    config = WindowConfig()

    assert config.needs_compression(999999, 0) is False
    assert config.needs_compression(8000, 10000) is True
    assert config.needs_compression(7999, 10000) is False
