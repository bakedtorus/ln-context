"""플랫폼 파일 잠금 — 백엔드 한 자리, 대기 정책은 호출자, 실패는 loud.

과녁: 1) 같은 sidecar 를 잡은 둘은 차례로 돈다(스레드·프로세스) 2) 시한을 넘기면
경로를 실은 TimeoutError 3) 본문 예외는 잠금을 풀고 전파 4) 잠긴 게 아닌 OSError 는
재시도 없이 그대로 5) 대상 파일 교체는 sidecar 잠금과 무관 6) 디렉터리 fsync 의
Windows 계약은 로그로 말한다 7) 스트림 재설정은 reconfigure 가 있는 것만 8)
IndexAccess 는 재진입은 통과·다른 객체는 파일로 경합한다.
"""

from __future__ import annotations

import errno
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
from environment_plugin import skip_unless

from lnportableio import file_lock
from lnportableio.file_lock import (
    exclusive_file_lock,
    fsync_directory,
    reconfigure_stdio_utf8,
)
from lnsealedrecord import index_access
from lnsealedrecord.index_access import IndexAccess

# ------------------------------------------------------------- 스레드 경합


def test_two_threads_take_turns_on_one_sidecar(tmp_path: Path) -> None:
    lock = tmp_path / "새폴더" / "장부.lock"  # 부모도 없다 — 첫 잠금이 만든다
    order: list[str] = []
    inside = threading.Event()
    release = threading.Event()

    def first() -> None:
        with exclusive_file_lock(lock, timeout=None):
            order.append("first-in")
            inside.set()
            release.wait(5)
            order.append("first-out")

    def second() -> None:
        inside.wait(5)
        with exclusive_file_lock(lock, timeout=5.0):
            order.append("second-in")

    a = threading.Thread(target=first)
    b = threading.Thread(target=second)
    a.start()
    b.start()
    inside.wait(5)
    time.sleep(0.1)  # second 가 대기 중임을 보이는 창
    assert order == ["first-in"]
    release.set()
    a.join(5)
    b.join(5)
    assert order == ["first-in", "first-out", "second-in"]


def test_a_holder_makes_the_second_time_out_with_the_path(tmp_path: Path) -> None:
    lock = tmp_path / "x.lock"
    held = threading.Event()
    release = threading.Event()

    def holder() -> None:
        with exclusive_file_lock(lock, timeout=None):
            held.set()
            release.wait(5)

    thread = threading.Thread(target=holder)
    thread.start()
    held.wait(5)
    try:
        started = time.monotonic()
        with pytest.raises(TimeoutError) as caught:
            with exclusive_file_lock(lock, timeout=0.2):
                pass
        assert str(lock) in str(caught.value)
        assert 0.15 <= time.monotonic() - started < 2.0
    finally:
        release.set()
        thread.join(5)


# ------------------------------------------------- 잠금 파일은 쓰지 않는다


@pytest.mark.parametrize("before", [None, b"\0"], ids=["new", "old_one_byte"])
def test_the_lock_file_keeps_its_bytes_and_still_excludes(tmp_path: Path, before: bytes | None) -> None:
    """두 잠금이 잠금 파일에 쓰지 않고도 서로를 배제한다 — 새 파일과 옛 판의 한 바이트 파일."""
    lock = tmp_path / "x.lock"
    if before is not None:
        lock.write_bytes(before)
    expected = b"" if before is None else before

    # Windows denies reads through another handle while byte 0 is locked.
    # Check size while held, and exact bytes after release.
    with exclusive_file_lock(lock, timeout=None):
        assert lock.stat().st_size == len(expected)
        with pytest.raises(TimeoutError):
            with exclusive_file_lock(lock, timeout=0.1):
                pass
        assert file_lock.HeldFileLock(lock).try_acquire() is False
    assert lock.read_bytes() == expected
    with exclusive_file_lock(lock, timeout=0.1):
        pass

    held = file_lock.HeldFileLock(lock)
    assert held.try_acquire() is True
    try:
        assert lock.stat().st_size == len(expected)
        with pytest.raises(TimeoutError):
            with exclusive_file_lock(lock, timeout=0.1):
                pass
    finally:
        held.release()
    assert lock.read_bytes() == expected
    with exclusive_file_lock(lock, timeout=0.1):
        pass
    assert lock.read_bytes() == expected


# ------------------------------------------------------------ 프로세스 경합

_CHILD = """
import sys, time
from pathlib import Path
from lnportableio.file_lock import exclusive_file_lock
with exclusive_file_lock(Path(sys.argv[1]), timeout=None):
    print("held", flush=True)
    time.sleep(float(sys.argv[2]))
"""


def test_another_process_holding_the_sidecar_blocks_this_one(tmp_path: Path) -> None:
    lock = tmp_path / "shared.lock"
    child = subprocess.Popen(
        [sys.executable, "-c", _CHILD, str(lock), "1.0"],
        stdout=subprocess.PIPE, text=True,
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}, encoding="utf-8")
    try:
        assert child.stdout is not None and child.stdout.readline().strip() == "held"
        with pytest.raises(TimeoutError):
            with exclusive_file_lock(lock, timeout=0.2):
                pass
        child.wait(10)
        with exclusive_file_lock(lock, timeout=1.0):  # 자식이 끝나면 바로 잡힌다
            pass
    finally:
        if child.poll() is None:
            child.kill()


# ------------------------------------------------------------ 해제와 오류


