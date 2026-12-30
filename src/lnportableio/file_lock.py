"""file_lock — 플랫폼 차이를 한 자리가 진다: sidecar 파일 잠금 · 디렉터리 fsync · UTF-8 스트림.

이 저장소가 프로세스 사이를 직렬화하는 수단은 **교체되지 않는 sidecar 파일**의
배타 잠금이다(색인 디렉터리의 ``access.lock`` · 관측 장부와 상기 상태의
``.lock``). 그 잠금의 시스템 호출은 플랫폼마다 다르다 — POSIX 는 ``fcntl.flock``,
Windows 는 ``msvcrt.locking`` 의 첫 바이트 잠금 — 그리고 그 차이를 소비처마다
각자 알면 하나가 반드시 낡는다. 그래서 백엔드는 이 모듈이 import
시점에 한 번 고르고, 소비처는 **얼마나 기다릴지**만 말한다.

★**잠금 파일에는 쓰지 않는다**: Windows 의 바이트 잠금은 파일 끝 너머에도 걸리므로
빈 잠금 파일도 바이트 0 을 그대로 잠근다. 획득 앞에 첫 바이트를 쓰면 두 획득자가
같은 빈 파일을 볼 때 한쪽의 쓰기가 다른 쪽이 잠근 바이트에 닿아 EACCES 로
떨어지므로, 그 걸음을 두지 않는다. 옛 판이 남긴 ``\\0`` 한 바이트의
잠금 파일도 같은 바이트 0 을 잠가 서로를 배제한다.

★**대기 정책은 여기 없다**: 이 모듈이 정하는 것은 «어느 오류가 «아직 잠겨 있다»
인가»와 폴링뿐이다. 색인은 장부의 busy 시한을, 관측 장부는 무제한을, 상기 상태는
0.25 초를 각자 넘긴다 — OS 호환을 이유로 짧은 훅의 대기를 늘리면 호스트의
timeout 과 충돌한다.

★**디렉터리 fsync 는 플랫폼마다 보장이 다르다**: 포인터를 ``os.replace`` 로 갈아
끼운 뒤 POSIX 는 디렉터리 기술자를 fsync 해야 이름 변경이 내구된다. Windows 에는
디렉터리를 그렇게 여는 API 가 없고 CPython 의 ``os.replace`` 는
``MOVEFILE_REPLACE_EXISTING`` 만 넘기므로(write-through 플래그는 넘기지 않는다),
전원 장애 직전의 이름 변경이 남는다는 보장을 **이 코드는 하지 않는다**.
복구 재료는 파일 보존 규율이 지킨다 — 옛 쌍은 지우지 않으므로
«포인터는 옛 쌍·새 쌍 파일은 남음»이라는 상태에서는 색인이 옛 쌍으로 열리고 새
번호는 그 뒤로 발급되며 다음 기동의 화해·따라잡기가 현행을 다시 편입한다(그
상태는 시험이 세운다). 전원 장애가 남길 수 있는 상태 **전량**을 열거해 증명한
것은 아니다 — 그 밖의 상태에서 무엇이 남는가는 미증명이다.
"""

from __future__ import annotations

import errno
import logging
import os
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Callable, FrozenSet, Iterator

from lnportableio.binary_file import open_directory_descriptor

logger = logging.getLogger(__name__)

# «아직 잠겨 있다»로 읽는 errno — POSIX flock 의 EAGAIN(EWOULDBLOCK), Windows
# msvcrt 의 EACCES, 그리고 msvcrt 가 재시도 끝에 내는 EDEADLK. 이 밖의 OSError 는
# 잠금이 아니라 자리의 문제(권한·경로·I/O)라 그대로 올린다.
CONTENDED_ERRNOS: FrozenSet[int] = frozenset(
    {errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK}
)

# 폴링 간격의 기본 — 짧은 훅 잠금(0.25 초)과 긴 색인 잠금(수십 초)이 함께 쓰는 값.
DEFAULT_POLL_SECONDS = 0.01

IS_WINDOWS = sys.platform == "win32"

# 리터럴 플랫폼 비교 — mypy 가 이 갈래를 플랫폼별로 좁히도록(IS_WINDOWS 변수로는 못 좁힌다).
if sys.platform == "win32":  # pragma: no cover — POSIX 게이트에서는 이 갈래가 돌지 않는다.
    import msvcrt

    def _acquire(stream: IO[bytes]) -> None:
        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)

    def _release(stream: IO[bytes]) -> None:
        stream.seek(0)
        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)

else:
    import fcntl

    def _acquire(stream: IO[bytes]) -> None:
        fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

    def _release(stream: IO[bytes]) -> None:
        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


acquire_backend: Callable[[IO[bytes]], None] = _acquire
release_backend: Callable[[IO[bytes]], None] = _release


