"""옛 형식 로그 파일의 백업 디렉터리 — 새 블록이 옮기고, 아무것도 지우지 않는다.

옛 이름 바꾸기 회전이 남긴 ``<이름>`` · ``<이름>.1``…``.3`` 은 새 블록을 여는 자리가
같은 폴더의 ``<이름>.legacy-<YYYYMMDD-HHMMSS>/`` 로 파일 이름 그대로 옮긴다. 옮기기의
실패는 이름 바꾸기 seam 에 실패를 주입해 만든다. 시각은 주입한 시계다.
"""

from __future__ import annotations

import errno
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Set

import pytest

from lncontextservice.operational_space.legacy_log_backup import (
    backup_directory_name,
    backups_of,
)
from lncontextservice.operational_space.slot_block_log import SlotBlockLog
from lncontextservice.operational_space.space_policy import BlockLimits

SEOUL = timezone(timedelta(hours=9))


class Clock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now = self.now + timedelta(**delta)


def _clock() -> Clock:
    return Clock(datetime(2026, 9, 30, 23, 0, 5, tzinfo=SEOUL))


class FlakyRename:
    """이름 바꾸기 seam — *refused* 에 든 파일 이름은 실패시키고 나머지는 실제로 옮긴다."""

    def __init__(self) -> None:
        self.refused: Set[str] = set()
        self.calls: List[str] = []

    def __call__(self, source: Path, target: Path) -> None:
        self.calls.append(source.name)
        if source.name in self.refused:
            raise PermissionError(errno.EACCES, "held open by another process", str(source))
        source.rename(target)


def _legacy_files(directory: Path, name: str = "x.log") -> Dict[str, bytes]:
    """옛 이름 바꾸기 회전의 흔적 — 활성 파일과 .1..3 (내용은 저마다 다르다)."""
    contents = {
        name: b'{"at": 4.0, "note": "active"}\n' * 3,
        f"{name}.1": b'{"at": 3.0, "note": "one"}\n' * 5,
        f"{name}.2": b"\x00\xffbinary-ish\r\n" * 2,
        f"{name}.3": b'{"at": 1.0, "note": "oldest"}\n',
    }
    for file_name, payload in contents.items():
        (directory / file_name).write_bytes(payload)
    return contents


def _header(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8").splitlines()[0])


@pytest.mark.parametrize("slot_count", [14, 3])
def test_the_first_new_block_moves_every_legacy_file_into_one_backup(
    tmp_path: Path, slot_count: int, caplog: pytest.LogCaptureFixture,
) -> None:
    """슬롯 수 3 이면 ``.3`` 은 슬롯 수 밖이다 — 헤더가 없으니 같이 옮긴다."""
    contents = _legacy_files(tmp_path)
    clock = _clock()
    log = SlotBlockLog(tmp_path / "x.log", BlockLimits(slot_count, 10_000), now=clock)
    with caplog.at_level(logging.WARNING):
        assert log.append_line("first") is None
    backup = tmp_path / "x.log.legacy-20260930-230005"
    assert backup.is_dir()
    assert {path.name: path.read_bytes() for path in backup.iterdir()} == contents
    assert not any((tmp_path / file_name).exists() for file_name in contents)
    current = log.current_block()
    assert current is not None and current.index == 0
    assert log.lines() == ["first"]
    moved = [r for r in caplog.records if "legacy log file moved" in r.getMessage()]
    assert len(moved) == 4 and all(r.levelno == logging.WARNING for r in moved)
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "x.log.0", "x.log.legacy-20260930-230005", "x.log.lock",
    ]


