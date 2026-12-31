"""토큰 계수 — **형제 칸을 안 세면 예산이 안 닫힌다**.

과녁 셋: **``tool_calls`` 도 센다**(본문 계수가 절대 못 보는 형제 칸이다 — 안
세면 툴콜 그룹을 접어 번 것이 0으로 보인다) · **빈 문자열은 0이다** · **외부
tokenizer를 부르지 않는다**(``tiktoken`` 이 설치돼 있어도 글자 수로만 센다).

그리고 **어느 계수기로 셌는지가 값으로 나간다**. 글자
환산 상수의 주인은 이 모듈 하나다 — 설정의 마지막 예산 폴백도 그것을 읽는다.
"""

from __future__ import annotations

import os
import subprocess
import sys
import types
from typing import List

import pytest

from lncontext.window import token_count
from lncontext.window.token_count import (
    CHARS_PER_TOKEN,
    ESTIMATOR_CHAR_FALLBACK,
    MESSAGE_OVERHEAD_TOKENS,
    TokenEstimator,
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


# ------------------------------------------------------------ 계수기의 출처


def test_tiktoken이_있어도_부르지_않고_글자로_센다(monkeypatch: pytest.MonkeyPatch) -> None:
    """설치된 ``tiktoken`` 의 ``get_encoding`` 은 어휘 파일을 내려받을 수 있다 — 한 번도 부르지 않는다."""
    asked: List[str] = []

    def get_encoding(name: str) -> None:
        asked.append(name)
        raise AssertionError("tiktoken.get_encoding was called")

    installed = types.ModuleType("tiktoken")
    installed.get_encoding = get_encoding  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "tiktoken", installed)

    assert count_tokens("가" * 40) == 40 // CHARS_PER_TOKEN + 1
    assert count_message_tokens(user("abcdefgh")) == MESSAGE_OVERHEAD_TOKENS + 8 // CHARS_PER_TOKEN + 1
    assert token_estimator().mode == ESTIMATOR_CHAR_FALLBACK
    assert asked == []


def test_새_프로세스도_tiktoken을_import하지_않는다() -> None:
    """모듈을 처음 읽는 때와 세는 때 모두다 — ``sys.modules`` 에 이름이 생기지 않는다."""
    program = (
        "import sys\n"
        "from lncontext.window.token_count import count_tokens, token_estimator\n"
        "count_tokens('abcd'); token_estimator()\n"
        "print('tiktoken' in sys.modules)\n"
    )
    ran = subprocess.run(
        [sys.executable, "-c", program], capture_output=True, text=True, encoding="utf-8", timeout=60,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(path for path in sys.path if path)},
    )
    assert (ran.returncode, ran.stdout.strip()) == (0, "False"), ran.stderr


def test_계수기는_언제나_글자_추정이고_사유가_없다() -> None:
    estimator = token_estimator()

    assert estimator == TokenEstimator(mode=ESTIMATOR_CHAR_FALLBACK, label=f"char/{CHARS_PER_TOKEN}")
    assert estimator.fallback_reason == ""
    assert estimator.describe() == f"char/{CHARS_PER_TOKEN}"


def test_폴백_사유가_있으면_문면에_싣는다() -> None:
    estimator = TokenEstimator(ESTIMATOR_CHAR_FALLBACK, "char/4", "tokenizer absent")

    assert estimator.describe() == "char/4 fallback: tokenizer absent"


@pytest.mark.parametrize(
    "text",
    [
        "한국어 문장은 음절 하나가 한 글자다",
        "English prose counts letters and spaces",
        "def f(x):\n    return x  # 주석 comment",
        '{"tool": "read_file", "args": {"path": "/src/a.py"}}',
    ],
)
def test_글자_추정은_언어와_무관하게_글자_수로_센다(text: str) -> None:
    """바이트가 아니라 글자다 — 한국어 한 음절이 세 바이트로 부풀지 않는다."""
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
