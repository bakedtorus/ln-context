"""토큰 계수 — **형제 칸을 안 세면 예산이 안 닫힌다**.

과녁 셋: **``tool_calls`` 도 센다**(본문 계수가 절대 못 보는 형제 칸이다 — 안
세면 툴콜 그룹을 접어 번 것이 0으로 보인다) · **빈 문자열은 0이다** · **계수기가
없어도 답을 낸다**(``tiktoken`` 부재는 알려진 경계이지 실패가 아니다).

그리고 **어느 계수기로 셌는지가 값으로 나간다**: 부재·인코딩 생성
실패·encode 실패 세 폴백이 각자 사유를 달고, 인코더가 서면 그 이름을 단다. 글자
환산 상수의 주인은 이 모듈 하나다 — 설정의 마지막 예산 폴백도 그것을 읽는다.
"""

from __future__ import annotations

import sys
import types
from typing import Any, List

import pytest

from lncontext.window import token_count
from lncontext.window.token_count import (
    CHARS_PER_TOKEN,
    ESTIMATOR_CHAR_FALLBACK,
    ESTIMATOR_TOKENIZER,
    MESSAGE_OVERHEAD_TOKENS,
    count_message_tokens,
    count_messages_tokens,
    count_tokens,
    token_estimator,
)
from lncontext.window.window_config import WindowConfig
from window_stage import assistant, read_call, user


def test_빈_문자열은_0이다() -> None:
    assert count_tokens("") == 0


def test_형제_칸인_tool_calls도_센다() -> None:
    plain = assistant("같은 산문")
    with_calls = assistant("같은 산문", calls=[read_call("/아주/긴/경로.py")])

    assert count_message_tokens(with_calls) > count_message_tokens(plain)


def test_메시지에는_고정_오버헤드가_붙는다() -> None:
    assert count_message_tokens({"role": "user"}) == MESSAGE_OVERHEAD_TOKENS


def test_열_전체는_각_메시지의_합이다() -> None:
    messages = [user("가"), assistant("나")]

    assert count_messages_tokens(messages) == sum(
        count_message_tokens(msg) for msg in messages
    )