def test_a_failed_move_leaves_the_file_logs_an_error_and_the_next_block_retries(
    tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
    contents = _legacy_files(tmp_path)
    clock = _clock()
    rename = FlakyRename()
    rename.refused = {"x.log.1"}
    log = SlotBlockLog(tmp_path / "x.log", BlockLimits(14, 10_000), now=clock, rename=rename)
    with caplog.at_level(logging.WARNING):
        log.append_line("day one")
    first = tmp_path / "x.log.legacy-20260930-230005"
    assert sorted(path.name for path in first.iterdir()) == ["x.log", "x.log.2", "x.log.3"]
    assert (tmp_path / "x.log.1").read_bytes() == contents["x.log.1"]  # 제자리 · 그대로
    left = [r for r in caplog.records if "left in place" in r.getMessage()]
    assert len(left) == 1 and left[0].levelno == logging.ERROR
    assert "x.log.1" in left[0].getMessage() and "held open" in left[0].getMessage()
    # 옮기지 못한 슬롯은 건너뛴다 — 새 블록은 0 번이고 줄은 거기 섰다.
    current = log.current_block()
    assert current is not None and current.index == 0
    assert log.lines() == ["day one"]

    rename.refused = set()
    clock.advance(days=1)
    log.append_line("day two")
    second = tmp_path / "x.log.legacy-20261001-230005"
    assert {path.name: path.read_bytes() for path in second.iterdir()} == {
        "x.log.1": contents["x.log.1"],
    }
    current = log.current_block()
    assert current is not None and current.index == 1  # 비워진 1 번이 다음 블록이다
    assert log.lines() == ["day one", "day two"]


def test_when_nothing_can_be_moved_no_empty_backup_is_left(tmp_path: Path) -> None:
    _legacy_files(tmp_path)
    rename = FlakyRename()
    rename.refused = {"x.log", "x.log.1", "x.log.2", "x.log.3"}
    log = SlotBlockLog(tmp_path / "x.log", BlockLimits(14, 10_000), now=_clock(), rename=rename)
    log.append_line("line")
    assert backups_of(tmp_path) == ()
    assert not any(".legacy-" in path.name for path in tmp_path.iterdir())
    assert log.lines() == ["line"]


def test_an_old_writer_recreating_the_base_file_goes_into_a_second_backup(tmp_path: Path) -> None:
    contents = _legacy_files(tmp_path)
    clock = _clock()
    log = SlotBlockLog(tmp_path / "x.log", BlockLimits(14, 10_000), now=clock)
    log.append_line("day one")
    # 배포 전환 중의 옛 작성자가 활성 파일을 다시 만든다.
    (tmp_path / "x.log").write_bytes(b'{"note": "old writer again"}\n')
    log.append_line("same day — no new block, nothing moves")
    assert (tmp_path / "x.log").exists()
    clock.advance(days=1)
    log.append_line("day two")
    first = tmp_path / "x.log.legacy-20260930-230005"
    second = tmp_path / "x.log.legacy-20261001-230005"
    assert {path.name: path.read_bytes() for path in first.iterdir()} == contents
    assert {path.name: path.read_bytes() for path in second.iterdir()} == {
        "x.log": b'{"note": "old writer again"}\n',
    }
    assert [one.name() for one in backups_of(tmp_path, "x.log")] == [first.name, second.name]


def test_valid_slot_blocks_are_never_moved(tmp_path: Path) -> None:
    clock = _clock()
    log = SlotBlockLog(tmp_path / "x.log", BlockLimits(3, 10_000), now=clock)
    for day in range(3):
        log.append_line(f"day {day}")
        clock.advance(days=1)
    headers = {index: _header(log.slot_path(index)) for index in range(3)}
    # 슬롯 수 밖의 블록(옛 설정의 흔적)도 헤더가 서 있으면 옮기지 않는다.
    beyond = tmp_path / "x.log.7"
    beyond.write_bytes(log.slot_path(1).read_bytes())
    (tmp_path / "x.log").write_bytes(b"legacy active\n")
    log.append_line("day 3")
    (backup,) = backups_of(tmp_path)
    assert sorted(path.name for path in backup.path.iterdir()) == ["x.log"]
    assert beyond.exists()
    # 새 블록은 가장 오래된 0 번을 다시 썼다 — 1·2 번 블록은 그대로다.
    assert {index: _header(log.slot_path(index)) for index in (1, 2)} == {
        index: headers[index] for index in (1, 2)
    }
    assert log.lines() == ["day 1", "day 2", "day 3"]


def test_a_colliding_backup_name_gets_a_suffix(tmp_path: Path) -> None:
    clock = _clock()
    taken = tmp_path / backup_directory_name("x.log", clock.now)
    taken.mkdir()
    (taken / "someone-elses.txt").write_bytes(b"keep me")
    (tmp_path / "x.log").write_bytes(b"legacy\n")
    SlotBlockLog(tmp_path / "x.log", BlockLimits(3, 10_000), now=clock).append_line("x")
    assert (taken / "someone-elses.txt").read_bytes() == b"keep me"
    assert sorted(path.name for path in taken.iterdir()) == ["someone-elses.txt"]
    suffixed = tmp_path / f"{taken.name}-2"
    assert (suffixed / "x.log").read_bytes() == b"legacy\n"


def test_backups_are_measured_by_name_and_bytes(tmp_path: Path) -> None:
    _legacy_files(tmp_path)
    _legacy_files(tmp_path, "y.log")
    clock = _clock()
    SlotBlockLog(tmp_path / "x.log", BlockLimits(14, 10_000), now=clock).append_line("x")
    SlotBlockLog(tmp_path / "y.log", BlockLimits(14, 10_000), now=clock).append_line("y")
    (tmp_path / "not-a-backup.legacy-x").mkdir()
    found = backups_of(tmp_path)
    assert [one.name() for one in found] == [
        "x.log.legacy-20260930-230005", "y.log.legacy-20260930-230005",
    ]
    expected = sum(len(payload) for payload in _payloads())
    assert [(one.log_name, one.size_bytes, one.file_count) for one in found] == [
        ("x.log", expected, 4), ("y.log", expected, 4),
    ]
    assert [one.name() for one in backups_of(tmp_path, "y.log")] == [
        "y.log.legacy-20260930-230005",
    ]
    assert backups_of(tmp_path / "missing") == ()


def _payloads() -> List[bytes]:
    return [
        b'{"at": 4.0, "note": "active"}\n' * 3,
        b'{"at": 3.0, "note": "one"}\n' * 5,
        b"\x00\xffbinary-ish\r\n" * 2,
        b'{"at": 1.0, "note": "oldest"}\n',
    ]
