"""Hermes 라우팅 — 명시 세션은 정확 일치만, 축출은 다른 세션으로 강등하지 않는다.

호스트는 등록된 싱글턴을 세션마다 deepcopy 하고 그 사본에 ``on_session_start`` 를 쏜다.
서로 다른 저장소의 65개 세션을 세워 상한(64)을 한 칸 넘기고:

- 축출된 첫 세션의 후속 훅은 **아무 사본도** 먹이지 않고(교차 주입 0), 도구는 그
  세션의 미제공을 응답으로 말한다(교차 쓰기 0).
- 그 첫 세션의 사본이 매 턴 종료 훅을 받으면 **제 식별과 제 사본으로** 돌아오고,
  다음 훅은 그 사본을 먹인다.
- 부모의 스칼라를 물려받은 사본은 부모의 식별로 재등록하지 않는다.
- 식별 없는 부름은 최근 사본 문(``resolve_latest``)을 쓰지 않는다.
"""

from __future__ import annotations

import copy
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pytest
from host_stage import FakeHostContext, agent_stub

from lncontext.store.store_discovery import STORE_DIRECTORY_NAME, STORE_FILE_NAME
from lnhermes import register
from lnhermes.plugin_registration import INJECTION_HOOK, INJECTION_KEY
from lnhermes.session_registry import MAX_TRACKED_SESSIONS
from lnhermes.surface_doors import SessionNotRouted, SurfaceDoors, session_store_of
from lnhermes.surface_registry import SurfaceRegistry
from lnhermes.window_context_engine import WindowContextEngine

SESSIONS = MAX_TRACKED_SESSIONS + 1


def _project(root: Path, name: str) -> Path:
    directory = root / name
    (directory / STORE_DIRECTORY_NAME).mkdir(parents=True)
    (directory / STORE_DIRECTORY_NAME / STORE_FILE_NAME).touch()
    return directory


