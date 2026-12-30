"""SlotBlockLog — 여러 프로세스가 덧붙이는 줄 로그의 **슬롯 블록 회전**.

로그 하나는 이름이 고정된 슬롯 N개(``<이름>.0`` … ``<이름>.{N-1}``)다. 쓰기는 **현재
블록** 하나에만 하고, 나머지 슬롯은 과거 블록이라 건드리지 않는다. 블록의 첫 줄은
헤더다::

    {"block_header": 1, "block_started_at": "<로컬 오프셋이 붙은 ISO 시각>", "block_date": "YYYY-MM-DD"}

날짜는 기계의 **로컬** 날짜다. 현재 블록은 헤더의 ``block_started_at`` 이 가장 늦은
슬롯이다 — 번호 파일은 없고 헤더가 유일한 정본이다.

훅 일지와 사고 열은 작성자가 여럿이다 — 훅은 호출마다 새 단발 프로세스이고, 사고
열은 stdio MCP 서버 여럿과 공용 서버가 함께 쓴다. 그래서 표준 라이브러리의
``RotatingFileHandler`` 를 쓰지 않는다(한 프로세스 안의 핸들러 하나를 전제한다).

규율은 다섯이다:

1. **덧붙이기는 잠그지 않는다**: 줄 하나를 운영체제가 끝에 붙이는 기술자
   (:func:`~lnportableio.binary_file.open_append_descriptor` — POSIX 는 ``O_APPEND``,
   Windows 는 ``FILE_APPEND_DATA`` 만 가진 handle)에 한 번의 쓰기로 낸다.
   덧붙이기는 슬롯을 만들지 않는다(``O_CREAT`` 없음) — 헤더 없는 슬롯이 생기지
   않게, 슬롯을 여는 것은 새 블록을 여는 자리 하나뿐이다.
2. **새 블록은 sidecar 잠금 아래서만**: 쓰기 전에 오늘의 로컬 날짜를 현재 블록 헤더의
   날짜와 비교하고, 다르거나 현재 블록이 ``block_byte_cap`` 에 닿았거나 블록이 아직
   없으면 잠금(:meth:`SlotBlockLog.lock_path`)을 얻고 **다시 본다** — 남이 먼저 새
   블록을 열었으면 그 블록에 쓴다. 아니면 다음 슬롯(현재 + 1 을 N 으로 나눈 나머지,
   블록이 없으면 0)을 ``O_TRUNC`` 로 비우고 헤더를 한 번에 쓴다. 같은 날 상한으로 넘긴
   블록들은 같은 ``block_date`` 를 나누고 ``block_started_at`` 으로 갈린다 — 가장
   오래된 블록이 먼저 비워진다. 이름 바꾸기가 없으므로 다른 프로세스가 연 파일의
   이름을 못 바꾸는 Windows 의 회전 실패가 없다(``O_BINARY`` 는 유지한다).
3. **경합한 작성자의 줄은 사라지지 않는다**: 현재 블록을 본 뒤 남이 새 블록을 열면 그
   작성자의 줄은 막 과거가 된 블록의 끝에 눕는다 — 받아들이는 꼴이다(줄은 잃지 않는다).
   새 블록의 시작 시각은 현재 블록의 시각보다 **반드시 늦게** 적는다(시계가 같거나
   뒤로 가면 현재 블록의 시각 + 1 µs) — 헤더의 순서가 곧 블록의 순서이므로.
4. **옛 형식 파일은 새 블록을 열 때 백업 디렉터리로 옮긴다**: 비어 있지
   않은데 첫 줄이 헤더가 아닌 슬롯(옛 이름 바꾸기 회전의 ``<이름>.1``…``.3`` 이 이
   꼴이다 · 손상된 블록도)과 슬롯 수 밖의 헤더 없는 ``<이름>.<n>``, 그리고 옛 회전의
   활성 파일 ``<이름>`` 은 현재 블록이 아니다. 새 블록을 여는 자리(잠금 아래 · 다시 본
   뒤)가 그것들을 같은 폴더의 ``<이름>.legacy-<YYYYMMDD-HHMMSS>/`` 로 파일 이름 그대로
   옮기고(:mod:`~lncontextservice.operational_space.legacy_log_backup`), 비워진 슬롯으로
   평소대로 진행한다 — 슬롯이 전부 비었으면 0 번에서 시작한다. 옮기지 못한 파일(남이
   연 파일을 못 옮기는 Windows 등)은 error 로그로 뜨고 제자리에 남아 **쓰지도 비우지도
   않고 건너뛴다** — 다음 새 블록이 다시 옮긴다. 옛 작성자가 배포 전환 중에 ``<이름>``
   을 다시 만들면 다음 새 블록이 그것을 새 백업 디렉터리로 옮긴다(블록은 하루 한 번
   남짓 열리므로 유계다). 헤더가 선 블록은 슬롯 수 밖의 것이라도 옮기지 않는다. 아무것도
   지우지 않는다 — 백업의 삭제는 사람의 일이고, 백업이 있는 동안 세션 첫머리의 좌표
   주입이 디렉터리마다 한 줄로 알린다.
5. **새 블록의 실패는 크게 뜨고 쓰기는 계속된다**: 잠금을 못 얻거나 슬롯을 비우지
   못하면 그 사실을 로그로 올리고 줄은 지금의 현재 블록에 눕는다 — 로그가 회전 실패로
   조용히 멈추지 않는다. **덧붙이기 자체의 실패는 올린다**(쓸 블록이 하나도 없는 것
   포함) — 부르는 쪽(훅 일지·사고 열·로깅 핸들러)이 이미 제 채널로 loud하게 말한다.

★**상한은 쓰기 전에 잰다**: 상한 바로 아래의 블록에 동시 작성자가 한 줄씩 더 얹을 수
있다. 최악 점유는
:meth:`~lncontextservice.operational_space.space_policy.BlockLimits.worst_case_bytes` 에
그 넘침을 더한 값이다.

★**시계는 주입한다**: *now* 는 로컬 오프셋이 붙은 ``datetime`` 을 답하는 callable 이다
(기본값은 기계의 로컬 시각). 오프셋 없는 시각은 헤더를 적을 수 없으므로 올린다.
"""

