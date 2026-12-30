"""SlotBlockLog — 헤더 · 날짜와 상한의 새 블록 · 한 바퀴 · 헤더로 고르는 현재 블록 · 다중 프로세스.

새 블록은 여러 프로세스가 같은 로그에 덧붙이는 자리의 것이라, 시험도 실제 자식
프로세스 둘을 띄워 새 블록을 여러 번 가로지르게 한다. 줄을 잃거나 줄이 섞이면
(한 줄의 앞과 뒤가 다른 작성자의 것) 실패다. 날짜는 주입한 시계로 넘긴다.
"""

from __future__ import annotations

import errno
import json
import logging
import os
import subprocess
import sys
import textwrap
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, List

import pytest

from lnportableio.file_lock import exclusive_file_lock
from lncontextservice.hooks.hook_journal import JOURNAL_FILE_NAME, HookJournal
from lncontextservice.operational_space.log_retention import SETTINGS_FILE_NAME
from lncontextservice.operational_space.slot_block_log import (
    HEADER_DATE,
    HEADER_MARK,
    HEADER_STARTED_AT,
    SlotBlockLog,
)
from lncontextservice.operational_space.space_policy import (
    FAULT_LOG_ROTATION,
    HOOK_JOURNAL_ROTATION,
    BlockLimits,
)
from lncontextservice.surface.fault_log import FAULT_LOG_NAME, FaultLog
from lncontextservice.surface.surface_fault import SurfaceFault

SRC = Path(__file__).resolve().parents[2] / "src"
SEOUL = timezone(timedelta(hours=9))


class Clock:
    """주입하는 시계 — 부를 때마다 같은 시각, ``advance`` 로만 흐른다."""

    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now = self.now + timedelta(**delta)


def _clock() -> Clock:
    return Clock(datetime(2026, 9, 30, 23, 0, tzinfo=SEOUL))


