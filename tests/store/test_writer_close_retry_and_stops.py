"""다시 닫는 라이터와 시작 전 겹친 stop.

* 라이터 문맥의 close가 한 번 실패하면 조립의 첫 stop은 실패하고 저장소를 쥔 채로 둔다. 다음 stop은 그 문맥의 close를
  실제로 다시 불러, 성공하면 예외 없이 끝나고 store.lock을 놓는다.
* 시작 전 라이터에 stop이 둘 겹치면, 나중 stop도 받은 Future가 모두 끝난 뒤에 돌아온다.
"""

from __future__ import annotations

import threading
from concurrent.futures import Future
from pathlib import Path
from typing import Any, List

import pytest

from lncontext.store.durable_context import DurableContext
from lncontext.store.durable_writer import DurableWriter
from lncontext.store.store_ownership import held_count
from lncontext.store.store_qualification import STORE_FILE_NAME


def test_a_writer_context_that_failed_to_close_once_is_closed_by_the_next_stop(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "surface"))
    from surface_stage import SurfaceStage  # type: ignore[import-not-found]  # tests/surface, put on sys.path above

    database = tmp_path / "project" / ".ln_context" / STORE_FILE_NAME
    stage = SurfaceStage(str(database))
    real_close = DurableContext.close
    writer_context: List[DurableContext] = []
    writer_closes: List[str] = []

    def close_once_failing(self: DurableContext) -> None:
        # The writer's context is the one first closed on the writer's own thread; its first close fails once.
        if not writer_context and threading.current_thread() is not threading.main_thread():
            writer_context.append(self)
        if writer_context and self is writer_context[0]:
            writer_closes.append(threading.current_thread().name)
            if len(writer_closes) == 1:
                raise OSError("close failed once (injected)")
        real_close(self)

    monkeypatch.setattr(DurableContext, "close", close_once_failing)
    with pytest.raises(RuntimeError, match="writer unclosed"):
        stage.assembly.stop()
    assert held_count(str(database)) == 1, "the store stays held while the writer's context is open"
    stage.assembly.stop()  # the retry closes the writer's context for real
    assert len(writer_closes) == 2, writer_closes
    assert held_count(str(database)) == 0
    stage.close()


class _Read:
    def apply(self, ctx: DurableContext) -> None:  # pragma: no cover — never run: the writer never starts
        raise AssertionError("not run")

    def is_mutation(self) -> bool:
        return False


def test_a_second_stop_before_start_returns_after_every_future_settled() -> None:
    writer = DurableWriter(lambda: pytest.fail("a writer that never started opens no context"))
    futures: List["Future[Any]"] = [writer.submit(_Read()), writer.submit(_Read())]
    entered, release = threading.Event(), threading.Event()

    def hold_settling(future: "Future[Any]") -> None:
        entered.set()
        release.wait(10)

    futures[0].add_done_callback(hold_settling)
    first = threading.Thread(target=writer.stop)
    first.start()
    assert entered.wait(10), "the first stop is settling the first future"
    seen: List[bool] = []

    def stop_and_look() -> None:
        writer.stop()
        seen.extend(future.done() for future in futures)

    second = threading.Thread(target=stop_and_look)
    second.start()
    second.join(0.5)
    release.set()
    first.join(10)
    second.join(10)
    assert seen == [True, True], f"the second stop returned with futures undone: {seen}"
