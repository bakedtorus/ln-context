"""SurfaceRegistry의 잠금 안에서 예외를 실은 레코드를 남기는 호출은 Hermes 무대에서 상한 안에 끝난다.

Hermes 등록(``register``)이 선 무대에서, 표면 등록부(:data:`~lnhermes.surface_registry.REGISTRY`)가 제 잠금을 쥔
채 예외를 실은 레코드를 남기는 세 무대를 공개 표면(``doors_for``·``reset``·``install``)으로 돌린다 — 세션 상태 결속 실패, 거둠 실패, 조립 중 실패. 무대마다 호출은 상한 안에 끝나야 한다(넘기면 멈춘 것이다).
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Callable, Iterator, List

import pytest
from host_stage import FakeHostContext

from lncontext.body.body_assembly import build_body_context
from lncontext.body.item_store import ItemStore
from lncontext.store.birth import Birth
from lncontext.store.store_discovery import STORE_DIRECTORY_NAME, STORE_FILE_NAME
from lnhermes import register
from lnhermes import surface_registry
from lnhermes.session_store import SessionStore, resolve_session_store
from lnhermes.surface_registry import REGISTRY

OUTER_CANARY = "CANARY-9568-hermes-바깥-메시지"
INNER_CANARY = "CANARY-9568-hermes-안쪽-메시지"


# 등록부 호출을 기다리는 상한(초) — 넘기면 그 스레드는 멈춘 것이다.
_BOUNDED_WAIT_SECONDS = 10.0


def _project(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    path = project / STORE_DIRECTORY_NAME / STORE_FILE_NAME
    path.parent.mkdir(parents=True, exist_ok=True)
    context = build_body_context(str(path))
    context.items().append_revision(
        birth=Birth(30_001), item_no=4, verb="add", gist="g", body="a body", captured_at=1.0,
        body_digest=ItemStore.digest_of("a body"), stage_tag="concept",
    )
    context.commit()
    context.close()
    return project


def _canary_error() -> RuntimeError:
    try:
        try:
            raise ValueError(INNER_CANARY)
        except ValueError as inner:
            raise RuntimeError(OUTER_CANARY) from inner
    except RuntimeError as failed:
        return failed


class _Captured(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.setFormatter(logging.Formatter("%(levelname)s %(name)s — %(message)s"))
        self.lines: List[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(self.format(record))

    def text(self) -> str:
        return "\n".join(self.lines)


@pytest.fixture()
def captured() -> Iterator[_Captured]:
    """Hermes 등록이 선 무대 — root 처리기 하나로 줄을 받는다."""
    register(FakeHostContext())
    handler = _Captured()
    root = logging.getLogger()
    root.addHandler(handler)
    try:
        yield handler
    finally:
        root.removeHandler(handler)


def _finishes(call: Callable[[], Any]) -> List[BaseException]:
    """*call* 을 다른 스레드에서 돌려 상한 안에 끝나는지 본다 — 끝나지 않으면 시험이 실패한다. 난 예외를 돌려준다."""
    raised: List[BaseException] = []

    def run() -> None:
        try:
            call()
        except BaseException as failure:  # noqa: BLE001 — 무대가 일부러 내는 실패를 부르는 쪽이 본다.
            raised.append(failure)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(_BOUNDED_WAIT_SECONDS)
    if worker.is_alive():
        pytest.fail(
            f"a SurfaceRegistry call did not finish within {_BOUNDED_WAIT_SECONDS}s — a record logged under the "
            "registry's lock waits on that lock"
        )
    return raised


class _Assembly:
    """조립 대역 — 거둠이 처음 *failures* 번 터진다."""

    def __init__(self, failures: int = 0) -> None:
        self._failures = failures

    def stop(self) -> None:
        if self._failures > 0:
            self._failures -= 1
            raise _canary_error()


class _NoSessionState:
    @staticmethod
    def beside(database_path: str) -> None:
        return None


def _local_store(tmp_path: Path) -> SessionStore:
    store = resolve_session_store(str(_project(tmp_path)))
    assert store.found(), store.statement()
    return store


# ------------------------------------------------------------------ 세션 상태 결속 실패


def test_a_session_state_bind_failure_under_the_registry_lock_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, captured: _Captured
) -> None:
    class _FailingState:
        def bind(self, key: Any, context: str) -> Any:
            raise _canary_error()

    class _StateFile:
        @staticmethod
        def beside(database_path: str) -> _FailingState:
            return _FailingState()

    store = _local_store(tmp_path)
    REGISTRY.install(lambda opened: _Assembly())  # type: ignore[arg-type, return-value]
    monkeypatch.setattr(surface_registry, "SessionStateFile", _StateFile)
    monkeypatch.setattr(surface_registry, "build_conversation_server", lambda *args, **kwargs: object())
    assert _finishes(lambda: REGISTRY.doors_for(store, "S-9568-state")) == []
    assert "could not be bound in the session state" in captured.text()


# ------------------------------------------------------------------ 거둠 실패


def test_a_close_failure_under_the_registry_lock_finishes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, captured: _Captured
) -> None:
    store = _local_store(tmp_path)
    REGISTRY.install(lambda opened: _Assembly(failures=1))  # type: ignore[arg-type, return-value]
    monkeypatch.setattr(surface_registry, "SessionStateFile", _NoSessionState)
    monkeypatch.setattr(surface_registry, "build_conversation_server", lambda *args, **kwargs: object())
    REGISTRY.doors_for(store, "S-9568-close")
    captured.lines.clear()
    raised = _finishes(REGISTRY.reset)
    assert len(raised) == 1 and isinstance(raised[0], ExceptionGroup), raised
    assert "the surface could not be closed" in captured.text()
    # A surface that could not be closed is retained; the next close finishes too.
    assert _finishes(REGISTRY.reset) == []


# ------------------------------------------------------------------ 조립 중 실패


def test_a_failure_while_building_under_the_registry_lock_finishes(
    tmp_path: Path, captured: _Captured
) -> None:
    def failing_builder(opened: SessionStore) -> Any:
        failure = _canary_error()
        logging.getLogger("lncontextservice.surface.service_assembly").error("the assembly failed", exc_info=failure)
        raise failure

    store = _local_store(tmp_path)
    REGISTRY.install(failing_builder)
    raised = _finishes(lambda: REGISTRY.doors_for(store, "S-9568-build"))
    assert len(raised) == 1 and isinstance(raised[0], RuntimeError), raised
    assert "the assembly failed" in captured.text()
