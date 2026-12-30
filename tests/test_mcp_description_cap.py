"""MCP 문면 상한 — 요구값의 해석과, 우리가 보내는 문면이 그 안에 드는가.

**왜 이 시험이 있나.** Claude Code 는 MCP 서버의 ``instructions`` 와 도구 설명
하나하나를 ``CLAUDE_CODE_MAX_MCP_DESCRIPTION_LENGTH`` 에서 자른다. 전역 설치기는
:data:`~lncontextservice.mcp_description_cap.CAP_REQUIRED` 를 그 값으로 적고 SessionStart
훅은 그 값보다 작으면 경고하지만, 설명서나 도구 설명이 그 값보다 길어지는 날에는
설치기를 돌린 세션도 잘린 문면을 받는다 — 그리고 아무도 그것을 알리지 않는다.
그래서 «우리가 보내는 모든 문면 ≤ 요구값»을 여기서 계산으로 지킨다. 넘치면 문면을
줄이거나 요구값을 올리는 것이 다음 걸음이다.

광고하는 도구 전량은 저장소 없이 서는 카탈로그(:func:`~lncontextservice.surface.
tool_catalog.default_catalog`)에서 읽는다 — 서버가 저장소를 못 찾았을 때 광고하는
그 한 벌이고, 저장소가 선 조립도 같은 조립기를 지난다.
"""

from __future__ import annotations

from typing import List

import pytest

from lncontextservice.mcp_description_cap import (
    CAP_REQUIRED,
    CAP_STATE_ABSENT,
    CAP_STATE_SUFFICIENT,
    CAP_STATE_TOO_SMALL,
    CAP_STATE_UNPARSABLE,
    CAP_VARIABLE,
    CLAUDE_CODE_DEFAULT_CAP,
    effective_description_cap,
)
from lncontextservice.plugin_skill import (
    MANUAL_MAX_CHARS,
    SESSION_START_TRANSPORT,
    mcp_instructions,
)
from lncontextservice.surface.tool_catalog import default_catalog


# ------------------------------------------------------------------ 해석


def test_an_absent_variable_is_the_claude_code_default() -> None:
    cap = effective_description_cap({})

    assert cap.state == CAP_STATE_ABSENT
    assert cap.raw_value is None
    assert cap.effective_characters == CLAUDE_CODE_DEFAULT_CAP
    assert not cap.is_sufficient()


@pytest.mark.parametrize("raw", ["", "lots", "32_000", "3.2e4", "32000chars"])
def test_a_value_that_is_not_a_decimal_integer_has_no_known_cap(raw: str) -> None:
    cap = effective_description_cap({CAP_VARIABLE: raw})

    assert cap.state == CAP_STATE_UNPARSABLE
    assert cap.raw_value == raw
    assert cap.effective_characters is None
    assert not cap.is_sufficient()


@pytest.mark.parametrize("raw, characters", [("2048", 2048), ("-1", -1)])
def test_a_smaller_value_is_too_small(raw: str, characters: int) -> None:
    cap = effective_description_cap({CAP_VARIABLE: raw})

    assert cap.state == CAP_STATE_TOO_SMALL
    assert cap.effective_characters == characters
    assert not cap.is_sufficient()


@pytest.mark.parametrize(
    "raw, characters",
    [(str(CAP_REQUIRED), CAP_REQUIRED), (" 64000\n", 64000)],
)
def test_an_equal_or_larger_value_is_sufficient(raw: str, characters: int) -> None:
    cap = effective_description_cap({CAP_VARIABLE: raw})

    assert cap.state == CAP_STATE_SUFFICIENT
    assert cap.raw_value == raw
    assert cap.effective_characters == characters
    assert cap.is_sufficient()


# ------------------------------------------------------------------ 게이트


def test_the_manual_budget_fits_under_the_required_cap() -> None:
    assert MANUAL_MAX_CHARS <= CAP_REQUIRED


def test_the_server_instructions_fit_under_the_required_cap() -> None:
    instructions = mcp_instructions()
    short = mcp_instructions(SESSION_START_TRANSPORT)

    assert len(instructions) <= CAP_REQUIRED, len(instructions)
    assert len(short) <= CAP_REQUIRED, len(short)


def test_every_advertised_tool_description_fits_under_the_required_cap() -> None:
    catalog = default_catalog()
    assert catalog

    over: List[str] = []
    for spec in catalog:
        description = spec.advertised()["description"]
        if len(description) > CAP_REQUIRED:
            over.append(f"{spec.name}: {len(description)} characters")

    assert not over, (
        f"tool descriptions over the {CAP_REQUIRED}-character cap that "
        "Claude Code is configured to keep:\n  " + "\n  ".join(over)
    )
