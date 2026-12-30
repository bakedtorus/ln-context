"""행 장부와 버킷 칸 — 즉시 쓰기 트랜잭션·지문·판 번호 CAS.

과녁 다섯:

- **덧붙임의 직렬화는 즉시 쓰기 트랜잭션이 진다** — 그 안에서 행렬 길이를 읽어야
  두 라이터가 같은 행 번호를 안 받는다.
- **철거는 행을 끄는 것**이고 죽은 행 계수가 함께 오른다(재구축의 저울).
- **지문은 항목마다 서수 순**이다 — 화해가 «달라졌나»를 그 열로 본다.
- **판 번호는 CAS로만 오른다** — 시작할 때와 다르면 진 것이다.
- **세대·차원이 어긋나면 크게 올린다** — 디렉터리를 새로 세우라는 신호다.
"""

from __future__ import annotations

import os
import sys
import threading
from pathlib import Path

import pytest
from environment_plugin import skip_unless

from lnsealedrecord.index_ledger import (
    NO_EPOCH,
    IndexLedger,
    IndexLedgerBroken,
)

GENERATION = "gen|one"


def _ledger(tmp_path: Path, name: str = "ledger.sqlite3") -> IndexLedger:
    ledger = IndexLedger(tmp_path / name, GENERATION)
    ledger.align()
    return ledger


def _admit(
    ledger: IndexLedger, item_no: int, first_row: int, pieces: int
) -> None:
    with ledger.writing() as connection:
        ledger.retire(connection, item_no)
        ledger.admit(
            connection,
            item_no,
            first_row,
            [(f"§{one}", f"hash{item_no}-{one}") for one in range(pieces)],
            None,
        )