class _Host:
    """등록된 싱글턴 하나와 세션마다 뜬 사본 — 주입은 누가 냈는지 적는 대역이다."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.ctx = FakeHostContext()
        register(self.ctx)
        self.singleton: WindowContextEngine = self.ctx.engines[0]
        self.engines: Dict[str, WindowContextEngine] = {}
        self.supplied: List[Tuple[str, str]] = []  # (사본의 세션, 물은 세션)
        self._spy(self.singleton, "<singleton>")

    def _spy(self, engine: WindowContextEngine, owner: str) -> None:
        def supply(session_id: str, is_first_turn: Optional[bool] = None) -> str:
            del is_first_turn
            self.supplied.append((owner, session_id))
            return f"coordinates of {owner}"

        engine.supply_for_turn = supply  # type: ignore[method-assign]
        engine.supply_targets_system_prompt = (  # type: ignore[method-assign]
            lambda session_id: False
        )

    def start(self, session_id: str) -> WindowContextEngine:
        agent_stub().cwd = str(_project(self.root, session_id))
        twin = copy.deepcopy(self.singleton)
        self._spy(twin, session_id)
        twin.on_session_start(session_id, model="qwen", context_length=8000)
        self.engines[session_id] = twin
        return twin

    def inject(self, session_id: Optional[str]) -> Optional[Dict[str, str]]:
        return self.ctx.hook(INJECTION_HOOK)(
            user_message="계속", session_id=session_id, is_first_turn=False
        )


def _crossed(host: _Host) -> List[Tuple[str, str]]:
    return [(owner, asked) for owner, asked in host.supplied if owner != asked]


@pytest.fixture()
def crowded(tmp_path: Path) -> _Host:
    host = _Host(tmp_path)
    for index in range(SESSIONS):
        host.start(f"S{index}")
    return host


def test_예순다섯째_세션이_첫_세션을_축출한다(crowded: _Host) -> None:
    registry = WindowContextEngine.registry()

    assert registry.tracked() == MAX_TRACKED_SESSIONS
    assert registry.resolve_exact("S0") is None
    for index in range(1, SESSIONS):
        assert registry.resolve_exact(f"S{index}") is crowded.engines[f"S{index}"]


def test_축출된_첫_세션의_후속_훅은_아무_사본도_먹이지_않는다(
    crowded: _Host, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="lnhermes.plugin_registration"):
        assert crowded.inject("S0") is None

    assert crowded.supplied == []  # 싱글턴도 다른 세션의 사본도 안 불렸다
    assert "this turn gets no injection" in caplog.text
    assert "no other session's instance is used" in caplog.text

    for index in range(1, SESSIONS):
        answered = crowded.inject(f"S{index}")
        assert answered == {INJECTION_KEY: f"coordinates of S{index}"}
    assert _crossed(crowded) == []


def test_축출된_세션의_도구는_남의_저장소를_안_쓴다(
    crowded: _Host, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    for index in range(1, SESSIONS):
        store = session_store_of(f"S{index}")
        assert store.found()
        assert Path(store.paths()[0]).resolve().is_relative_to(
            (tmp_path / f"S{index}").resolve()
        )

    # 호스트의 «지금 자리»가 다른 세션을 가리켜도 그 자리를 빌리지 않는다.
    agent_stub().cwd = str(tmp_path / "S7")
    with pytest.raises(SessionNotRouted):
        session_store_of("S0")

    built: List[Any] = []
    doors = SurfaceDoors(registry=SurfaceRegistry(builder=built.append))
    with caplog.at_level(logging.ERROR, logger="lnhermes.surface_doors"):
        answer = json.loads(doors.answer("get_subtree", {}, "S0"))

    assert answer["ok"] is False
    detail = json.dumps(answer["fault"], ensure_ascii=False)
    assert "SessionNotRouted" in detail
    assert "not provided for this call" in detail
    assert built == []  # 어느 저장소의 조립도 서지 않았다
    assert "its surface tools are not provided" in caplog.text


def test_첫_세션의_사본은_턴_종료에서_제_식별로_돌아온다(crowded: _Host) -> None:
    first = crowded.engines["S0"]
    registry = WindowContextEngine.registry()

    first.on_session_end("S0", messages=[])  # 매 턴 온다 — 지우지 않고 되세운다

    assert registry.resolve_exact("S0") is first
    assert crowded.inject("S0") == {INJECTION_KEY: "coordinates of S0"}
    # 자리를 내준 것은 그다음으로 오래된 S1 — 그 훅도 다른 사본으로 안 떨어진다.
    assert registry.resolve_exact("S1") is None
    assert crowded.inject("S1") is None
    crowded.engines["S1"].update_from_response({"prompt_tokens": 10})
    assert crowded.inject("S1") == {INJECTION_KEY: "coordinates of S1"}
    assert _crossed(crowded) == []
    assert registry.tracked() == MAX_TRACKED_SESSIONS


def test_부모_스칼라를_물려받은_사본은_부모의_식별로_재등록하지_않는다(
    crowded: _Host,
) -> None:
    parent = crowded.engines["S0"]  # 축출된 채
    child = copy.deepcopy(parent)
    registry = WindowContextEngine.registry()

    child.on_session_end("S0", messages=[])
    child.should_compress(10)
    child.update_from_response({"prompt_tokens": 10})

    assert registry.resolve_exact("S0") is None
    parent.should_compress(10)
    assert registry.resolve_exact("S0") is parent


def test_식별_없는_부름은_최근_사본_문을_안_쓴다(
    crowded: _Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden() -> None:
        raise AssertionError("resolve_latest 는 세션 귀속 자료의 생산에 쓰지 않는다")

    monkeypatch.setattr(WindowContextEngine.registry(), "resolve_latest", forbidden)

    assert crowded.inject(None) is None
    assert crowded.supplied == []
    # 가장 최근 사본은 여전히 사람의 명령을 위한 별도 문으로만 읽힌다.
    monkeypatch.undo()
    assert WindowContextEngine.registry().resolve_latest() is crowded.engines[
        f"S{SESSIONS - 1}"
    ]
