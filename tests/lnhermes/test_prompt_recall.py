"""Hermes's prompt recall handler beside the warm-up."""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Iterator, List

import pytest
from hook_stage import HookStage
from host_stage import FakeHostContext, agent_stub
from write_stage import CONCEPT

from lncontextservice.hooks.hook_site import HookSite
from lnhermes import prompt_recall, register
from lnhermes.plugin_registration import INJECTION_HOOK, INJECTION_TARGET, INJECTION_TARGET_KEY
from lnhermes.plugin_skill import warm_up_manual
from lnhermes.window_context_engine import WindowContextEngine

SESSION = "S-recall"
TIDE = "항구 조석 관측 기록을 남기는 순서"
MESSAGE = f"{TIDE}를 다시 확인해 주세요"


@pytest.fixture()
def stage(tmp_path: Path) -> Iterator[HookStage]:
    built = HookStage(tmp_path / "project")
    try:
        yield built
    finally:
        built.close()


@pytest.fixture()
def host(stage: HookStage) -> FakeHostContext:
    ctx = FakeHostContext()
    register(ctx)
    agent_stub().cwd = str(stage.root)
    ctx.engines[0].on_session_start(SESSION, model="qwen", context_length=8000)
    return ctx


@pytest.fixture()
def asked(monkeypatch: pytest.MonkeyPatch) -> List[Any]:
    found: List[Any] = []
    inner = HookSite.prompt_recall
    monkeypatch.setattr(HookSite, "prompt_recall", lambda self, parts: found.append(parts) or inner(self, parts))
    return found


def _turn(host: FakeHostContext, turn: Any, message: Any = MESSAGE, **facts: Any) -> Any:
    return host.hook(INJECTION_HOOK, 1)(
        user_message=message, session_id=SESSION, turn_id=turn, task_id="t", is_first_turn=False, model="qwen",
        **{"platform": "cli", **facts})


def test_the_recall_goes_to_the_user_message_and_the_warm_up_stays_the_same(
    stage: HookStage, host: FakeHostContext,
) -> None:
    tide = stage.plant(TIDE, CONCEPT)
    warm_up = host.hook(INJECTION_HOOK)
    before = warm_up(user_message=MESSAGE, session_id=SESSION, is_first_turn=True)
    recalled = _turn(host, "turn-1")
    after = warm_up(user_message="다음", session_id=SESSION, is_first_turn=False)
    assert set(recalled) == {"context"} and f"#{tide} " in recalled["context"]
    assert before == after == {"context": warm_up_manual(), INJECTION_TARGET_KEY: INJECTION_TARGET}


def test_one_turn_searches_once(stage: HookStage, host: FakeHostContext, asked: List[Any]) -> None:
    stage.plant(TIDE, CONCEPT)
    first = _turn(host, "turn-1")
    assert _turn(host, "turn-1") == first and len(asked) == 1
    assert _turn(host, "turn-2") is None and len(asked) == 2  # the node was put in already in this model context
    assert _turn(host, "turn-1") == first and _turn(host, "turn-2") is None and len(asked) == 2


@pytest.mark.parametrize("fails", [False, True])
def test_two_calls_at_once_for_one_turn_search_once_and_get_one_answer(
    monkeypatch: pytest.MonkeyPatch, fails: bool,
) -> None:
    recall = prompt_recall.HermesPromptRecall()
    together, second_waits = threading.Barrier(2), threading.Event()
    searched: List[int] = []

    class _Watched(prompt_recall._InFlight):  # noqa: SLF001 — tells when the second call has begun to wait
        def __init__(self) -> None:
            super().__init__()
            wait = self.done.wait
            self.done.wait = lambda timeout=None: second_waits.set() or wait(timeout)  # type: ignore[method-assign]

    def search(*_: Any) -> str:
        searched.append(len(searched))
        second_waits.wait(5)
        if fails:
            raise RuntimeError("the search broke")
        return f"answer {searched[-1]}"

    def call(_: int) -> Any:
        together.wait(5)
        return recall(user_message=MESSAGE, session_id=SESSION, turn_id="turn-1")

    monkeypatch.setattr(prompt_recall, "_InFlight", _Watched)
    monkeypatch.setattr(recall, "_recalled", search)
    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(call, range(2)))
    assert second_waits.is_set() and searched == [0]
    assert answers == [None if fails else {"context": "answer 0"}] * 2
    assert _again(recall) == answers[0] and searched == [0] and recall._inflight == {}  # noqa: SLF001


def _again(recall: prompt_recall.HermesPromptRecall) -> Any:
    return recall(user_message=MESSAGE, session_id=SESSION, turn_id="turn-1")


def test_a_child_never_gets_the_kept_answer_of_its_parent_s_turn(
    stage: HookStage, host: FakeHostContext, asked: List[Any],
) -> None:
    stage.plant(TIDE, CONCEPT)
    first = _turn(host, "turn-1")
    assert first is not None
    assert _turn(host, "turn-1", platform="subagent") is None
    assert _turn(host, "turn-2", platform="subagent") is None
    assert _turn(host, "turn-1") == first and len(asked) == 1
    _turn(host, "turn-2")
    assert len(asked) == 2  # the child's call kept nothing for the turn


def test_the_kept_answers_are_bounded_and_the_oldest_goes_first(
    host: FakeHostContext, asked: List[Any], monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(prompt_recall, "MAX_KEPT_TURNS", 2)
    for turn in ("a", "b", "a", "c"):  # asking for "a" again makes "b" the oldest
        _turn(host, turn)
    assert len(asked) == 3
    _turn(host, "a")
    assert len(asked) == 3
    _turn(host, "b")
    assert len(asked) == 4


@pytest.mark.parametrize("message", [None, "", "  ", ["multi", "part"], {"text": MESSAGE}, 7, "네", f"<task-notification>{MESSAGE}"])
def test_other_messages_search_nothing(host: FakeHostContext, asked: List[Any], message: Any) -> None:
    assert _turn(host, "turn-1", message) is None
    assert asked == []


def test_a_delegated_child_and_an_unknown_session_are_not_answered(
    stage: HookStage, host: FakeHostContext, asked: List[Any],
) -> None:
    stage.plant(TIDE, CONCEPT)
    assert _turn(host, "turn-1", platform="subagent") is None
    assert host.hook(INJECTION_HOOK, 1)(user_message=MESSAGE, session_id="S-other", turn_id="t") is None
    assert host.hook(INJECTION_HOOK, 1)(user_message=MESSAGE, session_id=None, turn_id="t") is None
    assert asked == []


def test_a_failure_outside_the_recall_does_not_reach_the_turn(
    host: FakeHostContext, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    def broken(_: Any = None) -> None:
        raise RuntimeError("the session table broke")

    monkeypatch.setattr(WindowContextEngine.registry(), "hold_exact", broken)
    with caplog.at_level(logging.ERROR, logger="lnhermes.prompt_recall"):
        assert _turn(host, "turn-1") is None
    assert "this turn continues without it" in caplog.text
