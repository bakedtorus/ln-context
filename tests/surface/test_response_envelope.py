"""응답 그릇 벗기기 — 기록 판정과 문맥 결속이 함께 쓰는 한 함수.

과녁: 1) 아는 세 꼴(JSON 문자열·text 블록 하나의 ``content`` 봉투·text 블록 하나의
내용 블록 열)과 그것들이 겹친 꼴에서 표면 객체가 나온다 2) 블록 둘·text 가 아닌
블록은 debug 와 함께 «없음» 3) 세 꼴 어느 것도 아닌 값은 warning 한 줄과 «없음»
4) 판정은 하지 않는다 — ``ok`` 가 거짓이거나 ``isError`` 가 켜진 객체도 그대로 답한다.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List

import pytest

from lncontextservice.surface.response_envelope import surface_object_of

LOGGER = "lncontextservice.surface.response_envelope"
SURFACE: Dict[str, Any] = {"ok": True, "result": {"node_no": 3}, "client_context": "ctx-a"}


def _blocks(*texts: Any) -> List[Dict[str, Any]]:
    """Claude Code 의 MCP PostToolUse ``tool_response`` 꼴 — the design mcp__stub__echo 응답 꼴."""
    return [{"type": "text", "text": one} for one in texts]


def _envelope(*texts: Any) -> Dict[str, Any]:
    return {"content": _blocks(*texts), "isError": False}


@pytest.mark.parametrize(
    "value",
    [
        json.dumps(SURFACE),
        _envelope(json.dumps(SURFACE)),
        _blocks(json.dumps(SURFACE)),
        SURFACE,
        json.dumps(_envelope(json.dumps(SURFACE))),
        json.dumps(_blocks(json.dumps(SURFACE))),
    ],
    ids=["string", "envelope", "block_list", "object", "string_of_envelope", "string_of_list"],
)
def test_every_known_wrapping_yields_the_surface_object(value: Any) -> None:
    assert surface_object_of(value) == SURFACE


def test_the_function_does_not_judge_the_object() -> None:
    refused = {"ok": False, "isError": True, "client_context": "ctx-a"}
    assert surface_object_of(_blocks(json.dumps(refused))) == refused


@pytest.mark.parametrize(
    "value",
    [
        _blocks(json.dumps(SURFACE), json.dumps(SURFACE)),
        [{"type": "image", "data": "x"}],
        [{"type": "text", "text": 5}],
        [],
        {"content": _blocks(json.dumps(SURFACE), json.dumps(SURFACE))},
        {"content": [{"type": "image", "data": "x"}]},
        {"content": "not a list"},
        "not json",
    ],
    ids=[
        "two_blocks", "image_block", "non_string_text", "empty_list",
        "envelope_two_blocks", "envelope_image", "envelope_not_a_list", "plain_text",
    ],
)
def test_other_blocks_are_none_with_a_debug_line(value: Any, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert surface_object_of(value) is None
    assert any(one.levelno == logging.DEBUG for one in caplog.records)
    assert not any(one.levelno >= logging.WARNING for one in caplog.records)


@pytest.mark.parametrize("value", [None, 7, 1.5, True])
def test_an_unknown_shape_is_none_with_one_warning(value: Any, caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        assert surface_object_of(value) is None
    warned = [one for one in caplog.records if one.levelno == logging.WARNING]
    assert len(warned) == 1 and "unknown shape" in warned[0].getMessage()


def test_four_layers_are_unwrapped_and_a_fifth_is_none() -> None:
    value: Any = SURFACE
    for _ in range(4):
        value = json.dumps(value)
    assert surface_object_of(value) == SURFACE
    assert surface_object_of(json.dumps(value)) is None