def test_계수기가_없어도_답을_낸다(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """``tiktoken`` 부재는 알려진 경계다 — 글자로 내려앉되 0을 안 낸다."""
    monkeypatch.setattr(token_count, "_encoder", None)
    monkeypatch.setattr(token_count, "_encoder_checked", True)

    assert count_tokens("가" * 40) == 40 // CHARS_PER_TOKEN + 1
    assert count_tokens("가") > 0


# ------------------------------------------------------------ 계수기의 출처


@pytest.fixture
def fresh_counter(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """계수기를 아직 안 세운 프로세스 — 시험이 끝나면 원래 상태로 돌아간다."""
    monkeypatch.setattr(token_count, "_encoder", None)
    monkeypatch.setattr(token_count, "_encoder_checked", False)
    monkeypatch.setattr(token_count, "_fallback_reason", "")
    monkeypatch.setattr(token_count, "_encode_failures", 0)
    monkeypatch.setattr(token_count, "_encode_failure_reason", "")
    return monkeypatch


class _Encoder:
    """글자 하나를 토큰 하나로 세는 가짜 인코더 — 실패도 시킬 수 있다."""

    def __init__(self, fail: bool = False) -> None:
        self._fail = fail

    def encode(self, text: str) -> List[int]:
        if self._fail:
            raise ValueError("disallowed special token")
        return [ord(char) for char in text]


def _fake_tiktoken(encoder: Any = None, build_error: Exception = None) -> Any:
    module = types.ModuleType("tiktoken")

    def get_encoding(name: str) -> Any:
        if build_error is not None:
            raise build_error
        return encoder

    module.get_encoding = get_encoding  # type: ignore[attr-defined]
    return module


def test_tokenizer가_없으면_글자_폴백과_사유를_단다(fresh_counter) -> None:  # type: ignore[no-untyped-def]
    fresh_counter.setitem(sys.modules, "tiktoken", None)

    assert count_tokens("가" * 40) == 40 // CHARS_PER_TOKEN + 1
    estimator = token_estimator()
    assert estimator.mode == ESTIMATOR_CHAR_FALLBACK
    assert estimator.label == f"char/{CHARS_PER_TOKEN}"
    assert "tiktoken absent" in estimator.fallback_reason
    assert estimator.describe().startswith(f"char/{CHARS_PER_TOKEN} fallback: ")


def test_인코딩을_못_세우면_그_사유로_폴백한다(fresh_counter) -> None:  # type: ignore[no-untyped-def]
    fresh_counter.setitem(
        sys.modules, "tiktoken",
        _fake_tiktoken(build_error=OSError("no network for encoding file")),
    )

    assert count_tokens("abcdefgh") == 8 // CHARS_PER_TOKEN + 1
    estimator = token_estimator()
    assert estimator.mode == ESTIMATOR_CHAR_FALLBACK
    assert "could not be built" in estimator.fallback_reason
    assert "no network for encoding file" in estimator.describe()


def test_tokenizer가_서면_그_이름을_단다(fresh_counter) -> None:  # type: ignore[no-untyped-def]
    fresh_counter.setitem(
        sys.modules, "tiktoken", _fake_tiktoken(encoder=_Encoder())
    )

    assert count_tokens("가나다") == 3
    estimator = token_estimator()
    assert estimator.mode == ESTIMATOR_TOKENIZER
    assert estimator.describe() == "tiktoken:cl100k_base"
    assert estimator.fallback_reason == ""


def test_encode가_실패하면_글자로_세고_그_수를_드러낸다(  # type: ignore[no-untyped-def]
    fresh_counter, caplog,
) -> None:
    """인코더가 섰는데 한 계수 안에 두 눈금이 섞였다 — 조용히 넘기지 않는다."""
    fresh_counter.setitem(
        sys.modules, "tiktoken", _fake_tiktoken(encoder=_Encoder(fail=True))
    )

    with caplog.at_level("WARNING"):
        assert count_tokens("abcd") == 4 // CHARS_PER_TOKEN + 1
        count_tokens("efgh")

    estimator = token_estimator()
    assert estimator.mode == ESTIMATOR_TOKENIZER
    assert estimator.encode_failures == 2
    assert "disallowed special token" in estimator.encode_failure_reason
    assert "2 texts at char/" in estimator.describe()
    warnings = [
        record for record in caplog.records
        if "tiktoken encoding failed" in record.getMessage()
    ]
    assert len(warnings) == 1


@pytest.mark.parametrize(
    "text",
    [
        "한국어 문장은 음절 하나가 한 글자다",
        "English prose counts letters and spaces",
        "def f(x):\n    return x  # 주석 comment",
        '{"tool": "read_file", "args": {"path": "/src/a.py"}}',
    ],
)
def test_글자_폴백은_언어와_무관하게_글자_수로_센다(  # type: ignore[no-untyped-def]
    fresh_counter, text,
) -> None:
    """바이트가 아니라 글자다 — 한국어 한 음절이 세 바이트로 부풀지 않는다."""
    fresh_counter.setitem(sys.modules, "tiktoken", None)

    assert count_tokens(text) == len(text) // CHARS_PER_TOKEN + 1


def test_설정의_마지막_폴백은_이_모듈의_상수를_읽는다(  # type: ignore[no-untyped-def]
    monkeypatch,
) -> None:
    """사본이 있으면 한쪽만 바뀐다 — 상수를 바꾸면 설정의 예산도 따라 바뀐다."""
    config = WindowConfig()
    before = config.removal_budget(0, 0, 40000)
    monkeypatch.setattr(token_count, "CHARS_PER_TOKEN", CHARS_PER_TOKEN * 2)

    after = config.removal_budget(0, 0, 40000)

    assert before == int(40000 // CHARS_PER_TOKEN * (1.0 - 0.75))
    assert after == int(40000 // (CHARS_PER_TOKEN * 2) * (1.0 - 0.75))
