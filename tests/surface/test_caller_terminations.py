"""호출자 종료 세대 — 훅의 종료가 서버의 그 호출자 장부만 비운다.

과녁:

- 순수 규칙 — 종료 세대는 파일 하나의 단조 계수기에서 나오고, 상한은 옛 세대부터
  버리며, 꼴이 틀린 항목은 «종료 없음»으로 접히지 않는다.
- 세션 운용 파일 — ``forget_caller`` 가 쓰기 집합·written_nos 삭제와 같은 쓰기로
  종료 세대를 적고, 깨진 구획은 :class:`SessionStateUnreadable` 이다.
- 서버 쪽 대조 — 새 세대만 그 호출자의 장부를 비우고, 같은 세대의 반복은 멱등이며,
  옛 세대·사라진 항목은 새 장부를 지우지 않는다. 형제·부모의 장부는 그대로다. 읽기
  실패는 «비웠다»가 아니라 생략 보류(고지)로 드러난다. 종료 원천이 없는 원천은
  종전 그대로다.

실 프로세스 둘(direct MCP 서버 ⊥ 훅)의 왕복은 ``tests/hooks/test_direct_subagent_stop_process``
가 진다.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from lncontext.body import product_stage_ids as ids
from lncontext.interface_text import NOTICE_BODIES_SENT_IN_FULL, NOTICE_CONTEXT_EPOCH_CLEARED
from lncontextservice.surface.call_attribution import CallerResolution, attributed_as, main_session_of
from lncontextservice.surface.caller_ledgers import CallerEpochs, CallerScopedBodies
from lncontextservice.surface.caller_terminations import (
    CALLER_TERMINATIONS,
    MAX_TERMINATIONS,
    TERMINATION_COUNTER,
    TerminationWatch,
    record_termination,
    termination_of,
)
from lncontextservice.surface.delivered_bodies import SUSPENDED_STATE_UNREADABLE
from lncontextservice.surface.session_state import (
    ROLE_IDS,
    SessionKey,
    SessionStateFile,
    SessionStateUnreadable,
)

PARENT = "claude:s1"
CHILD = "claude:s1/agent:a1"
SIBLING = "claude:s1/agent:a2"


# ------------------------------------------------------------ 순수 규칙


def test_generations_come_from_one_monotonic_counter() -> None:
    state: dict = {"generation": "g1"}
    assert record_termination(state, CHILD, 1.0) == 1
    assert record_termination(state, SIBLING, 2.0) == 2
    assert record_termination(state, CHILD, 3.0) == 3
    assert state[TERMINATION_COUNTER] == 3
    assert termination_of(state, CHILD) == ("g1", 3)
    assert termination_of(state, SIBLING) == ("g1", 2)
    assert termination_of(state, PARENT) is None
    assert termination_of(None, CHILD) is None


def test_the_cap_drops_the_oldest_generations_and_a_readded_caller_does_not_restart() -> None:
    state: dict = {"generation": "g1"}
    for one in range(MAX_TERMINATIONS + 2):
        record_termination(state, f"claude:s/agent:{one}", float(one))
    records = state[CALLER_TERMINATIONS]
    assert len(records) == MAX_TERMINATIONS
    assert "claude:s/agent:0" not in records and "claude:s/agent:1" not in records
    # 버려진 호출자가 다시 끝나도 1 이 아니라 계수기의 다음 값이다.
    assert record_termination(state, "claude:s/agent:0", 9.0) == MAX_TERMINATIONS + 3


@pytest.mark.parametrize("broken", [
    {CALLER_TERMINATIONS: []},
    {CALLER_TERMINATIONS: {CHILD: {"generation": "3"}}},
    {CALLER_TERMINATIONS: {CHILD: "3"}},
])
def test_a_malformed_termination_is_not_read_as_none(broken: dict) -> None:
    with pytest.raises(ValueError):
        termination_of({"generation": "g1", **broken}, CHILD)


def test_the_watch_takes_newer_keeps_same_and_ignores_older_or_absent(
    caplog: pytest.LogCaptureFixture,
) -> None:
    watch = TerminationWatch(CHILD)
    assert watch.latest(None) is None
    assert watch.latest(("g1", 2)) == ("g1", 2)
    assert watch.latest(("g1", 2)) == ("g1", 2)
    with caplog.at_level(logging.WARNING, logger="lncontextservice.surface.caller_terminations"):
        assert watch.latest(("g1", 1)) == ("g1", 2)
    assert "older than" in caplog.text
    assert watch.latest(None) == ("g1", 2)
    assert watch.latest(("g1", 5)) == ("g1", 5)
    # 파일이 새로 태어났으면 그 세대를 받는다.
    assert watch.latest(("g2", 1)) == ("g2", 1)


# ------------------------------------------------------------ 세션 운용 파일


def test_forget_caller_records_the_generation_in_the_same_write(tmp_path: Path) -> None:
    state = SessionStateFile(tmp_path / "session_state.json")
    state.set_role_ids_for(CHILD, (ids.IMPLEMENTER_ID,))
    state.set_role_ids_for(SIBLING, (ids.REVIEWER_ID,))
    assert state.termination_of(CHILD) is None

    assert state.forget_caller(CHILD) is True
    document = json.loads(state.path.read_text(encoding="utf-8"))
    assert CHILD not in document["sessions"]
    assert document["sessions"][SIBLING][ROLE_IDS] == [ids.REVIEWER_ID]
    assert state.termination_of(CHILD) == (state.generation(), 1)
    assert state.termination_of(SIBLING) is None
    # 지운 것이 없어도 종료 세대는 적힌다 — 장부는 서버 메모리에만 있을 수 있다.
    assert state.forget_caller(CHILD) is False
    assert state.termination_of(CHILD) == (state.generation(), 2)


def test_a_broken_termination_section_is_unreadable_not_absent(tmp_path: Path) -> None:
    state = SessionStateFile(tmp_path / "session_state.json")
    state.forget_caller(CHILD)
    document = json.loads(state.path.read_text(encoding="utf-8"))
    document[CALLER_TERMINATIONS] = {CHILD: {"generation": None}}
    state.path.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(SessionStateUnreadable):
        state.termination_of(CHILD)


# ------------------------------------------------------------ 서버 쪽 대조


def _ledger(state: SessionStateFile, *, terminations: bool = True) -> CallerScopedBodies:
    def epochs(caller: str) -> CallerEpochs:
        session = main_session_of(caller)
        return CallerEpochs(
            lambda: state.session_epoch_token(session), caller,
            termination_reader=(lambda: state.termination_of(caller)) if terminations else None,
        )

    return CallerScopedBodies(None, epochs)


def _as(caller: str) -> CallerResolution:
    return CallerResolution(caller_key=caller)


def _seed(ledger: CallerScopedBodies, item_no: int, *callers: str) -> None:
    for caller in callers:
        with attributed_as(_as(caller)):
            assert ledger.refreshed() == ()
            ledger.record(item_no, 1)
            assert ledger.remembers(item_no, 1)


def test_a_termination_clears_only_that_callers_ledger_once(tmp_path: Path) -> None:
    state = SessionStateFile(tmp_path / "session_state.json")
    state.announce_epoch(SessionKey("claude", "s1"), "startup")
    ledger = _ledger(state)
    _seed(ledger, 7, PARENT, CHILD, SIBLING)

    state.forget_caller(CHILD)

    with attributed_as(_as(CHILD)):
        notices = ledger.refreshed()
        assert [one.kind for one in notices] == [NOTICE_CONTEXT_EPOCH_CLEARED]
        assert not ledger.remembers(7, 1)
        ledger.record(7, 1)
        # 같은 세대의 반복은 아무것도 비우지 않는다(멱등).
        assert ledger.refreshed() == ()
        assert ledger.remembers(7, 1)
    for caller in (PARENT, SIBLING):
        with attributed_as(_as(caller)):
            assert ledger.refreshed() == ()
            assert ledger.remembers(7, 1)


def test_a_ledger_opened_after_the_termination_keeps_its_new_state(tmp_path: Path) -> None:
    state = SessionStateFile(tmp_path / "session_state.json")
    state.announce_epoch(SessionKey("claude", "s1"), "startup")
    state.forget_caller(CHILD)
    ledger = _ledger(state)
    _seed(ledger, 9, CHILD)
    with attributed_as(_as(CHILD)):
        assert ledger.refreshed() == ()
        assert ledger.remembers(9, 1)


def test_an_older_or_vanished_generation_does_not_clear_the_new_state(tmp_path: Path) -> None:
    state = SessionStateFile(tmp_path / "session_state.json")
    state.announce_epoch(SessionKey("claude", "s1"), "startup")
    state.forget_caller(CHILD)
    state.forget_caller(CHILD)
    ledger = _ledger(state)
    _seed(ledger, 9, CHILD)

    document = json.loads(state.path.read_text(encoding="utf-8"))
    document[CALLER_TERMINATIONS][CHILD]["generation"] = 1  # 늦게 도착한 옛 세대
    state.path.write_text(json.dumps(document), encoding="utf-8")
    with attributed_as(_as(CHILD)):
        assert ledger.refreshed() == ()
        assert ledger.remembers(9, 1)

    document[CALLER_TERMINATIONS].pop(CHILD)  # 상한 축출로 사라진 항목
    state.path.write_text(json.dumps(document), encoding="utf-8")
    with attributed_as(_as(CHILD)):
        assert ledger.refreshed() == ()
        assert ledger.remembers(9, 1)


def test_an_unreadable_termination_suspends_elision_instead_of_claiming_a_reset(
    tmp_path: Path,
) -> None:
    state = SessionStateFile(tmp_path / "session_state.json")
    state.announce_epoch(SessionKey("claude", "s1"), "startup")
    ledger = _ledger(state)
    _seed(ledger, 7, CHILD)
    document = json.loads(state.path.read_text(encoding="utf-8"))
    document[CALLER_TERMINATIONS] = {CHILD: {"generation": "x"}}
    state.path.write_text(json.dumps(document), encoding="utf-8")

    with attributed_as(_as(CHILD)):
        notices = ledger.refreshed()
        assert [one.kind for one in notices] == [NOTICE_BODIES_SENT_IN_FULL]
        assert notices[0].values["reason_tag"] == SUSPENDED_STATE_UNREADABLE
        assert ledger.suspended_reason() == SUSPENDED_STATE_UNREADABLE
        assert not ledger.remembers(7, 1)


def test_a_source_without_a_termination_reader_is_unchanged(tmp_path: Path) -> None:
    """종료 읽기를 안 받은 원천은 종료 세대를 보지 않는다."""
    state = SessionStateFile(tmp_path / "session_state.json")
    state.announce_epoch(SessionKey("claude", "s1"), "startup")
    ledger = _ledger(state, terminations=False)
    _seed(ledger, 7, CHILD)
    state.forget_caller(CHILD)
    with attributed_as(_as(CHILD)):
        assert ledger.refreshed() == ()
        assert ledger.remembers(7, 1)
