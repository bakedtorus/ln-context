"""Hermes 호출 귀속 — 결속한 Hermes 세션 key 가 호출자이고, 호출자 단위 칸은 연결의 것이다.

과녁:

- 결속한 세션이 ``hermes:<session_id>`` 면 그 key 가 호출자다. 다른 호스트·결속 전은 ``None``
  (다른 규칙이 답한다). 꼴이 깨진 Hermes key 는 크게 남기고 귀속하지 않는다.
- 귀속 결과는 «문 자체가 호출자»라, 호출 동안 :func:`active_caller`(호출자 단위 칸)는 비고
  :func:`attributed_caller_key`(판의 호출자 칸)는 그 key 다. 다른 귀속은 둘이 같다.
- direct 의 세션 문 seam 은 조회가 늘 비고 결속은 문의 세션 key 다.
"""

from __future__ import annotations

import logging

import pytest

from lncontextservice.surface.call_attribution import (
    CallerResolution,
    active_caller,
    attributed_as,
    attributed_caller_key,
)
from lncontextservice.surface.hermes_call_attribution import (
    HermesDoorAttribution,
    resolve_hermes_caller,
)
from lncontextservice.surface.revision_caller import revision_caller_key


def test_a_connection_bound_to_a_hermes_session_is_that_caller() -> None:
    resolution = resolve_hermes_caller(lambda: "hermes:S-1")
    assert resolution == CallerResolution(caller_key="hermes:S-1", door_is_caller=True)
    assert resolution is not None and resolution.attributed()


@pytest.mark.parametrize("bound", ["", "claude:S-1", "codex:T-1", "claude:S-1/agent:a"])
def test_other_hosts_and_unbound_connections_are_not_hermes_calls(bound: str) -> None:
    assert resolve_hermes_caller(lambda: bound) is None


@pytest.mark.parametrize("bound", ["hermes:", "hermes:  ", "hermes:S-1/agent:a"])
def test_a_malformed_hermes_binding_is_loud_and_not_attributed(
    bound: str, caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="lncontextservice.surface.hermes_call_attribution"):
        assert resolve_hermes_caller(lambda: bound) is None
    assert "not one Hermes session key" in caplog.text


def test_the_door_is_the_caller_so_caller_slots_stay_on_the_connection() -> None:
    resolution = resolve_hermes_caller(lambda: "hermes:S-1")
    with attributed_as(resolution):
        assert active_caller() == ""
        assert attributed_caller_key() == "hermes:S-1"
        assert revision_caller_key() == "hermes:S-1"
    assert attributed_caller_key() == ""
    assert revision_caller_key() is None


def test_other_attributions_answer_both_questions_with_one_key() -> None:
    with attributed_as(CallerResolution(caller_key="codex:T-1/agent:T-2")):
        assert active_caller() == "codex:T-1/agent:T-2"
        assert attributed_caller_key() == "codex:T-1/agent:T-2"
    with attributed_as(CallerResolution(reason_tag="no_tool_use_id")):
        assert active_caller() == ""
        assert attributed_caller_key() == ""
        assert revision_caller_key() is None


def test_the_direct_door_seam_has_no_records_and_binds_its_session() -> None:
    door = HermesDoorAttribution("hermes:S-1")
    assert door.lookup("any-tool-use") is None
    assert door.bound_session() == "hermes:S-1"
    with pytest.raises(ValueError):
        HermesDoorAttribution("claude:S-1")