@contextmanager
def exclusive_file_lock(
    path: Path,
    timeout: float | None,
    poll_seconds: float = DEFAULT_POLL_SECONDS,
) -> Iterator[None]:
    """*path* 의 sidecar 파일을 배타로 잠근 채 본문을 돈다.

    *timeout* 이 ``None`` 이면 무한히 기다리고, 아니면 단조 시계로 잰 시한을 넘는
    순간 잠금 경로를 실은 :class:`TimeoutError` 를 올린다. 본문의 예외는 잠금을
    푼 뒤 그대로 전파된다. 부모 디렉터리는 없으면 만든다 — 잠금 파일은 «있어야
    잠글 수 있는» 자리라 만드는 것이 곧 첫 잠금이다.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    # 잠금 파일에는 아무것도 쓰지 않는다 — Windows 도 빈 파일의 바이트 0 을 잠근다.
    with path.open("a+b") as stream:
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            try:
                acquire_backend(stream)
                break
            except OSError as contended:
                if contended.errno not in CONTENDED_ERRNOS:
                    raise
                if deadline is not None and time.monotonic() >= deadline:
                    raise TimeoutError(
                        f"file lock timed out after {timeout}s: {path}"
                    ) from None
                time.sleep(poll_seconds)
        logger.debug("file lock acquired — %s", path)
        try:
            yield
        finally:
            release_backend(stream)
            logger.debug("file lock released — %s", path)


class HeldFileLock:
    """수명 동안 **쥐고 있는** sidecar 잠금 — 프로세스가 사는 동안 놓지 않는다.

    :func:`exclusive_file_lock` 은 본문 하나를 감싸는 잠금이고, 이것은 소유
    서버의 runtime 수명 잠금이다: 기동에서 비차단으로 한 번
    얻고, 종료(또는 프로세스 소멸)에서만 놓는다. 같은 binding 의 둘째 기동은
    :meth:`try_acquire` 가 거짓을 답해 알고, PID 파일을 보고 남을 죽이거나
    잠금을 지우는 일은 없다 — OS 가 프로세스 소멸에서 잠금을 거둔다.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._stream: IO[bytes] | None = None

    def path(self) -> Path:
        return self._path

    def is_held(self) -> bool:
        return self._stream is not None

    def try_acquire(self) -> bool:
        """비차단 획득 — 얻었으면 참, 남이 쥐고 있으면 거짓(그 밖의 오류는 올린다)."""
        if self._stream is not None:
            return True
        self._path.parent.mkdir(parents=True, exist_ok=True)
        stream = self._path.open("a+b")
        try:
            acquire_backend(stream)
        except OSError as contended:
            stream.close()
            if contended.errno in CONTENDED_ERRNOS:
                return False
            raise
        self._stream = stream
        logger.debug("lifetime lock acquired — %s", self._path)
        return True

    def release(self) -> None:
        stream = self._stream
        if stream is None:
            return
        self._stream = None
        try:
            release_backend(stream)
        finally:
            stream.close()
        logger.debug("lifetime lock released — %s", self._path)

    def forget_inherited(self) -> None:
        """Close this process's copy of an inherited lock file without unlocking it (POSIX ``fork`` child only).

        A forked child shares the parent's open file description; ``flock(LOCK_UN)`` on it would release the
        parent's lock. Closing the child's descriptor leaves the lock with the parent, and the child holds nothing.
        """
        stream = self._stream
        if stream is None:
            return
        self._stream = None
        stream.close()
        logger.debug("lifetime lock — inherited copy of %s closed in a forked child; the parent keeps it", self._path)


def fsync_directory(directory: Path) -> None:
    """``os.replace`` 뒤 디렉터리 항목의 내구성 — POSIX 는 fsync, Windows 는 보장 없음.

    Windows 는 디렉터리를 ``os.open`` 으로 열 수 없고 디렉터리 fsync 라는 API 가
    없다. 이 함수는 그 자리에서 **내구성을 보장한다고 말하지 않는다** — 이름
    변경은 원자적이되 전원 장애를 넘겨 남는다는 보장은 없다고 로그로 말하고
    돌아온다. 복구 재료는 옛 쌍 보존이 지키고, 입증된 것은 «포인터가 옛 쌍에
    남고 새 쌍 파일이 있는» 상태 하나뿐이며 다른 장애 상태는 미검증이다(모듈
    도크).
    """
    if IS_WINDOWS:  # pragma: no cover — POSIX 게이트에서는 이 갈래가 돌지 않는다.
        logger.debug(
            "directory fsync is not available on Windows — the rename in %s is "
            "atomic but not guaranteed to survive a power failure; the previous "
            "pair is retained as recovery material (a pointer left at it opens "
            "that pair), and other post-failure states are not proven", directory,
        )
        return
    descriptor = open_directory_descriptor(directory)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def reconfigure_stdio_utf8() -> None:
    """프로세스 경계의 표준 스트림 셋을 UTF-8 strict 로 세운다.

    Windows 의 기본 콘솔 인코딩은 로캘 코드 페이지라 한글 경로가 든 JSON 이 깨져
    들어오고 깨져 나간다. ``reconfigure`` 가 있는 스트림만 바꾸고(시험의 가짜
    스트림·닫힌 파이프는 없다) strict 로 두어 깨진 바이트가 조용히 대체 문자로
    바뀌지 않게 한다.
    """
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        reconfigure(encoding="utf-8", errors="strict")
