"""설치 명령 한 번이면 그 세션이 곧바로 저장소를 쓴다.

* 위치는 hermes-webui 가 그 턴 스레드에 넣은 env 를 먼저 읽고, 다른 스레드의 env 는 섞이지 않으며,
  상대 경로는 위치가 아니고, webui 가 없으면 hermes-agent 에게 묻는다;
* 세션은 턴마다 자리를 다시 묻고, 옮겼으면 그 자리의 저장소로 따라가며, 같은 자리·빈 답은 그대로 둔다;
* 부재 안내의 두 자리(첫 턴 주입·도구 거절)가 그 자리로 들어가는 같은 한 줄과 자리 이름을 싣고,
  자리를 모르는 안내와 stdio 서버의 거절은 그대로다.
"""

from __future__ import annotations

import json
import logging
import shlex
import sys
import threading
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Iterator

import pytest
from host_stage import agent_stub
from test_window_context_engine import _planted_store

from lninstallbase.locations import InstallerLocations
from lncontextservice.surface.mcp_server import _store_absent_refusal
from lnhermes.host_facts import resolve_host_cwd
from lnhermes.project_founding import (
    CONSENT_INSTRUCTION,
    OFFER_INSTRUCTION,
    founding_command,
    founding_invitation,
    founding_notice,
)
from lnhermes.session_store import resolve_session_store
from lnhermes.surface_registry import SurfaceRegistry
from lnhermes.window_context_engine import WindowContextEngine
from lncontext.window.window_config import WindowConfig

SENTINEL = "SENTINEL_PYTHONPATH=/src /python -m lninstaller project"