def test_a_fresh_ledger_knows_nothing_yet(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    assert ledger.dimension() is None
    assert ledger.epoch() == NO_EPOCH
    assert ledger.row_totals() == (0, 0)
    assert ledger.max_row_no() == -1
    assert ledger.live_items() == set()


def test_admitting_lays_the_rows_and_the_boundary_follows(
    tmp_path: Path,
) -> None:
    ledger = _ledger(tmp_path)

    _admit(ledger, 4, 0, 3)
    _admit(ledger, 9, 3, 2)

    assert ledger.row_totals() == (5, 5)
    assert ledger.live_item_count() == 2
    assert ledger.max_live_item() == 9
    assert ledger.max_row_no() == 4
    assert ledger.covers(4) and not ledger.covers(5)
    assert [row.row_no for row in ledger.live_rows()] == [0, 1, 2, 3, 4]


def test_re_admitting_turns_the_old_rows_off(tmp_path: Path) -> None:
    """행렬은 덧붙이기만 하므로 옛 자리는 «끄는» 것으로만 사라진다."""
    ledger = _ledger(tmp_path)
    _admit(ledger, 4, 0, 3)

    _admit(ledger, 4, 3, 1)

    assert ledger.row_totals() == (4, 1)
    assert ledger.dead_rows() == 3
    assert [row.row_no for row in ledger.live_rows()] == [3]


def test_retiring_bumps_the_dead_count(tmp_path: Path) -> None:
    ledger = _ledger(tmp_path)
    _admit(ledger, 1, 0, 2)

    with ledger.writing() as connection:
        assert ledger.retire(connection, 1) == 2
        assert ledger.retire(connection, 1) == 0    # 이미 꺼진 자리

    assert ledger.dead_rows() == 2
    assert ledger.live_items() == set()


def test_the_fingerprints_come_back_in_piece_order(tmp_path: Path) -> None:
    """화해가 «달라졌나»를 이 열로 본다 — 순서가 곧 뜻이다."""
    ledger = _ledger(tmp_path)
    _admit(ledger, 7, 0, 3)

    assert ledger.fingerprints()[7] == (
        "hash7-0",
        "hash7-1",
        "hash7-2",
    )
    assert ledger.fingerprints([7]) == ledger.fingerprints()
    assert ledger.fingerprints([8]) == {}


def test_the_bucket_query_only_opens_the_named_buckets(
    tmp_path: Path,
) -> None:
    ledger = _ledger(tmp_path)
    with ledger.writing() as connection:
        ledger.admit(
            connection, 1, 0, [("§0", "a"), ("§1", "b")], [5, 9]
        )

    assert [row.row_no for row in ledger.live_rows([5])] == [0]
    assert [row.row_no for row in ledger.live_rows([9])] == [1]
    assert [row.row_no for row in ledger.live_rows([5, 9])] == [0, 1]
    assert ledger.live_rows([3]) == []


def test_the_plate_number_only_rises_through_a_matching_cas(
    tmp_path: Path,
) -> None:
    """시작할 때와 다르면 진 것이다 — 다른 프로세스가 먼저 세웠다."""
    ledger = _ledger(tmp_path)

    with ledger.writing() as connection:
        assert ledger.claim_epoch(connection, NO_EPOCH, 1, 100) is True
    with ledger.writing() as connection:
        assert ledger.claim_epoch(connection, NO_EPOCH, 1, 100) is False

    assert ledger.epoch() == 1
    assert ledger.epoch_rows() == 100


def test_a_failed_transaction_leaves_nothing_behind(tmp_path: Path) -> None:
    """즉시 쓰기 트랜잭션 하나가 원자 단위다 — 반쪽이 남지 않는다."""
    ledger = _ledger(tmp_path)

    with pytest.raises(RuntimeError):
        with ledger.writing() as connection:
            ledger.admit(connection, 1, 0, [("§0", "a")], None)
            raise RuntimeError("폼이 되돌아갔다")

    assert ledger.row_totals() == (0, 0)


def test_the_dimension_is_settled_once_and_then_guarded(
    tmp_path: Path,
) -> None:
    """세대를 안 바꾸고 모델만 갈아 끼운 배선을 여기서 멈춘다."""
    ledger = _ledger(tmp_path)
    with ledger.writing() as connection:
        ledger.adopt_dimension(connection, 768)
        ledger.adopt_dimension(connection, 768)   # 같은 값은 조용하다
    assert ledger.dimension() == 768

    with pytest.raises(IndexLedgerBroken):
        with ledger.writing() as connection:
            ledger.adopt_dimension(connection, 1024)


def test_a_foreign_generation_is_refused_loudly(tmp_path: Path) -> None:
    """지문이 같은데 세대가 다르다 = 있을 수 없는 상태이거나 깨진 파일이다."""
    _ledger(tmp_path)

    stranger = IndexLedger(tmp_path / "ledger.sqlite3", "gen|two")

    with pytest.raises(IndexLedgerBroken):
        stranger.align()


def test_rows_carry_over_with_new_numbers_on_a_rebuild(
    tmp_path: Path,
) -> None:
    """재구축은 살아 있는 행을 **행 번호 순**으로 새로 눕힌다."""
    source = _ledger(tmp_path, "old.sqlite3")
    _admit(source, 1, 0, 2)
    _admit(source, 2, 2, 1)
    with source.writing() as connection:
        source.adopt_dimension(connection, 16)
        source.retire(connection, 1)

    fresh = _ledger(tmp_path, "new.sqlite3")
    with fresh.writing() as connection:
        fresh.absorb_meta_from(connection, source)
        fresh.seat_rows(connection, source.rows_in_order())

    assert fresh.row_totals() == (1, 1)
    assert [row.row_no for row in fresh.live_rows()] == [0]
    assert fresh.live_items() == {2}
    assert fresh.dimension() == 16
    assert fresh.dead_rows() == 0          # 실제로 걷어냈으므로 0이 참이다


def _open_descriptors_on(path: Path) -> int:
    """이 프로세스가 *path* (와 그 ``-wal``·``-shm``)에 쥔 파일 기술자 수."""
    skip_unless("posix", reason="open descriptors are counted on linux and darwin only")
    names = {str(path.resolve()) + suffix for suffix in ("", "-wal", "-shm")}
    if sys.platform.startswith("linux"):
        found = 0
        for entry in os.listdir("/proc/self/fd"):
            try:
                target = os.readlink(f"/proc/self/fd/{entry}")
            except OSError:
                continue
            found += target in names
        return found
    if sys.platform == "darwin":
        import fcntl

        found = 0
        for entry in os.listdir("/dev/fd"):
            try:
                raw = fcntl.fcntl(int(entry), fcntl.F_GETPATH, bytes(1024))
            except OSError:
                continue
            target = os.path.realpath(raw.split(b"\0", 1)[0].decode())
            found += target in {os.path.realpath(one) for one in names}
        return found
    raise AssertionError(f"no open descriptor count on {sys.platform}")


def test_connections_of_ended_threads_do_not_pile_up(tmp_path: Path) -> None:
    """요청마다 새 스레드가 장부를 읽고 끝나도 기술자가 자라지 않는다."""
    ledger = _ledger(tmp_path)
    _admit(ledger, 7, 0, 2)
    path = ledger.path()
    before = _open_descriptors_on(path)
    assert before > 0
    answers: list[int] = []

    def one_request() -> None:
        answers.append(ledger.live_item_count())

    for _ in range(200):
        worker = threading.Thread(target=one_request)
        worker.start()
        worker.join()

    after = _open_descriptors_on(path)
    assert answers == [1] * 200
    # 끝난 스레드 하나(마지막 요청)의 연결만 아직 다음 개방을 기다린다.
    assert after - before <= 3, (before, after)
    ledger.close_all()
    assert _open_descriptors_on(path) == 0
