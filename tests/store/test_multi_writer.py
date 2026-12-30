"""한 저장소 = 한 소유 프로세스 — 잠금 충돌은 기다리지 않고 크게 실패한다.

옛 이 파일은 «다중 라이터 = 정상»의 시험이었다: 대기 시한, 폼 재실행, 소진 예외. 저장소는 이제 한
프로세스가 소유하고(``store.lock``) 그 안의 쓰기는 라이터 한 채널을 지나므로, 여기서 보는 것은 그 반대다.

가) 연결은 **기다리지 않는다** — ``open_database`` 의 ``busy_timeout`` 은 0이다.
나) 남이 쓰기 잠금을 쥔 동안의 폼은 **바로** 실패하고 아무것도 눕지 않으며, 라이터는 산다.
다) 저널 모드 전환도 **한 번** 해 보고 막히면 바로 올린다(재시도·잠 없음).
라) 한 라이터에 여러 스레드가 동시에 몰려도 발급은 한 열이다(채널 하나가 직렬화한다).
마) **실제 두 OS 프로세스**: 소유자가 쓰는 동안 둘째 프로세스는 store.lock에서 거절되고 아무것도 쓰지 않는다.
"""
from __future__ import annotations

import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import List, Optional

import pytest

from lncontext.body.product_stage_ids import (
    GENERATION_ID,
)
from lncontext.body.body_assembly import body_context_factory
from lncontext.body.confrontation_result import ConfrontationResult
from lncontext.body.reserve_op import ReserveOp
from lncontext.body.schema import ROOT_ITEM_NO, install_schema
from lncontext.store.durable_writer import DurableWriter
from lncontext.store.sqlite_database import open_database
from lncontext.store.store_ownership import store_ownership

class _SilentConfrontation:
    """대면 대역 — 0건 + 경계의 값들. 이 파일의 과녁(잠금)과 무관한 최소 몫."""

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


def _reserve_op(gist: str = GENERATION_ID) -> ReserveOp:
    return ReserveOp(
        gist=gist,
        body=f"{gist}의 본문",
        stage_tag=GENERATION_ID,
        parent_no=ROOT_ITEM_NO,
        confrontation=_SilentConfrontation(),
        now=time.time(),
        expiry_window=600.0,
    )


def _started(writer: DurableWriter) -> DurableWriter:
    writer.start()
    return writer


def _peer_connection(database_path: str) -> sqlite3.Connection:
    """형제 «프로세스»의 자리 — 자기 연결로 쓰기 잠금을 쥘 수 있는 raw 연결."""
    peer = open_database(database_path)
    install_schema(peer)
    return peer


# ── 가) 연결은 기다리지 않는다 ───────────────────────────────────────────────

def test_a_store_connection_does_not_wait_for_a_lock(tmp_path: Path) -> None:
    connection = open_database(str(tmp_path / "vault.sqlite3"))
    try:
        assert connection.execute("PRAGMA busy_timeout").fetchone()[0] == 0
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        connection.close()


# ── 나) 남의 쓰기 잠금 아래의 폼은 바로 실패한다 ──────────────────────────────

def test_a_form_under_a_peers_lock_fails_at_once_and_the_writer_lives(tmp_path: Path) -> None:
    db = str(tmp_path / "vault.sqlite3")
    # The peer stands the store (WAL, schema) first: two connections switching a fresh store's journal at once is itself
    # the collision 다) refuses, and the owner's opening order is fixed (the read connection before the writer).
    peer = _peer_connection(db)
    writer = _started(DurableWriter(body_context_factory(db)))
    try:
        assert writer.submit(_reserve_op()).result().reservation_no == 1
        peer.execute("BEGIN IMMEDIATE")
        started = time.monotonic()
        with pytest.raises(sqlite3.OperationalError, match="locked|busy"):
            writer.submit(_reserve_op()).result()
        assert time.monotonic() - started < 1.0, "the form did not wait for the peer"
        peer.rollback()
        assert writer.is_out_of_service() is False
        assert writer.submit(_reserve_op()).result().reservation_no == 2, "the refused form laid nothing"
    finally:
        writer.stop()
        peer.close()


# ── 다) 저널 모드 전환은 한 번이다 ───────────────────────────────────────────

def test_a_journal_switch_that_collides_is_raised_at_once(tmp_path: Path) -> None:
    db = str(tmp_path / "vault.sqlite3")
    setup = sqlite3.connect(db)
    setup.execute("CREATE TABLE t (x)")
    setup.execute("INSERT INTO t VALUES (1)")
    setup.commit()
    setup.close()
    reader = sqlite3.connect(db, timeout=0.0)
    try:
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM t").fetchall()  # a read lock in the rollback journal blocks the switch
        started = time.monotonic()
        with pytest.raises(sqlite3.OperationalError, match="locked|busy"):
            open_database(db)
        assert time.monotonic() - started < 1.0, "the switch was tried once, with no sleeps"
        reader.rollback()
    finally:
        reader.close()
    connection = open_database(db)
    try:
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    finally:
        connection.close()


# ── 라) 한 라이터의 발급은 한 열이다 ─────────────────────────────────────────

def test_many_threads_on_one_writer_issue_one_run_of_numbers(tmp_path: Path) -> None:
    db = str(tmp_path / "vault.sqlite3")
    writer = _started(DurableWriter(body_context_factory(db)))
    issued: List[int] = []
    lock = threading.Lock()
    barrier = threading.Barrier(4)

    def hammer(mark: str) -> None:
        barrier.wait()
        for turn in range(4):
            outcome = writer.submit(_reserve_op(f"{mark}-{turn}")).result()
            with lock:
                issued.append(outcome.reservation_no)

    try:
        threads = [threading.Thread(target=hammer, args=(mark,)) for mark in ("가", "나", "다", "라")]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    finally:
        writer.stop()
    assert sorted(issued) == list(range(1, 17))


# ── 마) 실제 두 OS 프로세스 ─────────────────────────────────────────────────

_CHILD = """
import sys
sys.path.insert(0, sys.argv[2])
from lncontext.store.store_ownership import StoreAlreadyOwnedError, acquire_store

try:
    acquire_store(sys.argv[1])
except StoreAlreadyOwnedError as owned:
    print(owned)
    raise SystemExit(3)
raise SystemExit(0)
"""


def test_a_second_process_is_refused_while_the_owner_writes(tmp_path: Path) -> None:
    """소유자가 저장소를 쥐고 쓰는 동안 둘째 프로세스는 store.lock에서 거절되고 아무것도 쓰지 않는다."""
    db = str(tmp_path / "vault.sqlite3")
    source = str(Path(__file__).resolve().parents[2] / "src")
    with store_ownership(db):
        writer = _started(DurableWriter(body_context_factory(db)))
        try:
            for turn in range(4):
                writer.submit(_reserve_op(f"부모 {turn}")).result()
            child = subprocess.run([sys.executable, "-c", _CHILD, db, source], capture_output=True, timeout=60)
            for turn in range(4, 8):
                writer.submit(_reserve_op(f"부모 {turn}")).result()
        finally:
            writer.stop()
    assert child.returncode == 3, child.stderr.decode("utf-8", "replace")
    assert b"owned by another process" in child.stdout
    peek = sqlite3.connect(db)
    try:
        numbers = [row[0] for row in peek.execute(
            "SELECT res_no FROM reservation_event WHERE kind = 'opened' ORDER BY res_no")]
    finally:
        peek.close()
    assert numbers == list(range(1, 9))