from __future__ import annotations

import errno
import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from lnportableio.file_lock import exclusive_file_lock
from lncontextservice.operational_space.legacy_log_backup import Rename, move_into_backup
from lncontextservice.operational_space.space_policy import BlockLimits
from lnportableio.binary_file import open_append_descriptor, open_binary_descriptor
from lnportableio.text_file import read_text_replacing_undecodable

logger = logging.getLogger(__name__)

LOCK_SUFFIX = ".lock"
# 새 블록 잠금의 대기 — 쥐는 동안 하는 일은 헤더 읽기와 슬롯 하나 비우기뿐이다. 짧은
# 훅의 시한을 먹지 않도록 짧게 두고, 못 얻으면 이번 새 블록은 건너뛴다(다음 덧붙이기가
# 다시 본다).
ROTATION_LOCK_SECONDS = 0.25

# 헤더 한 줄의 필드 — 진단과 읽는 쪽이 같은 이름으로 가른다.
HEADER_MARK = "block_header"
HEADER_VERSION = 1
HEADER_STARTED_AT = "block_started_at"
HEADER_DATE = "block_date"
# 슬롯의 첫 줄을 읽는 상한 — 헤더는 백 바이트 남짓이다. 이보다 길면 헤더가 아니다.
HEADER_READ_BYTES = 512

_TRUNCATE_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
_READ_FLAGS = os.O_RDONLY
_FILE_MODE = 0o644


def local_now() -> datetime:
    """기계의 로컬 시각 — 오프셋이 붙는다(헤더의 날짜는 이 시각의 로컬 날짜다)."""
    return datetime.now().astimezone()