def test_an_exception_inside_releases_the_lock_and_propagates(tmp_path: Path) -> None:
    lock = tmp_path / "x.lock"
    with pytest.raises(RuntimeError, match="본문"):
        with exclusive_file_lock(lock, timeout=None):
            raise RuntimeError("본문의 실패")
    with exclusive_file_lock(lock, timeout=0.0):  # 즉시 — 풀려 있다
        pass


def test_an_error_that_is_not_contention_is_raised_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(stream: object) -> None:
        raise OSError(errno.ENOSPC, "no space")

    monkeypatch.setattr(file_lock, "acquire_backend", broken)
    started = time.monotonic()
    with pytest.raises(OSError) as caught:
        with exclusive_file_lock(tmp_path / "x.lock", timeout=5.0):
            pass
    assert caught.value.errno == errno.ENOSPC
    assert time.monotonic() - started < 1.0  # 5초를 기다리지 않았다


def test_replacing_the_guarded_file_does_not_touch_the_sidecar(tmp_path: Path) -> None:
    target = tmp_path / "장부.jsonl"
    lock = target.with_suffix(".lock")
    target.write_text("old\n", encoding="utf-8")
    held = threading.Event()
    release = threading.Event()

    def holder() -> None:
        with exclusive_file_lock(lock, timeout=None):
            held.set()
            release.wait(5)

    thread = threading.Thread(target=holder)
    thread.start()
    held.wait(5)
    try:
        fresh = tmp_path / "장부.tmp"
        fresh.write_text("new\n", encoding="utf-8")
        os.replace(fresh, target)  # 대상은 갈아 끼워도 sidecar 잠금은 그대로다
        with pytest.raises(TimeoutError):
            with exclusive_file_lock(lock, timeout=0.1):
                pass
    finally:
        release.set()
        thread.join(5)
    assert target.read_text(encoding="utf-8") == "new\n"


# ------------------------------------------------------- 디렉터리 fsync 계약


def test_directory_fsync_runs_on_posix(tmp_path: Path) -> None:
    skip_unless("posix", reason="the POSIX branch")
    fsync_directory(tmp_path)  # 열고 fsync 하고 닫는다 — 예외 없음이 전부다


def test_directory_fsync_on_windows_is_a_logged_contract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setattr(file_lock, "IS_WINDOWS", True)

    def never(*args: object, **kwargs: object) -> int:
        raise AssertionError("os.open must not be called on Windows")

    monkeypatch.setattr(file_lock.os, "open", never)
    with caplog.at_level(logging.DEBUG, logger="lnportableio.file_lock"):
        fsync_directory(tmp_path)
    assert any(
        "directory fsync is not available on Windows" in r.message
        and "not guaranteed" in r.message
        and "not proven" in r.message
        for r in caplog.records
    )


# ------------------------------------------------------------ 스트림 재설정


class _Reconfigurable:
    def __init__(self) -> None:
        self.calls: list[dict[str, str]] = []

    def reconfigure(self, **kwargs: str) -> None:
        self.calls.append(kwargs)


def test_only_streams_that_can_reconfigure_are_reconfigured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    good = _Reconfigurable()
    monkeypatch.setattr(sys, "stdin", object())  # reconfigure 없음 — 건너뛴다
    monkeypatch.setattr(sys, "stdout", good)
    monkeypatch.setattr(sys, "stderr", good)
    reconfigure_stdio_utf8()
    assert good.calls == [
        {"encoding": "utf-8", "errors": "strict"},
        {"encoding": "utf-8", "errors": "strict"},
    ]


# ---------------------------------------------------------------- IndexAccess


def test_index_access_reenters_in_one_object_and_contends_across_objects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(index_access, "BUSY_WAIT_SECONDS", 0.2)
    mine = IndexAccess(tmp_path)
    other = IndexAccess(tmp_path)
    with mine.hold():
        with mine.hold():  # 같은 객체·같은 스레드 — 파일 잠금을 다시 잡지 않는다
            pass
        with pytest.raises(TimeoutError) as caught:
            with other.hold():
                pass
        assert "access.lock" in str(caught.value)
    with other.hold():  # 풀린 뒤에는 잡힌다
        pass


# --------------------------------------------- 관측 장부 다중 프로세스 (외부 판의 증거)


def test_four_processes_appending_the_observed_ledger_lose_nothing(tmp_path: Path) -> None:
    """외부 판이 세운 실 프로세스 경합 — 네 프로세스가 25줄씩 덧붙여 100줄이 남는다."""
    target = tmp_path / "한글 공백" / "observed_paths.jsonl"
    code = """
import sys
from pathlib import Path
from lncontextservice.hooks.observed_path import ObservedPath, OP_WRITE
from lncontextservice.hooks.observed_paths_file import ObservedPathsFile
ledger = ObservedPathsFile(Path(sys.argv[1]))
for i in range(25):
    error = ledger.append(ObservedPath('/' + sys.argv[2] + '/' + str(i), OP_WRITE, float(i), session_id=sys.argv[2], tool_use_id=str(i)))
    assert error is None, error
"""
    src = str(Path(__file__).resolve().parents[1] / "src")
    children = [
        subprocess.Popen(
            [sys.executable, "-c", code, str(target), str(i)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={"PATH": "/usr/bin:/bin", "PYTHONPATH": src},
        )
        for i in range(4)
    ]
    for child in children:
        _, stderr = child.communicate(timeout=60)
        assert child.returncode == 0, stderr.decode()
    assert len(target.read_text(encoding="utf-8").splitlines()) == 100
