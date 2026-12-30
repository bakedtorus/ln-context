"""DurableWriter 공개 계약 — 라이터 스레드 + 큐 hand-off.

공개 행동(start/submit/read/stop)과 공개 관측(라이터 경유 read op 또는 별도
read 연결로 같은 파일 DB를 열어 영속 확인)으로만 시험한다(테스트 SSOT).
내부구조(스레드 객체·큐)는 안 찌른다. stop·Future.result로 결정적 동기화
(sleep 폴링 금지 — join·result가 완료를 보장).

★**라이터는 스토어·SQL을 모른다**: 그래서 이 파일은 라이터를 *op*으로만
민다 — 순수 큐 의미(실패 격리·경합 강등·수명주기)는 최소 fake op으로 본다
(라이터 계약 ⊥ 스토어 계약).

★:memory:는 스레드/연결 간 공유가 안 되니 temp 파일 DB를 쓴다(tmp_path).
ctx 팩토리 = 라이터 스레드 안에서 연결을 여는 lambda(sqlite affine).
"""

import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional

import pytest

from lncontext.body.product_stage_ids import (
    GENERATION_ID,
)
from lncontext.body.body_assembly import body_context_factory
from lncontext.body.body_context import BodyContext
from lncontext.body.confrontation_result import ConfrontationResult
from lncontext.body.reserve_op import ReserveOp
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.store.birth_issuer import BirthIssuer
from lncontext.store.durable_context import DurableContext
from lncontext.store.durable_writer import DurableWriter
from lncontext.store.sqlite_database import open_database


class _BoomOp:
    """apply가 던지는 최소 op — 라이터의 실패 격리·경합 처리를 보는 대역.

    라이터는 op의 내용을 모르므로 실패 경로를 스토어 없이도 정직히
    재현할 수 있다(옛 _FlakyStore/_ContendedStore 상속 대역을 대체).
    """

    def __init__(self, error: Exception, mutation: bool = True) -> None:
        self._error = error
        self._mutation = mutation

    def apply(self, ctx: DurableContext) -> None:
        raise self._error

    def is_mutation(self) -> bool:
        return self._mutation


def _context(db: str) -> DurableContext:
    """co-located ctx(같은 sqlite 연결) — 라이터 스레드서 1회 생성(#1a)."""
    connection = open_database(db)
    issuer = BirthIssuer(wall_ns=lambda: 0, monotonic_ns=lambda: 0)
    return DurableContext(connection, issuer)


def _writer(db_path: Path) -> DurableWriter:
    db = str(db_path)
    return DurableWriter(lambda: _context(db))


def test_failed_op_propagates_to_its_future(tmp_path: Path) -> None:
    # 실패는 삼켜지지 않고 그 op의 Future로 전파된다(호출자가 안다).
    writer = _writer(tmp_path / "vault.db")
    writer.start()
    try:
        future = writer.submit(_BoomOp(RuntimeError("boom")))
        with pytest.raises(RuntimeError, match="boom"):
            future.result()
    finally:
        writer.stop()


def test_double_start_raises(tmp_path: Path) -> None:
    # 이중 start = 두 연결(불변식 붕괴)이라 거부.
    writer = _writer(tmp_path / "vault.db")
    writer.start()
    with pytest.raises(RuntimeError):
        writer.start()
    writer.stop()


def test_submit_after_stop_raises(tmp_path: Path) -> None:
    # stop 뒤 submit은 침묵 손실 대신 raise.
    writer = _writer(tmp_path / "vault.db")
    writer.start()
    writer.stop()
    with pytest.raises(RuntimeError):
        writer.submit(_BoomOp(RuntimeError("boom")))


def test_stop_before_start_is_safe(tmp_path: Path) -> None:
    # start 안 한 stop은 join 대상이 없어 그냥 반환(hang 없음).
    writer = _writer(tmp_path / "vault.db")
    writer.stop()


def test_read_after_stop_raises(tmp_path: Path) -> None:
    # stop 뒤 read는 소비자가 없어 침묵 손실 대신 raise.
    writer = _writer(tmp_path / "vault.db")
    writer.start()
    writer.stop()
    with pytest.raises(RuntimeError):
        writer.submit(_BoomOp(RuntimeError("boom"), mutation=False))


# ── ctx 팩토리 실패 = loud·데드락/무음손실 금지 (적대리뷰 HIGH) ──────────────

def _boom_factory() -> DurableContext:
    """라이터 스레드서 던지는 팩토리 — 구 스키마/디스크풀/손상 DB 흉내."""
    raise RuntimeError("factory boom (old schema / disk full)")