@pytest.fixture()
def stamped(monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setattr(InstallerLocations, "project_command", lambda self: SENTINEL)
    return SENTINEL


@pytest.fixture()
def webui() -> Iterator[SimpleNamespace]:
    """hermes-webui 의 api.config 꼴 — 턴 스레드마다 env 사전을 쥔 thread-local 하나."""
    module = ModuleType("api.config")
    module._thread_ctx = threading.local()  # type: ignore[attr-defined]
    previous = sys.modules.get("api.config")
    sys.modules["api.config"] = module
    try:
        yield SimpleNamespace(module=module, context=module._thread_ctx)  # type: ignore[attr-defined]
    finally:
        if previous is None:
            sys.modules.pop("api.config", None)
        else:
            sys.modules["api.config"] = previous


# ------------------------------------------------------------ 위치 읽기


def test_the_webui_turn_env_wins_over_the_agent_answer(webui: SimpleNamespace, tmp_path: Path) -> None:
    agent_stub().cwd = "/opt/hermes"
    webui.context.env = {"TERMINAL_CWD": str(tmp_path)}
    assert resolve_host_cwd() == str(tmp_path)
    assert agent_stub().cwd_calls == 0, "the agent is not asked when the turn env answers"


def test_another_threads_turn_env_does_not_leak(webui: SimpleNamespace, tmp_path: Path) -> None:
    agent_stub().cwd = str(tmp_path / "agent")
    webui.context.env = {"TERMINAL_CWD": str(tmp_path / "this-turn")}
    seen: list[str] = []
    other = threading.Thread(target=lambda: seen.append(resolve_host_cwd()))
    other.start()
    other.join()
    assert seen == [str(tmp_path / "agent")]
    assert resolve_host_cwd() == str(tmp_path / "this-turn")


def test_without_webui_the_agent_is_asked(tmp_path: Path) -> None:
    assert "api.config" not in sys.modules
    agent_stub().cwd = str(tmp_path)
    assert resolve_host_cwd() == str(tmp_path)


def test_a_turn_env_without_the_key_falls_to_the_agent(webui: SimpleNamespace, tmp_path: Path) -> None:
    webui.context.env = {"HERMES_HOME": "/x"}
    agent_stub().cwd = str(tmp_path)
    assert resolve_host_cwd() == str(tmp_path)


@pytest.mark.parametrize("relative", [".", "./", "project"])
def test_a_relative_location_is_no_location(
    relative: str, webui: SimpleNamespace, caplog: pytest.LogCaptureFixture
) -> None:
    webui.context.env = {"TERMINAL_CWD": relative}
    with caplog.at_level(logging.ERROR, logger="lnhermes.host_facts"):
        assert resolve_host_cwd() == ""
    assert any("relative working directory" in record.getMessage() for record in caplog.records)
    webui.context.env = {}
    agent_stub().cwd = relative
    assert resolve_host_cwd() == ""


# ------------------------------------------------------------ 자리 따라가기


def _engine_at(webui: SimpleNamespace, cwd: Path, session_id: str) -> WindowContextEngine:
    webui.context.env = {"TERMINAL_CWD": str(cwd)}
    engine = WindowContextEngine(WindowConfig())
    engine.on_session_start(session_id, model="qwen", context_length=8000)
    return engine


def test_a_moved_session_follows_to_the_new_places_store(
    webui: SimpleNamespace, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    first, second = tmp_path / "yoga", tmp_path / "a-noble"
    first.mkdir()
    second.mkdir()
    planted = _planted_store(second)
    engine = _engine_at(webui, first, "S-moved")
    assert not engine.store_for_call().found()
    webui.context.env = {"TERMINAL_CWD": str(second)}
    with caplog.at_level(logging.INFO, logger="lnhermes.window_context_engine"):
        engine.supply_for_turn("S-moved", is_first_turn=False)
    assert engine.store_for_call().found()
    assert planted["database"] in engine.store_for_call().statement()
    assert any(f"moved from {first} to {second}" in record.getMessage() for record in caplog.records)


def test_a_store_founded_at_the_session_place_is_used_on_the_next_call(
    webui: SimpleNamespace, tmp_path: Path
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    engine = _engine_at(webui, project, "S-founded")
    assert not engine.store_for_call().found()
    _planted_store(project)
    assert engine.store_for_call().found(), "the installer's store is used by this session's next call"


def test_the_same_place_or_an_empty_answer_changes_nothing(webui: SimpleNamespace, tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    engine = _engine_at(webui, project, "S-still")
    assert engine.follow_host_location() is False
    webui.context.env = {}
    agent_stub().cwd = None
    assert engine.follow_host_location() is False
    _planted_store(project)
    assert engine.store_for_call().found(), "the pinned place is kept when the host does not answer"


def test_a_session_started_without_a_place_takes_it_on_its_first_turn(
    webui: SimpleNamespace, tmp_path: Path
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    _planted_store(project)
    webui.context.env = {"TERMINAL_CWD": "."}
    engine = WindowContextEngine(WindowConfig())
    engine.on_session_start("S-late", model="qwen", context_length=8000)
    assert not engine.store_for_call().found()
    webui.context.env = {"TERMINAL_CWD": str(project)}
    assert engine.follow_host_location() is True
    assert engine.store_for_call().found()


# ------------------------------------------------------------ 부재 안내의 한 줄


def test_the_founding_line_changes_into_the_place(stamped: str, tmp_path: Path) -> None:
    place = tmp_path / "with space"
    assert founding_command(str(place)) == f"cd {shlex.quote(str(place))} && {stamped}"
    assert founding_command() == stamped


def test_both_notices_carry_the_same_line_and_name_the_place(stamped: str, tmp_path: Path) -> None:
    place = str(tmp_path / "a-noble")
    line = founding_command(place)
    notice, invitation = founding_notice(place), founding_invitation(place)
    assert line in notice and line in invitation
    assert f"at {place}, where this session stands" in notice
    assert f"at {place}, where this session stands" in invitation
    assert "that project directory" not in notice + invitation
    assert CONSENT_INSTRUCTION in founding_notice() and OFFER_INSTRUCTION in founding_invitation()


def test_the_empty_surface_refusal_carries_the_line_into_the_place(stamped: str, tmp_path: Path) -> None:
    store = resolve_session_store(str(tmp_path))
    assert store.remedy_command == founding_command(str(tmp_path))
    server = SurfaceRegistry().doors_for(store, "S-empty")
    answer = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                            "params": {"name": "get_nodes", "arguments": {"node_nos": [1]}}})
    assert answer is not None
    # The refusal's values as written, not the repr or JSON of the answer: both double a Windows path's
    # backslashes.
    said = "\n".join(_strings([json.loads(content["text"]) for content in answer["result"]["content"]]))
    assert shlex.quote(str(tmp_path)) in said
    assert f"cd {shlex.quote(str(tmp_path))} && {stamped}" in said


def test_the_stdio_refusal_without_a_line_keeps_the_located_free_command(stamped: str) -> None:
    refusal = _store_absent_refusal("no store here")
    assert f"'remedy_command': '{stamped}'" in str(refusal) or stamped in str(refusal)
    assert "cd " not in str(refusal)


def _strings(value: object) -> list[str]:
    """Every string value inside *value* (dicts, lists and tuples walked)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _strings(item)]
    if isinstance(value, (list, tuple)):
        return [text for item in value for text in _strings(item)]
    return []