@dataclass(frozen=True)
class SlotReading:
    """슬롯 하나를 첫 줄까지만 읽은 결과 — 내용은 읽지 않는다.

    *size* 가 ``None`` 이면 슬롯 파일이 없다. *started_at* 이 있으면 헤더가 선 블록이다.
    *unrecognised* 는 비어 있지 않은데 첫 줄이 헤더가 아닌 슬롯이다(옛 형식 · 손상).
    """

    index: int
    path: Path
    size: Optional[int]
    started_at: Optional[datetime] = None
    block_date: Optional[str] = None
    unrecognised: bool = False

    def is_block(self) -> bool:
        return self.started_at is not None


def read_slot(index: int, path: Path) -> SlotReading:
    """슬롯 하나의 첫 줄 — 헤더면 블록, 비었거나 없으면 빈 자리, 아니면 알아볼 수 없음.

    읽는 것은 앞의 :data:`HEADER_READ_BYTES` 바이트뿐이다. 읽기 자체의 실패(권한 등)는
    올린다 — 슬롯을 모른 채 새 블록을 고르면 남의 블록을 비울 수 있다.
    """
    try:
        descriptor = open_binary_descriptor(path, _READ_FLAGS)
    except FileNotFoundError:
        return SlotReading(index, path, None)
    try:
        size = os.fstat(descriptor).st_size
        head = os.read(descriptor, HEADER_READ_BYTES)
    finally:
        os.close(descriptor)
    if not head:
        return SlotReading(index, path, size)
    header = _parsed_header(head)
    if header is None:
        return SlotReading(index, path, size, unrecognised=True)
    started_at, block_date = header
    return SlotReading(index, path, size, started_at, block_date)


def _parsed_header(head: bytes) -> Optional[Tuple[datetime, str]]:
    newline = head.find(b"\n")
    if newline < 0:
        return None
    try:
        entry = json.loads(head[:newline].decode("utf-8"))
    except ValueError:
        return None
    if not isinstance(entry, dict) or entry.get(HEADER_MARK) != HEADER_VERSION:
        return None
    started_text = entry.get(HEADER_STARTED_AT)
    block_date = entry.get(HEADER_DATE)
    if not isinstance(started_text, str) or not isinstance(block_date, str):
        return None
    try:
        started_at = datetime.fromisoformat(started_text)
    except ValueError:
        return None
    if started_at.utcoffset() is None:
        return None
    return started_at, block_date


def latest_block(slots: Tuple[SlotReading, ...]) -> Optional[SlotReading]:
    """헤더의 시작 시각이 가장 늦은 블록 — 블록이 없으면 ``None``."""
    blocks = [slot for slot in slots if slot.started_at is not None]
    if not blocks:
        return None
    return max(blocks, key=_started)


def _started(slot: SlotReading) -> datetime:
    assert slot.started_at is not None
    return slot.started_at


