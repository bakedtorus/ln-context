"""DurableWriter — durable 접근을 직렬화하는 스레드.

★역할(사용자 07-25): **큐 직렬화가 목적.** durable 자원(연결·스토어·issuer)을
전용 스레드 하나가 소유해 "누가 언제 DB를 만지나"만 통제(write race
소멸·read-after-write). **SQL·형식·데이터종류를 모른다** — 큐의 ``DurableOp``
("폼")이 자기 formatter로 SQL을 실행하고 라이터는 `op.apply(ctx)`만 순차 호출.
그래서 라이터(연결·큐·birth-at-write·실패정직화)가 어느 스토어든 재사용되고,
스토어 교체는 op 교체(plug).

- **제출** = :meth:`submit`(op)→Future(write·read 같은 포트·write 무시가능·
  read는 result 블록). ★P5: 전환기 compat 래퍼(``enqueue``/``read``·
  IngestStore 전용)는 **모두 은퇴**했다 — 이제 포트가 :meth:`submit` 하나라
  라이터가 store를 정말로 모른다(목표 도달).

★sqlite thread-affine: 연결·스토어·issuer를 이 스레드서 생성해야 하므로
ctx를 만드는 **팩토리**를 받아 run 시작 시 1회 호출. ``start``는 한 번만(이중=두
연결·불변식 붕괴). birth-at-write: issuer도 ctx에 실려 이 스레드 소유.

★**저장소는 한 프로세스가 소유한다**: 다른 프로세스는 저장소 옆
``store.lock`` 에서 거절되고, 이 프로세스의 쓰기는 이 라이터 한 채널을 지난다. 그래서 mutation이 ``BEGIN
IMMEDIATE`` 로 쓰기 잠금을 잡을 때 다른 연결이 그 잠금을 쥐고 있는 것은 정상 경합이 아니라 단일 소유가 깨진
사고다 — 연결이 기다리지 않으므로(``busy_timeout=0``) 그 자리에서 ``locked``/``busy`` 가 올라오고, 라이터는
되돌리고 그 사실을 크게 적은 뒤 Future로 그대로 넘긴다. 재시도는 없다(옛 설계의 폼 재실행은 은퇴했다).

★실패는 loud: op.apply가 던지면 rollback·loud 후 Future로 전파.
팩토리 실패=큐 배수(무음 손실/데드락 금지)이고 그 상태는 :meth:`is_out_of_service`
로 표면이 **넣기 전에** 묻는다. 상태는 private·행동으로만(②).

★**큐는 lnmpmc의 메모리 채널이다**: 프로세스 안 스레드 사이의 인계는
:class:`~lnmpmc.memory_channel.MemoryChannel` 한 꼴로 통일했다. 채널은 유계라
(:data:`DEFAULT_MAX_PENDING`) 그만큼 쌓인 뒤의 제출은 :class:`~lnmpmc.memory_channel.
ChannelFull` 로 바로 거절된다(배압 — 큐가 끝없이 자라는 대신 넣는 쪽이 안다). 멈춤은
채널을 닫아 이미 받은 일을 순서대로 다 눕힌 뒤 끝나고, 서비스 불가가 되면 채널을
닫고 남은 것을 비워 기다리는 호출자를 모두 깨운다.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from concurrent.futures import Future, InvalidStateError
from typing import Any, Callable, Optional, Tuple, TypeVar, cast

from lncontext.store.durable_context import DurableContext
from lncontext.store.durable_op import DurableOp
from lnmpmc.memory_channel import ChannelClosed, MemoryChannel

logger = logging.getLogger(__name__)

_T = TypeVar("_T")

# 라이터 채널에 한꺼번에 기다릴 수 있는 일의 수 — 넘치면 제출이 ChannelFull 로 거절된다. 한 폼은
# 밀리초짜리이고 표면 호출은 한 번에 하나라(McpServer 직렬화) 정상 운용의 대기열은 한 자리 수다. 이 수는 «배경
# 스레드가 폭주해도 메모리가 끝없이 자라지 않는다»는 상한이다.
DEFAULT_MAX_PENDING = 1024

_Job = Tuple[DurableOp[Any], "Future[Any]"]


def _is_lock_conflict(exc: sqlite3.OperationalError) -> bool:
    """OperationalError가 쓰기 잠금 충돌인가 — "locked"/"busy" 메시지(단일 소유가 깨졌다는 표시)."""
    message = str(exc).lower()
    return "locked" in message or "busy" in message


class DurableWriter:
    """durable 접근을 직렬화하는 스레드 + 채널(store 무관·op 실행)."""

    def __init__(
        self,
        context_factory: Callable[[], DurableContext],
        max_pending: int = DEFAULT_MAX_PENDING,
    ) -> None:
        """*max_pending* 은 채널에 기다릴 수 있는 일의 상한이다(운용 값 :data:`DEFAULT_MAX_PENDING`, 시험이 배압을
        재현하려고 낮춘다)."""
        self._context_factory = context_factory
        self._channel: MemoryChannel[_Job] = MemoryChannel("durable-writer", max_pending=max_pending)
        self._thread: Optional[threading.Thread] = None
        self._closed = False
        self._failed = threading.Event()
        self._state_lock = threading.Lock()
        self._close_failure: Optional[BaseException] = None
        # The context whose close failed, kept so a later stop closes it for real.
        self._unclosed: Optional[DurableContext] = None
        self._close_reported = False
        self._close_lock = threading.Lock()
        # Set once the first stop of a writer that never started has settled what it accepted.
        self._unrun_settled = threading.Event()

    def start(self) -> None:
        """데몬 스레드 기동 — ctx(연결·스토어·issuer)는 그 스레드서 생성.

        한 번만 허용: 이중 start는 두 연결→단일-소유 불변식 붕괴라 거부.
        """
        with self._state_lock:
            if self._closed:
                raise RuntimeError("DurableWriter: already stopped")
            if self._thread is not None:
                raise RuntimeError("DurableWriter: already started")
            thread = threading.Thread(target=self._run, daemon=True)
            self._thread = thread
            thread.start()

    def submit(self, op: DurableOp[_T]) -> "Future[_T]":
        """*op*을 큐에 넣고 Future를 돌려준다(write=무시가능·read=result 블록).

        라이터가 자기 스레드에서 `op.apply(ctx)`를 순차 실행한다. 한 큐라
        read-after-write 순서 보장. stop/팩토리실패 뒤 제출은 침묵 대신 raise.
        채널이 :data:`DEFAULT_MAX_PENDING` 만큼 찼으면 :class:`~lnmpmc.memory_channel.
        ChannelFull` 이 그대로 올라간다(배압 · 일은 넣지 않았다).
        """
        with self._state_lock:
            if self._closed:
                raise RuntimeError(
                    "DurableWriter: submit is not possible after stop"
                )
            if self._failed.is_set():
                raise RuntimeError(
                    "DurableWriter: durable service unavailable — submit is not possible"
                )
            future: "Future[Any]" = Future()
            self._channel.send((op, future))
        return cast("Future[_T]", future)

    def is_out_of_service(self) -> bool:
        """Factory, fatal worker, or cleanup failure; contention is separate."""
        return self._failed.is_set()

    def stop(self) -> None:
        """Drain accepted work, join owned cleanup, and report close failure.

        Repeated callers join the same thread. A context whose close failed is closed again by every later stop:
        a close that succeeds then ends the failure, one that fails again is reported.
        No state lock is held during join or user callbacks.
        """
        with self._state_lock:
            thread = self._thread
            if thread is threading.current_thread():
                raise RuntimeError("DurableWriter: cannot stop from its own worker")
            first = not self._closed
            if first:
                self._closed = True
                # 닫힌 채널은 새 일을 거절하고, 이미 받은 일은 순서대로 다 내준 뒤에야 받는 쪽에 «닫힘»을 답한다.
                self._channel.close()
        if thread is None:
            # Never started: no worker will take what was accepted, so the first stop settles it and
            # every other stop returns only once that is done.
            if first:
                try:
                    self._settle_unrun("stopped before it started — the op was not run")
                finally:
                    self._unrun_settled.set()
            else:
                self._unrun_settled.wait()
            return
        thread.join()
        with self._close_lock:
            if self._close_failure is None:
                return
            if self._close_reported:
                self._close_again()
            self._close_reported = True
            failure = self._close_failure
        if failure is not None:
            raise RuntimeError("DurableWriter: context close failed") from failure

    def _close_again(self) -> None:
        """Close the context a failed close left; success clears the failure, another replaces it.

        The caller holds the close lock, so concurrent stops close it once at a time.
        """
        ctx = self._unclosed
        if ctx is None:
            return
        try:
            ctx.close()
        except BaseException as failure:  # noqa: BLE001 — reported by the stop that called this
            self._close_failure = failure
            logger.exception("DurableWriter: the owned context failed to close again")
            return
        self._unclosed = None
        self._close_failure = None
        logger.warning("DurableWriter: the owned context closed on a later stop; the writer stays out of service")

    def _mark_failed(self) -> None:
        """No submission may land behind the failed-queue drain."""
        with self._state_lock:
            self._failed.set()
        self._drain_failed()

    def _run(self) -> None:
        """라이터 루프: 스레드 안에서 ctx 생성 후 큐를 직렬 소비.

        팩토리 실패(구 스키마·디스크풀·손상 DB)는 loud 표기 후 큐 배수 —
        read는 예외로 깨우고(데드락 금지) write는 loud 드롭(무음손실 금지).
        """
        try:
            ctx = self._context_factory()
        except BaseException as failure:
            logger.exception(
                "DurableWriter: context factory failed — going out of "
                "service and draining the queue"
            )
            self._mark_failed()
            if not isinstance(failure, Exception):
                raise
            return
        try:
            while True:
                try:
                    op, future = self._channel.receive()
                except ChannelClosed:
                    logger.debug("DurableWriter: channel closed and drained — the writer ends")
                    break
                self._execute(op, future, ctx)
        except BaseException:
            # 라이터 스레드가 죽는 것은 프로세스가 사는 채로 나는 가장 조용한
            # 실패다 — 죽더라도 **크게**, 그리고 뒤에 온 제출이 영영 대기하는
            # 대신 서비스 불가 거절을 받게 하고 죽는다.
            logger.exception(
                "DurableWriter: the writer thread is dying on an "
                "exception outside Exception — going out of service, "
                "draining the queue, then re-raising"
            )
            self._mark_failed()
            raise
        finally:
            try:
                ctx.close()
                logger.debug("DurableWriter: owned context closed")
            except BaseException as failure:
                # Preserve a processing exception already unwinding this thread.
                # join makes the close result visible to every stop caller; a later stop closes it again.
                self._close_failure = failure
                self._unclosed = ctx
                self._mark_failed()
                logger.exception("DurableWriter: owned context close failed")

    def _execute(
        self, op: DurableOp[Any], future: "Future[Any]", ctx: DurableContext
    ) -> None:
        """op을 ctx에 적용하고 결과를 Future로 — 실패는 rollback·loud·전파."""
        try:
            future.set_result(self._apply(op, ctx))
        except Exception as exc:
            future.set_exception(exc)
        except BaseException as exc:
            # 부른 쪽을 깨우고(영영 대기 금지) 스레드로는 그대로 올린다 —
            # _run이 서비스 불가 전환과 배수를 진다.
            future.set_exception(exc)
            raise

    def _apply(self, op: DurableOp[Any], ctx: DurableContext) -> Any:
        """폼 하나를 **한 번** 돌린다 — 실패는 되돌리고 그대로 올린다.

        mutation은 ``BEGIN IMMEDIATE`` 뒤에 선다. 그 자리의 잠금 충돌은 단일 소유가 깨진 사고라 다시 해 보지 않고
        크게 적은 뒤 올린다. 읽기는 선언이 없다(WAL 다중 reader).
        """
        mutation = op.is_mutation()
        try:
            if mutation:
                ctx.begin_immediate()
            outcome = op.apply(ctx)
            if mutation:
                self._require_closed(op, ctx)
            return outcome
        except sqlite3.OperationalError as exc:
            self._safe_rollback(ctx)
            if _is_lock_conflict(exc):
                logger.error(
                    "DurableWriter: the store's write lock is held by another connection — the single ownership of "
                    "this store is broken (another process opened it without its store.lock). %s was rolled back; "
                    "nothing was written · sqlite: %s why=store_ownership_violated",
                    type(op).__name__, exc,
                )
            else:
                logger.exception(
                    "DurableWriter: op failed — dropped (rollback), "
                    "the writer continues"
                )
            raise
        except Exception:
            self._safe_rollback(ctx)
            logger.exception(
                "DurableWriter: op failed — dropped (rollback), "
                "continuing"
            )
            raise
        except BaseException:
            # KeyboardInterrupt류 — 사고 경계처럼 통과시키되(2026-08-13 결정)
            # **되돌리고** 통과시킨다. 안 되돌리면 선두 선언이 잡은 쓰기
            # 잠금이 열린 채 스레드가 죽는다.
            self._safe_rollback(ctx)
            raise

    @staticmethod
    def _require_closed(op: DurableOp[Any], ctx: DurableContext) -> None:
        """폼이 트랜잭션을 닫고 돌아왔나 — 안 닫았으면 **잠금 누수**다.

        선두 선언(``BEGIN IMMEDIATE``)이 잡은 쓰기 잠금은 commit·rollback으로만
        풀린다. 폼이 둘 다 없이 성공으로 돌아오면 저장소가 그 프로세스에 묶여
        형제 전량이 시한을 다 쓰고 거절당하는데, 어느 표면도 그 이유를 말하지
        못한다. 그래서 여기서 되돌리고 **크게** 답한다 — 폼의 배선 사고이지
        폴백할 상황이 아니다.
        """
        if not ctx.in_transaction():
            return
        DurableWriter._safe_rollback(ctx)
        raise RuntimeError(
            f"DurableWriter: {type(op).__name__} returned success with a "
            "transaction still open, so the write lock is never released "
            "and the store stays bound to this process (rolled back). A "
            "form must end in commit or rollback."
        )

    @staticmethod
    def _safe_rollback(ctx: DurableContext) -> None:
        """rollback 자체가 터져도 삼켜 loud 로그 — 스레드 사망·Future hang 방지.

        rollback이 예외를 밖으로 내면 라이터 스레드가 죽어 대기 중 read Future가
        영영 안 풀린다(silent hang). 여기서 흡수해 _execute가 반드시
        future를 set하게 한다.
        """
        try:
            ctx.rollback()
        except Exception:
            logger.exception(
                "DurableWriter: rollback failed — ignored (the thread "
                "survives)"
            )

    def _drain_failed(self) -> None:
        """팩토리 실패 후 잔여·유입 요청을 깨움 — read=예외·write=loud 드롭."""
        self._settle_unrun("durable service unavailable")

    def _settle_unrun(self, reason: str) -> None:
        """Close the channel and settle every accepted op no worker will run: a read raises, a mutation is dropped loudly.

        mutation은 loud 드롭(무음손실 금지)·비-mutation(read)은 예외로 깨워 블록된 호출자를 반드시 해방(데드락 금지).
        채널을 먼저 닫아 비운 뒤로는 어떤 일도 채널에 들어서지 못한다. 이미 취소되었거나 끝난 Future는 건너뛴다
        — 하나가 배수를 끊으면 뒤의 대기자가 영영 깨지 않는다.
        """
        self._channel.close()
        for op, future in self._channel.drain():
            if future.done():
                logger.debug("DurableWriter: an accepted op was already settled (cancelled %s) — skipped",
                             future.cancelled())
                continue
            try:
                if op.is_mutation():
                    logger.error("DurableWriter: %s — mutation dropped (loud)", reason)
                    future.set_result(None)
                else:
                    logger.error("DurableWriter: %s — read refused", reason)
                    future.set_exception(RuntimeError(f"DurableWriter: {reason}"))
            except InvalidStateError:
                # A caller cancelled it between the check and the settle; the rest are still settled.
                logger.debug("DurableWriter: an accepted op was cancelled while it was settled — skipped")
