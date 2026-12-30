"""리뷰 증거 — 라이터가 받은 일은 Future가 끝나지 않은 채 남지 않는다.

* 팩터리가 실패해 남은 일을 비울 때, 이미 취소된(또는 끝난) Future 하나가 배수를 끊으면 뒤의 대기자가 영영 안
  깨어난다. 배수는 끝난 Future를 건너뛰고 뒤의 모든 Future를 끝까지 깨운다.
* ``start`` 전에 받은 일이 있는 채로 ``stop`` 하면 스레드가 없어 아무도 그 일을 꺼내지 않았다. ``stop`` 은 그 일을
  꺼내 읽기는 예외로, 쓰기는 loud 드롭으로 끝낸다(팩터리 실패의 배수와 같은 규약).
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import Future
from typing import Any, List

import pytest

from lncontext.store.durable_context import DurableContext
from lncontext.store.durable_writer import DurableWriter


class _Op:
    """라이터가 돌리지 않을 최소 op — 이 시험들의 일은 배수로만 끝난다."""

    def __init__(self, mutation: bool) -> None:
        self._mutation = mutation

    def apply(self, ctx: DurableContext) -> None:  # pragma: no cover — 팩터리가 실패하거나 시작하지 않아 돌지 않는다.
        raise AssertionError("this op is never run")

    def is_mutation(self) -> bool:
        return self._mutation


def test_a_cancelled_future_does_not_stop_the_failed_drain(caplog: pytest.LogCaptureFixture) -> None:
    release = threading.Event()

    def factory() -> DurableContext:
        release.wait(timeout=30)
        raise RuntimeError("factory failed (injected)")

    writer = DurableWriter(factory)
    writer.start()
    first = writer.submit(_Op(mutation=False))
    second = writer.submit(_Op(mutation=False))
    third = writer.submit(_Op(mutation=True))
    assert first.cancel() is True
    with caplog.at_level(logging.ERROR, logger="lncontext.store.durable_writer"):
        release.set()
        writer.stop()
    assert first.cancelled()
    assert second.done(), "the waiter behind a cancelled future was woken"
    with pytest.raises(RuntimeError, match="durable service unavailable"):
        second.result(timeout=0)
    assert third.done() and third.result(timeout=0) is None  # a mutation is dropped loudly
    assert "mutation dropped" in caplog.text


def test_stop_before_start_settles_every_accepted_future(caplog: pytest.LogCaptureFixture) -> None:
    writer = DurableWriter(lambda: pytest.fail("a writer that never started opens no context"))
    futures: List["Future[Any]"] = [writer.submit(_Op(mutation=False)), writer.submit(_Op(mutation=True))]
    with caplog.at_level(logging.ERROR, logger="lncontext.store.durable_writer"):
        writer.stop()
    assert all(future.done() for future in futures)
    with pytest.raises(RuntimeError, match="stopped before it started"):
        futures[0].result(timeout=0)
    assert futures[1].result(timeout=0) is None
    assert "stopped before it started" in caplog.text and "mutation dropped" in caplog.text
    with pytest.raises(RuntimeError, match="after stop"):
        writer.submit(_Op(mutation=False))
    with pytest.raises(RuntimeError, match="already stopped"):
        writer.start()
    writer.stop()  # a second stop settles nothing twice