def test_factory_failure_makes_read_raise_not_deadlock(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # 팩토리가 스레드서 죽어도 read는 영구 블록이 아니라 예외로 깨어난다.
    writer = DurableWriter(_boom_factory)
    with caplog.at_level(logging.ERROR):
        writer.start()
        with pytest.raises(RuntimeError):
            writer.submit(
                _BoomOp(RuntimeError("boom"), mutation=False)
            ).result()
    assert any("factory failed" in r.message for r in caplog.records)


def test_factory_failure_rejects_submit_loud_no_silent_loss() -> None:
    # 서비스 불가 상태의 write submit은 침묵 손실 대신 raise.
    writer = DurableWriter(_boom_factory)
    writer.start()
    # 첫 read가 팩토리 실패를 관측(_failed 표기)하고 예외로 깨어난다.
    with pytest.raises(RuntimeError):
        writer.submit(
            _BoomOp(RuntimeError("boom"), mutation=False)
        ).result()
    with pytest.raises(RuntimeError):
        writer.submit(_BoomOp(RuntimeError("boom")))


# ── 잠금 충돌 = 단일 소유 위반, 한 번에 크게 실패 ─────────────────
#
# 옛 설계의 «대기 + 폼 재실행»이 섰던 자리다. 저장소는 한 프로세스가 소유하므로(store.lock) 쓰기 잠금 충돌은
# 정상 경합이 아니라 불변식 위반이다: ①폼은 **한 번만** 돈다(재실행이 없다) ②되돌리고 «단일 소유가 깨졌다»를 error
# 로그로 적은 뒤 ``OperationalError`` 를 그대로 Future로 넘긴다 ③라이터는 산다 — 다음 폼이 그대로 선다
# ④잠금 충돌이 아닌 OperationalError도 같은 한 번이다.

class _OpenReservationCountOp:
    """가벼운 조회 op — 강등 뒤에도 read가 사는지 보는 눈(mutation 아님)."""

    def apply(self, ctx: DurableContext) -> int:
        return len(BodyContext.of(ctx).reservations().open_reservations())

    def is_mutation(self) -> bool:
        return False


class _SilentConfrontation:
    """대면 대역 — 0건 + 경계의 값들. 라이터 계약과 무관한 최소 몫."""

    def search(
        self,
        gist: str,
        body: str,
        stage_tag: str,
        parent_ref: Optional[int],
    ) -> ConfrontationResult:
        return ConfrontationResult(
            hits=(),
            above_threshold=0,
            boundary={
                "population": 0,
                "verbatim_count": 0,
                "above_threshold_count": 0,
                "is_everything_flag": True,
            },
        )


def _reserve_op() -> ReserveOp:
    return ReserveOp(
        # 뿌리에 설 수 있는 층은 «세대» 하나다 — 이 시험의 과녁은
        # «실 op이 눕는가»라 층은 그 조건만 만족하면 된다.
        gist=GENERATION_ID,
        body="세대의 본문",
        stage_tag=GENERATION_ID,
        parent_no=ROOT_ITEM_NO,
        confrontation=_SilentConfrontation(),
        now=1.0,
        expiry_window=60.0,
    )


class _LockedOnce:
    """한 번 «database is locked»로 죽는 폼 — 자기 트랜잭션을 자기가 닫는 실 op처럼 되돌리고 던진다."""

    def __init__(self) -> None:
        self.applied = 0

    def apply(self, ctx: DurableContext) -> str:
        self.applied += 1
        ctx.rollback()
        raise sqlite3.OperationalError("database is locked")

    def is_mutation(self) -> bool:
        return True


class _LeaksTheLock:
    """트랜잭션을 열어 둔 채 성공으로 돌아오는 폼 — 배선 사고의 대역."""

    def apply(self, ctx: DurableContext) -> str:
        return "닫지 않고 돌아간다"

    def is_mutation(self) -> bool:
        return True


def test_real_write_op_persists_and_stays_in_service(tmp_path: Path) -> None:
    # 정상 경로: 실 op이 눕고, 서비스 불가로 떨어지지도 않는다(오판정 금지).
    writer = DurableWriter(body_context_factory(str(tmp_path / "vault.db")))
    writer.start()
    try:
        outcome = writer.submit(_reserve_op()).result()
        assert outcome.reservation_no == 1
        assert writer.submit(_OpenReservationCountOp()).result() == 1
        assert writer.is_out_of_service() is False
    finally:
        writer.stop()


def test_a_lock_conflict_runs_the_form_once_and_fails_loudly(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # 재실행이 없다 — 폼은 한 번 돌고, 충돌은 단일 소유 위반으로 크게 적힌 뒤 그대로 올라간다.
    writer = DurableWriter(body_context_factory(str(tmp_path / "vault.db")))
    writer.start()
    try:
        form = _LockedOnce()
        with caplog.at_level(logging.ERROR):
            with pytest.raises(sqlite3.OperationalError, match="database is locked"):
                writer.submit(form).result()
        assert form.applied == 1
        assert any("single ownership of this store is broken" in r.message for r in caplog.records)
        # 라이터는 산다 — 다음 폼도, 읽기도 그대로 돈다.
        assert writer.is_out_of_service() is False
        assert writer.submit(_reserve_op()).result().reservation_no == 1
        assert writer.submit(_OpenReservationCountOp()).result() == 1
    finally:
        writer.stop()


def test_a_real_peer_lock_fails_the_form_at_once_and_lays_nothing(tmp_path: Path) -> None:
    # 실 연결이 쓰기 잠금을 쥐면 BEGIN IMMEDIATE가 기다리지 않고(busy_timeout=0) 바로 실패하고, 아무것도 안 눕는다.
    db = str(tmp_path / "vault.db")
    writer = DurableWriter(body_context_factory(db))
    writer.start()
    try:
        assert writer.submit(_reserve_op()).result().reservation_no == 1
        peer = sqlite3.connect(db, timeout=0.0)
        try:
            peer.execute("BEGIN IMMEDIATE")
            started = time.monotonic()
            with pytest.raises(sqlite3.OperationalError, match="locked|busy"):
                writer.submit(_reserve_op()).result()
            assert time.monotonic() - started < 1.0, "the form failed at once, it did not wait for the lock"
            peer.rollback()
        finally:
            peer.close()
        assert writer.submit(_OpenReservationCountOp()).result() == 1, "the refused form laid nothing"
        assert writer.submit(_reserve_op()).result().reservation_no == 2
    finally:
        writer.stop()


def test_a_read_op_is_not_retried_either(tmp_path: Path) -> None:
    writer = DurableWriter(body_context_factory(str(tmp_path / "vault.db")))
    writer.start()
    try:
        with pytest.raises(sqlite3.OperationalError):
            writer.submit(
                _BoomOp(
                    sqlite3.OperationalError("database is locked"),
                    mutation=False,
                )
            ).result()
    finally:
        writer.stop()


def test_a_non_lock_operational_error_is_raised_as_it_came(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    writer = DurableWriter(body_context_factory(str(tmp_path / "vault.db")))
    writer.start()
    try:
        with caplog.at_level(logging.ERROR):
            with pytest.raises(sqlite3.OperationalError, match="no such table"):
                writer.submit(
                    _BoomOp(sqlite3.OperationalError("no such table: item"))
                ).result()
        assert not any("single ownership" in r.message for r in caplog.records)
    finally:
        writer.stop()


def test_a_form_that_leaves_the_lock_open_is_refused_loudly(
    tmp_path: Path,
) -> None:
    # ★가장 조용한 실패의 방지: 열린 트랜잭션 = 저장소가 이 프로세스에 묶임.
    writer = DurableWriter(body_context_factory(str(tmp_path / "vault.db")))
    writer.start()
    try:
        with pytest.raises(
            RuntimeError, match="transaction still open"
        ):
            writer.submit(_LeaksTheLock()).result()
        # 되돌렸으므로 다음 폼이 그대로 선다(잠금이 안 새어 있다).
        assert writer.submit(_reserve_op()).result().reservation_no == 1
    finally:
        writer.stop()


# ── Exception 밖의 예외 = 되돌리고·크게·서비스 불가로 죽는다 ────────


class _InterruptOp:
    """apply가 BaseException(KeyboardInterrupt류)을 던지는 최소 op."""

    def apply(self, ctx: DurableContext) -> None:
        raise KeyboardInterrupt()

    def is_mutation(self) -> bool:
        return True


def test_a_base_exception_rolls_back_and_goes_out_of_service_loudly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    # KeyboardInterrupt류가 op에서 새면: 부른 쪽은 그 예외로 깨어나고,
    # 선두 선언이 잡은 쓰기 잠금은 되돌려져 풀리며(형제가 즉시 쓸 수 있다),
    # 라이터는 서비스 불가로 전환돼 후속 제출이 영영 대기 대신 raise를 받는다.
    errors = []
    monkeypatch.setattr(threading, "excepthook", lambda args: errors.append(args.exc_value))
    db = tmp_path / "vault.db"
    writer = _writer(db)
    writer.start()
    future = writer.submit(_InterruptOp())
    with pytest.raises(KeyboardInterrupt):
        future.result(timeout=5)
    writer.stop()
    assert len(errors) == 1 and isinstance(errors[0], KeyboardInterrupt)
    probe = sqlite3.connect(str(db), timeout=0.2)
    try:
        probe.execute("BEGIN IMMEDIATE")  # 잠금이 남았으면 여기서 BUSY
        probe.rollback()
    finally:
        probe.close()
    assert writer.is_out_of_service()
    with pytest.raises(RuntimeError):
        writer.submit(_BoomOp(RuntimeError("boom")))


# ── 라이터의 채널 = lnmpmc 메모리 채널 ─────────────────────────
#
# 큐는 유계 MemoryChannel이다: 그만큼 쌓인 뒤의 제출은 ChannelFull로 바로 거절되고(배압), 멈춤은 이미 받은 일을
# 순서대로 다 눕힌 뒤 끝나며, 라이터가 죽으면 채널을 닫고 남은 일을 비워 기다리는 호출자를 모두 깨운다.


class _GateOp:
    """라이터 스레드에 들어서면 알리고, 문이 열릴 때까지 붙든다 — 채널이 차는 순간을 시험이 정하게 한다."""

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()

    def apply(self, ctx: DurableContext) -> str:
        self.entered.set()
        assert self.release.wait(10), "the gate was never opened"
        return "gate"

    def is_mutation(self) -> bool:
        return False


class _RecordOp:
    """제 번호를 장부에 적는 읽기 op — 라이터가 받은 차례대로 눕혔는지 본다."""

    def __init__(self, number: int, seen: list) -> None:
        self._number = number
        self._seen = seen

    def apply(self, ctx: DurableContext) -> int:
        self._seen.append(self._number)
        return self._number

    def is_mutation(self) -> bool:
        return False


class _DeathOp:
    """Exception 밖의 실패로 라이터 스레드를 죽인다 — 서비스 불가 전환과 배수를 본다."""

    def apply(self, ctx: DurableContext) -> None:
        raise _WriterDeath("the writer thread dies here")

    def is_mutation(self) -> bool:
        return False


class _WriterDeath(BaseException):
    pass


def test_a_full_channel_refuses_the_submit_with_back_pressure(tmp_path: Path) -> None:
    from lnmpmc.memory_channel import ChannelFull

    db = str(tmp_path / "vault.db")
    writer = DurableWriter(lambda: _context(db), max_pending=2)
    writer.start()
    gate = _GateOp()
    seen: list = []
    try:
        held = writer.submit(gate)
        assert gate.entered.wait(10)  # the worker took the gate off the channel: the channel is empty again
        waiting = [writer.submit(_RecordOp(number, seen)) for number in range(2)]
        with pytest.raises(ChannelFull, match="durable-writer holds its 2 pending messages"):
            writer.submit(_RecordOp(99, seen))
        assert not writer.is_out_of_service(), "back-pressure is not a failure of the writer"
        gate.release.set()
        assert held.result(timeout=10) == "gate"
        assert [one.result(timeout=10) for one in waiting] == [0, 1]
        assert seen == [0, 1], "the refused op never ran"
    finally:
        gate.release.set()
        writer.stop()


def test_stop_lays_every_accepted_op_in_order_before_it_returns(tmp_path: Path) -> None:
    db = str(tmp_path / "vault.db")
    writer = DurableWriter(lambda: _context(db))
    writer.start()
    gate = _GateOp()
    seen: list = []
    held = writer.submit(gate)
    assert gate.entered.wait(10)
    accepted = [writer.submit(_RecordOp(number, seen)) for number in range(5)]
    stopper = threading.Thread(target=writer.stop)
    stopper.start()
    stopper.join(0.2)
    assert stopper.is_alive(), "stop waits for the ops it accepted"
    with pytest.raises(RuntimeError, match="after stop"):
        writer.submit(_RecordOp(99, seen))
    gate.release.set()
    stopper.join(10)
    assert not stopper.is_alive()
    assert held.result(timeout=0) == "gate"
    assert [one.result(timeout=0) for one in accepted] == [0, 1, 2, 3, 4]
    assert seen == [0, 1, 2, 3, 4]


def test_a_dying_writer_wakes_every_caller_still_waiting(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list = []
    monkeypatch.setattr(threading, "excepthook", lambda args: errors.append(args.exc_value))
    db = str(tmp_path / "vault.db")
    writer = DurableWriter(lambda: _context(db))
    writer.start()
    gate = _GateOp()
    seen: list = []
    writer.submit(gate)
    assert gate.entered.wait(10)
    dying = writer.submit(_DeathOp())
    read_behind = writer.submit(_RecordOp(1, seen))
    write_behind = writer.submit(_BoomOp(RuntimeError("never runs")))
    gate.release.set()
    with pytest.raises(_WriterDeath):
        dying.result(timeout=10)
    with pytest.raises(RuntimeError, match="durable service unavailable"):
        read_behind.result(timeout=10)
    assert write_behind.result(timeout=10) is None, "a mutation behind the death is dropped loudly, not left waiting"
    assert seen == []
    writer.stop()
    assert writer.is_out_of_service()
    assert len(errors) == 1 and isinstance(errors[0], _WriterDeath)