class SlotBlockLog:
    """로그 하나 — 이름 · 한도 · 시계 한 벌. 줄을 현재 블록에 덧붙이고, 때가 되면 새 블록을 연다."""

    def __init__(
        self,
        path: Path,
        limits: BlockLimits,
        lock_seconds: float = ROTATION_LOCK_SECONDS,
        now: Callable[[], datetime] = local_now,
        rename: Rename = os.rename,
    ) -> None:
        """*rename* 은 옛 형식 파일을 백업으로 옮기는 이름 바꾸기의 seam 이다."""
        self._path = Path(path)
        self._limits = limits
        self._lock_seconds = lock_seconds
        self._now = now
        self._rename = rename

    def path(self) -> Path:
        """로그의 이름 자리 — 파일이 아니라 슬롯들의 접두다(``<이름>``)."""
        return self._path

    def limits(self) -> BlockLimits:
        return self._limits

    def lock_path(self) -> Path:
        """새 블록 잠금 자리 — ``<이름>.lock``. 모든 작성자가 이 한 자리에서 짓는다."""
        return self._path.with_name(self._path.name + LOCK_SUFFIX)

    def slot_path(self, index: int) -> Path:
        """``index`` 번 슬롯 — ``<이름>.<index>``."""
        return self._path.with_name(f"{self._path.name}.{index}")

    def slot_paths(self) -> Tuple[Path, ...]:
        """슬롯 수 안의 자리 전부(있든 없든)."""
        return tuple(self.slot_path(index) for index in range(self._limits.slot_count))

    # ------------------------------------------------------------------ 읽기

    def read_slots(self) -> Tuple[SlotReading, ...]:
        """슬롯마다 첫 줄까지만 — 슬롯 번호 순."""
        return tuple(read_slot(index, path) for index, path in enumerate(self.slot_paths()))

    def current_block(self) -> Optional[SlotReading]:
        """지금의 현재 블록 — 헤더의 시작 시각이 가장 늦은 슬롯."""
        return latest_block(self.read_slots())

    def blocks_newest_first(self) -> Tuple[SlotReading, ...]:
        """헤더가 선 블록을 새것부터 — 읽는 쪽이 필요한 만큼만 거슬러 읽는다."""
        blocks = [slot for slot in self.read_slots() if slot.is_block()]
        return tuple(sorted(blocks, key=_started, reverse=True))

    def next_line_path(self) -> Path:
        """지금 덧붙이면 줄이 놓일 슬롯 — 새 블록이 필요하면 그 슬롯이다(부작용 없음).

        사고 열이 응답에 싣는 ``traceback_file`` 이 이것이다. 그 사이에 남이 새 블록을
        열면 줄은 한 블록 옆에 놓일 수 있다(규율 3). 새 블록이 옛 형식 파일을 옮긴다고
        보고 다음 슬롯을 답한다(규율 4) — 옮기기가 실패하면 줄은 그 다음 슬롯에 놓인다.
        """
        now = self._clock()
        current = self.current_block()
        if current is not None and not self._needs_new_block(current, now):
            return current.path
        index = 0 if current is None else (current.index + 1) % self._limits.slot_count
        return self.slot_path(index)

    def block_lines(self, block: SlotReading) -> List[str]:
        """블록 하나의 줄 — 헤더 줄은 뺀다. 없어진 슬롯이면 빈 목록."""
        try:
            text = read_text_replacing_undecodable(block.path)
        except FileNotFoundError:
            return []
        return text.splitlines()[1:]

    def lines(self) -> List[str]:
        """모든 블록의 줄을 오래된 블록부터 — 헤더 줄은 뺀다(사람·시험이 읽는 꼴)."""
        found: List[str] = []
        for block in reversed(self.blocks_newest_first()):
            found.extend(self.block_lines(block))
        return found

    # ------------------------------------------------------------------ 쓰기

    def append_line(self, line: str) -> Optional[str]:
        """줄 하나를 현재 블록에 덧붙인다 — 새 블록이 실패했으면 그 사유, 아니면 ``None``.

        부모 디렉터리는 만들지 않는다 — 자리를 세우는 것은 부르는 쪽의 몫이다. 덧붙이기의
        실패(디스크 부족·권한·쓸 블록 없음)는 ``OSError`` 로 올린다. 새 블록의 실패는
        올리지 않는다 — 줄은 지금의 현재 블록에 서고, 사유는 로그와 반환값에 선다.
        """
        payload = (line + "\n").encode("utf-8")
        now = self._clock()
        current = self.current_block()
        reason: Optional[str] = None
        if current is None or self._needs_new_block(current, now):
            if not self._path.parent.is_dir():
                # 잠금은 없는 부모를 만든다 — 자리를 세우는 것은 부르는 쪽의 몫이다.
                raise FileNotFoundError(
                    errno.ENOENT, "the log directory does not exist", str(self._path.parent)
                )
            current, reason = self._open_new_block(now)
        if current is None:
            raise OSError(
                f"no block to append to — {self._path}: {reason}; the line was not written"
            )
        # Windows 의 C runtime 은 O_APPEND 를 «끝으로 이동 뒤 쓰기»로 흉내 내 작성자끼리 덮으므로,
        # 운영체제가 끝에 붙이는 descriptor 를 쓴다.
        descriptor = open_append_descriptor(current.path)
        try:
            _write_all(descriptor, payload)
        finally:
            os.close(descriptor)
        return reason

    # ------------------------------------------------------------------ 새 블록

    def _clock(self) -> datetime:
        now = self._now()
        if now.utcoffset() is None:
            raise ValueError(
                f"the clock of {self._path} answered a time without a UTC offset "
                f"({now.isoformat()}); a block header needs the local offset"
            )
        return now

    def _needs_new_block(self, current: SlotReading, now: datetime) -> bool:
        if current.block_date != now.date().isoformat():
            return True
        return (current.size or 0) >= self._limits.block_byte_cap

    def _open_new_block(
        self, now: datetime
    ) -> Tuple[Optional[SlotReading], Optional[str]]:
        """잠금 아래서 다시 보고, 여전히 필요하면 다음 슬롯을 비워 헤더를 쓴다.

        답은 (줄을 쓸 블록, 새 블록의 실패 사유)다. 블록이 하나도 없는데 실패했으면
        쓸 블록은 ``None`` 이다(부르는 쪽이 덧붙이기의 실패로 올린다).
        """
        try:
            with exclusive_file_lock(self.lock_path(), timeout=self._lock_seconds):
                return self._open_under_lock(now)
        except TimeoutError as contended:
            logger.warning(
                "new log block skipped — the block lock was not free within "
                "%.2fs (%s); the line goes to the current block and the next "
                "append retries · %s",
                self._lock_seconds, contended, self._path,
            )
            return self._current_after_failure(), f"new block skipped — {contended}"
        except OSError as unlockable:
            return self._current_after_failure(), self._failed(
                "the block lock could not be taken or the slots could not be read", unlockable
            )

    def _open_under_lock(
        self, now: datetime
    ) -> Tuple[Optional[SlotReading], Optional[str]]:
        slots = self.read_slots()
        current = latest_block(slots)
        if current is not None and not self._needs_new_block(current, now):
            return current, None  # 남이 먼저 새 블록을 열었다
        if self._set_aside_legacy(slots, now):
            slots = self.read_slots()
            current = latest_block(slots)
        target = self._next_slot(slots, current)
        if target is None:
            reason = self._failed(
                "no slot can take a new block — every other slot holds content "
                "without a block header that could not be moved into a backup",
                None,
            )
            return current, reason
        started_at = now
        if current is not None and current.started_at is not None and (
            started_at <= current.started_at
        ):
            # 헤더의 순서가 블록의 순서다 — 시계가 같거나 뒤로 가도 새 블록이 더 늦다.
            started_at = current.started_at + timedelta(microseconds=1)
        header = json.dumps(
            {
                HEADER_MARK: HEADER_VERSION,
                HEADER_STARTED_AT: started_at.isoformat(timespec="microseconds"),
                HEADER_DATE: now.date().isoformat(),
            }
        )
        try:
            descriptor = open_binary_descriptor(target.path, _TRUNCATE_FLAGS, _FILE_MODE)
            try:
                _write_all(descriptor, (header + "\n").encode("utf-8"))
            finally:
                os.close(descriptor)
        except OSError as unopenable:
            return self._current_after_failure(), self._failed(
                f"a new block could not be opened in slot {target.index}", unopenable
            )
        logger.debug(
            "new log block — %s slot %d (%s; previous %s)",
            self._path, target.index, now.date().isoformat(),
            "none" if current is None
            else f"slot {current.index} of {current.block_date}, {current.size} bytes",
        )
        return read_slot(target.index, target.path), None

    def _set_aside_legacy(self, slots: Tuple[SlotReading, ...], now: datetime) -> bool:
        """옛 형식 파일을 백업 디렉터리로 — 하나라도 옮겼으면 참(규율 4).

        대상은 옛 회전의 활성 파일 ``<이름>``, 헤더 없는 슬롯, 슬롯 수 밖의 헤더 없는
        ``<이름>.<n>`` 이다. 헤더가 선 블록은 어디에 있든 옮기지 않는다. 옮기기의 실패는
        :func:`~lncontextservice.operational_space.legacy_log_backup.move_into_backup` 이 파일마다
        error 로그로 올리고, 남은 파일은 :meth:`_next_slot` 이 건너뛴다.
        """
        legacy: List[Path] = []
        if self._path.is_file():
            legacy.append(self._path)
        legacy.extend(slot.path for slot in slots if slot.unrecognised)
        legacy.extend(
            beyond.path for beyond in self._beyond_slots() if beyond.unrecognised
        )
        if not legacy:
            return False
        logger.debug(
            "legacy log files found at a new block — %s: %s",
            self._path, ", ".join(path.name for path in legacy),
        )
        moved = move_into_backup(
            self._path.parent, self._path.name, legacy, now, self._rename
        )
        return bool(moved.moved)

    def _beyond_slots(self) -> List[SlotReading]:
        """``<이름>.<n>`` 중 n 이 슬롯 수 이상인 것 — 첫 줄까지만 읽는다."""
        prefix = self._path.name + "."
        found: List[SlotReading] = []
        with os.scandir(self._path.parent) as entries:
            for entry in entries:
                suffix = entry.name[len(prefix):] if entry.name.startswith(prefix) else ""
                if (
                    suffix.isdigit() and int(suffix) >= self._limits.slot_count
                    and entry.is_file()
                ):
                    found.append(read_slot(int(suffix), Path(entry.path)))
        return found

    def _next_slot(
        self,
        slots: Tuple[SlotReading, ...],
        current: Optional[SlotReading],
    ) -> Optional[SlotReading]:
        """현재 + 1 부터 한 바퀴 — 옮기지 못한 옛 형식 슬롯은 건너뛴다(규율 4)."""
        count = len(slots)
        start = 0 if current is None else (current.index + 1) % count
        for step in range(count):
            slot = slots[(start + step) % count]
            if slot.unrecognised:
                logger.error(
                    "log slot passed over — %s holds %s bytes without a block "
                    "header (a legacy rename-rotation file or a damaged block) and "
                    "could not be moved into a backup directory; it is neither "
                    "written nor emptied, and the next new block retries the move",
                    slot.path, slot.size,
                )
                continue
            return slot
        return None

    def _current_after_failure(self) -> Optional[SlotReading]:
        try:
            return self.current_block()
        except OSError as unreadable:
            logger.error("log slots unreadable after a failed new block — %s (%s)",
                         self._path, unreadable)
            return None

    def _failed(self, what: str, error: Optional[OSError]) -> str:
        cause = "" if error is None else f": {type(error).__name__}: {error}"
        reason = (
            f"{what} — {self._path}{cause}; appends continue into the current "
            "block, which is no longer bounded until a new block opens"
        )
        logger.error("%s", reason)
        return reason


def _write_all(descriptor: int, payload: bytes) -> None:
    """한 번의 쓰기로 낸다 — 짧은 쓰기면 남은 바이트를 이어 쓴다(줄이 잘리지 않게)."""
    view = memoryview(payload)
    while view:
        count = os.write(descriptor, view)
        view = view[count:]


__all__ = [
    "HEADER_DATE",
    "HEADER_MARK",
    "HEADER_READ_BYTES",
    "HEADER_STARTED_AT",
    "HEADER_VERSION",
    "LOCK_SUFFIX",
    "ROTATION_LOCK_SECONDS",
    "SlotBlockLog",
    "SlotReading",
    "latest_block",
    "local_now",
    "read_slot",
]