def _raw(path: Path) -> List[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def _header(path: Path) -> Any:
    return json.loads(_raw(path)[0])


def test_the_first_write_opens_slot_zero_with_a_header(tmp_path: Path) -> None:
    clock = _clock()
    log = SlotBlockLog(tmp_path / "x.log", BlockLimits(slot_count=3, block_byte_cap=1000), now=clock)
    assert log.current_block() is None
    assert log.append_line("first") is None
    header = _header(log.slot_path(0))
    assert header == {
        HEADER_MARK: 1,
        HEADER_STARTED_AT: clock.now.isoformat(timespec="microseconds"),
        HEADER_DATE: "2026-09-30",
    }
    assert _raw(log.slot_path(0))[1:] == ["first"]
    assert not log.slot_path(1).exists() and not log.path().exists()
    current = log.current_block()
    assert current is not None and current.index == 0


def test_the_block_date_is_the_local_date_of_the_clock(tmp_path: Path) -> None:
    # 서울 00:30 은 UTC 로는 전날이다 — 헤더의 날짜는 로컬 날짜다.
    clock = Clock(datetime(2026, 10, 1, 0, 30, tzinfo=SEOUL))
    log = SlotBlockLog(tmp_path / "x.log", BlockLimits(3, 1000), now=clock)
    log.append_line("after midnight")
    assert _header(log.slot_path(0))[HEADER_DATE] == "2026-10-01"
    assert _header(log.slot_path(0))[HEADER_STARTED_AT].endswith("+09:00")


def test_a_clock_without_an_offset_is_refused(tmp_path: Path) -> None:
    log = SlotBlockLog(tmp_path / "x.log", BlockLimits(3, 1000), now=lambda: datetime(2026, 9, 30))
    with pytest.raises(ValueError, match="UTC offset"):
        log.append_line("no offset")


def test_a_date_change_opens_the_next_slot(tmp_path: Path) -> None:
    clock = _clock()
    log = SlotBlockLog(tmp_path / "x.log", BlockLimits(3, 1000), now=clock)
    log.append_line("day one")
    clock.advance(hours=2)  # 다음 날 01:00
    log.append_line("day two")
    assert _raw(log.slot_path(0))[1:] == ["day one"]
    assert _header(log.slot_path(1))[HEADER_DATE] == "2026-10-01"
    assert _raw(log.slot_path(1))[1:] == ["day two"]
    assert log.lines() == ["day one", "day two"]


def test_the_same_day_cap_opens_the_next_slot_and_blocks_share_the_date(tmp_path: Path) -> None:
    clock = _clock()
    log = SlotBlockLog(tmp_path / "x.log", BlockLimits(8, 200), now=clock)
    written = [f"line-{index:03d}-" + "a" * 40 for index in range(10)]
    for line in written:
        assert log.append_line(line) is None
        clock.advance(seconds=1)
    blocks = log.blocks_newest_first()
    assert len(blocks) >= 3
    assert {block.block_date for block in blocks} == {"2026-09-30"}
    # 시작 시각으로 갈린다 — 새것부터의 순서가 엄격하다.
    starts = [block.started_at for block in blocks]
    assert starts == sorted(starts, reverse=True) and len(set(starts)) == len(starts)
    one_line = len(written[0]) + 1
    for block in blocks[1:]:
        size = block.size or 0
        # 상한은 쓰기 전에 잰다 — 닫힌 블록은 상한 이상, 한 줄 넘침 이하.
        assert 200 <= size < 200 + one_line
    assert log.lines() == written


def test_the_wrap_around_overwrites_the_oldest_block(tmp_path: Path) -> None:
    clock = _clock()
    log = SlotBlockLog(tmp_path / "x.log", BlockLimits(3, 10_000), now=clock)
    for day in range(5):
        log.append_line(f"day {day}")
        clock.advance(days=1)
    # 슬롯 셋에 다섯 날 — 0,1,2,0,1 로 돌아 가장 오래된 둘이 비워졌다.
    assert _raw(log.slot_path(0))[1:] == ["day 3"]
    assert _raw(log.slot_path(1))[1:] == ["day 4"]
    assert _raw(log.slot_path(2))[1:] == ["day 2"]
    assert log.lines() == ["day 2", "day 3", "day 4"]
    current = log.current_block()
    assert current is not None and current.index == 1


def test_the_current_block_comes_from_the_headers_not_the_slot_number(tmp_path: Path) -> None:
    clock = _clock()
    log = SlotBlockLog(tmp_path / "x.log", BlockLimits(4, 10_000), now=clock)
    # 손으로 세운 슬롯들 — 가장 늦은 헤더는 1번이다(번호가 가장 크지 않아도).
    for index, started in ((0, "2026-09-28T09:00:00+09:00"), (1, "2026-09-30T08:00:00+09:00"),
                           (3, "2026-09-29T09:00:00+09:00")):
        header = {HEADER_MARK: 1, HEADER_STARTED_AT: started, HEADER_DATE: started[:10]}
        log.slot_path(index).write_text(json.dumps(header) + f"\nslot {index}\n", encoding="utf-8")
    current = log.current_block()
    assert current is not None and current.index == 1
    log.append_line("same day")
    assert _raw(log.slot_path(1))[1:] == ["slot 1", "same day"]
    assert log.lines() == ["slot 0", "slot 3", "slot 1", "same day"]


def _refuse_rename(source: Path, target: Path) -> None:
    raise PermissionError(errno.EACCES, "held open by another process", str(source))


def test_a_slot_without_a_header_that_cannot_be_moved_is_neither_current_nor_emptied(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    """옛 이름 바꾸기 회전의 ``.1`` 이 이 꼴이다 — 백업으로 못 옮기면 쓰지도 비우지도 않고 크게 알린다."""
    clock = _clock()
    log = SlotBlockLog(
        tmp_path / "x.log", BlockLimits(3, 10_000), now=clock, rename=_refuse_rename
    )
    legacy = '{"at": 1.0, "note": "from the rename rotation"}\n'
    log.slot_path(1).write_text(legacy, encoding="utf-8")
    newer_looking = '{"block_header": 1, "block_started_at": "not a time", "block_date": "x"}\n'
    log.slot_path(2).write_text(newer_looking, encoding="utf-8")
    slots = log.read_slots()
    assert slots[1].unrecognised and slots[2].unrecognised and not slots[0].is_block()
    assert log.current_block() is None
    log.append_line("day one")
    clock.advance(days=1)
    with caplog.at_level(logging.ERROR):
        log.append_line("day two")
    # 다음 슬롯 1·2 는 알아볼 수 없어 건너뛰고 한 바퀴 돌아 0 을 다시 쓴다.
    assert log.slot_path(1).read_text(encoding="utf-8") == legacy
    assert log.slot_path(2).read_text(encoding="utf-8") == newer_looking
    assert _raw(log.slot_path(0))[1:] == ["day two"]
    assert any("passed over" in record.getMessage() for record in caplog.records)


def test_no_usable_slot_fails_the_append_loudly(tmp_path: Path) -> None:
    log = SlotBlockLog(
        tmp_path / "x.log", BlockLimits(1, 10_000), now=_clock(), rename=_refuse_rename
    )
    log.slot_path(0).write_text("legacy line\n", encoding="utf-8")
    with pytest.raises(OSError, match="no block to append to"):
        log.append_line("nowhere")
    assert log.slot_path(0).read_text(encoding="utf-8") == "legacy line\n"


def test_a_clock_that_goes_back_still_orders_the_new_block_later(tmp_path: Path) -> None:
    clock = _clock()
    log = SlotBlockLog(tmp_path / "x.log", BlockLimits(3, 10), now=clock)
    log.append_line("first block is full at once")
    clock.advance(seconds=-5)  # 같은 날 · 시계가 뒤로
    log.append_line("second")
    current = log.current_block()
    assert current is not None and current.index == 1
    assert log.lines() == ["first block is full at once", "second"]


def test_next_line_path_names_the_slot_a_line_would_go_to(tmp_path: Path) -> None:
    clock = _clock()
    log = SlotBlockLog(tmp_path / "x.log", BlockLimits(3, 10_000), now=clock)
    assert log.next_line_path() == log.slot_path(0)
    log.append_line("one")
    assert log.next_line_path() == log.slot_path(0)
    clock.advance(days=1)
    assert log.next_line_path() == log.slot_path(1)  # 날짜가 바뀌면 다음 슬롯이다
    assert not log.slot_path(1).exists()  # 부작용이 없다


_WRITER = textwrap.dedent(
    """
    import sys
    import time
    from pathlib import Path
    from lncontextservice.operational_space.slot_block_log import SlotBlockLog
    from lncontextservice.operational_space.space_policy import BlockLimits

    path, name, count, go = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4]
    deadline = time.monotonic() + 30.0
    while not Path(go).exists():
        if time.monotonic() > deadline:
            sys.exit("no go file within 30 seconds: " + go)
        time.sleep(0.005)
    log = SlotBlockLog(Path(path), BlockLimits(slot_count=400, block_byte_cap=1024))
    for index in range(count):
        log.append_line(f"{name}:{index:05d}:" + name * 40)
    """
)


def test_two_processes_append_across_new_blocks_without_losing_or_mixing_lines(
    tmp_path: Path,
) -> None:
    path = tmp_path / "shared.log"
    go = tmp_path / "go"
    count = 600
    environment = dict(os.environ, PYTHONPATH=str(SRC))
    writers: List["subprocess.Popen[bytes]"] = []
    try:
        for name in ("A", "B"):
            writers.append(subprocess.Popen(
                [sys.executable, "-c", _WRITER, str(path), name, str(count), str(go)],
                env=environment,
            ))
        go.write_text("", encoding="utf-8")
        for writer in writers:
            assert writer.wait(timeout=120) == 0
    finally:
        # 단언이나 시한이 먼저 끝내도 자식을 남기지 않는다.
        for writer in writers:
            if writer.poll() is None:
                writer.kill()
            writer.wait(timeout=30)
    log = SlotBlockLog(path, BlockLimits(slot_count=400, block_byte_cap=1024))
    assert len(log.blocks_newest_first()) > 1, "the writers never crossed a new block"
    lines = log.lines()
    expected = {
        f"{name}:{index:05d}:" + name * 40 for name in ("A", "B") for index in range(count)
    }
    assert len(lines) == len(expected)
    assert set(lines) == expected
    # 작성자마다 제 순서가 보존된다(새 블록을 가로질러도 — 경합한 줄은 막 과거가 된
    # 블록의 끝에 눕을 수 있으므로 블록 순서로 이어 붙인 열에서 본다).
    for name in ("A", "B"):
        own = [line for line in lines if line.startswith(name + ":")]
        assert own == sorted(own)


def test_a_failed_truncation_is_loud_and_appends_stay_in_the_current_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    clock = _clock()
    log = SlotBlockLog(tmp_path / "stuck.log", BlockLimits(3, 10_000), now=clock)
    log.append_line("one")
    clock.advance(days=1)
    real_open = os.open

    def refuse_truncation(path: Any, flags: int, *args: Any, **kwargs: Any) -> int:
        if flags & os.O_TRUNC:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", refuse_truncation)
    with caplog.at_level(logging.ERROR):
        reason = log.append_line("two")
    assert reason is not None and "could not be opened" in reason
    assert any("could not be opened" in record.getMessage() for record in caplog.records)
    log.append_line("three")
    assert _raw(log.slot_path(0))[1:] == ["one", "two", "three"]
    monkeypatch.undo()
    assert log.append_line("four") is None
    assert _raw(log.slot_path(1))[1:] == ["four"]


def test_a_contended_block_lock_skips_this_new_block_only(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    clock = _clock()
    log = SlotBlockLog(tmp_path / "busy.log", BlockLimits(3, 10_000), lock_seconds=0.05, now=clock)
    log.append_line("before")
    clock.advance(days=1)
    with exclusive_file_lock(log.lock_path(), timeout=1.0):
        with caplog.at_level(logging.WARNING):
            reason = log.append_line("while-locked")
    assert reason is not None and "skipped" in reason
    assert _raw(log.slot_path(0))[1:] == ["before", "while-locked"]
    assert log.append_line("after") is None
    assert _raw(log.slot_path(1))[1:] == ["after"]


def test_the_first_block_under_a_contended_lock_fails_loudly(tmp_path: Path) -> None:
    log = SlotBlockLog(tmp_path / "busy.log", BlockLimits(3, 10_000), lock_seconds=0.05, now=_clock())
    with exclusive_file_lock(log.lock_path(), timeout=1.0):
        with pytest.raises(OSError, match="no block to append to"):
            log.append_line("no block yet")


def test_limits_are_positive_integers() -> None:
    for slot_count, cap in ((0, 1), (1, 0), (-1, 5), (True, 5), (2, 1.5)):
        with pytest.raises(ValueError):
            BlockLimits(slot_count, cap)  # type: ignore[arg-type]
    assert HOOK_JOURNAL_ROTATION == BlockLimits(14, 4 * 1024 * 1024)
    assert FAULT_LOG_ROTATION == BlockLimits(14, 4 * 1024 * 1024)
    assert HOOK_JOURNAL_ROTATION.worst_case_bytes() == 14 * 4 * 1024 * 1024


def test_the_hook_journal_writes_slot_blocks_with_its_retention(tmp_path: Path) -> None:
    store = tmp_path / "store.sqlite3"
    (tmp_path / SETTINGS_FILE_NAME).write_text(
        json.dumps({"hook_journal": {"slot_count": 2, "block_byte_cap": 64}}), encoding="utf-8",
    )
    journal = HookJournal.beside(str(store), "session_start")
    log = journal.log()
    assert log is not None and log.limits() == BlockLimits(2, 64)
    for index in range(4):
        HookJournal.beside(str(store), "session_start").note(f"note {index}")
    assert not (tmp_path / JOURNAL_FILE_NAME).exists()
    assert not (tmp_path / f"{JOURNAL_FILE_NAME}.2").exists()  # 슬롯은 둘뿐이다
    notes = [json.loads(line)["note"] for line in log.lines()]
    assert notes[-1] == "note 3"
    assert len(log.blocks_newest_first()) == 2


def test_a_refused_retention_file_sends_the_journal_line_to_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / SETTINGS_FILE_NAME).write_text(json.dumps({"hooks": {}}), encoding="utf-8")
    HookJournal.beside(str(tmp_path / "store.sqlite3"), "post_tool_use").note("kept?")
    err = capsys.readouterr().err
    assert "kept?" in err and "unknown fields" in err
    assert not (tmp_path / f"{JOURNAL_FILE_NAME}.0").exists()


def test_a_full_disk_on_the_hook_journal_goes_to_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    def full(*_: object, **__: object) -> int:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(os, "write", full)
    HookJournal.beside(str(tmp_path / "store.sqlite3"), "post_tool_use").note("lost?")
    monkeypatch.undo()
    err = capsys.readouterr().err
    assert "lost?" in err and "could not be written" in err


def test_the_fault_log_writes_slot_blocks_and_points_at_the_slot(tmp_path: Path) -> None:
    fault = SurfaceFault.of("retrieve_nodes", RuntimeError("boom"), 1.0)
    faults = FaultLog.beside(str(tmp_path / "store.sqlite3"))
    assert faults.path_text() == str(tmp_path.resolve() / f"{FAULT_LOG_NAME}.0")
    faults.record(fault)
    faults.record(fault)
    lines = faults.log().lines()
    # 사고 줄은 도구 이름과 거절 코드와 예외의 종류·메시지를 싣는다.
    assert [json.loads(line)["tool"] for line in lines] == ["retrieve_nodes", "retrieve_nodes"]
    assert all(json.loads(line)["message"] == "boom" for line in lines)
    assert faults.log().limits() == FAULT_LOG_ROTATION
