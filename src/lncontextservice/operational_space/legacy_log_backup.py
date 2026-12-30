"""legacy_log_backup — 옛 형식 로그 파일의 **백업 디렉터리**: 옮기기와 찾기.

슬롯 블록 회전(:mod:`~lncontextservice.operational_space.slot_block_log`) 이전의 이름 바꾸기
회전은 ``<이름>`` 과 ``<이름>.1`` … ``.3`` 을 남겼다. 슬롯 블록 로그는 새 블록을 열 때
그 옛 형식 파일을 같은 폴더의 백업 디렉터리 ``<이름>.legacy-<YYYYMMDD-HHMMSS>/`` 로
옮긴다 — 파일 이름은 그대로다. 이 모듈은 그 두 동작만 진다:

- :func:`move_into_backup` — 파일 목록을 새 백업 디렉터리로 **이름 바꾸기**로 옮긴다.
  같은 디렉터리 트리 안의 이름 바꾸기라 같은 파일 시스템이고, 내용은 복사되지 않는다
  (잃을 자리가 없다). 디렉터리 이름이 겹치면 ``-2``·``-3`` … 을 붙여 새 이름을 고른다.
  한 파일의 실패(Windows 에서 남이 연 파일 등)는 error 로그로 뜨고 그 파일은 제자리에
  남는다 — 다음 새 블록이 다시 옮긴다. 옮긴 파일마다 warning 로그가 한 줄 선다.
  옮긴 것이 하나도 없으면 방금 이 함수가 만든 **빈** 디렉터리만 되돌린다(``rmdir`` 은
  비어 있지 않으면 실패하므로 자료를 지울 수 없다) — 새 블록마다 빈 백업이 쌓이지 않게.
- :func:`backups_of` · :func:`backups_in` — 폴더의 백업 디렉터리와 그 바이트 수.
  ``listdir`` 과 안쪽 파일의 ``stat`` 뿐이고 내용은 읽지 않는다. 진단(회수 가능량)과
  세션 첫머리의 고지 줄이 이것을 부른다 — 고지는 저장된 상태가 아니라 디렉터리의
  **존재**에서 계산되므로, 사람이 디렉터리를 지우면 고지도 사라진다.

★**아무것도 지우지 않는다**: 백업의 삭제는 사람의 일이다.

★**시계는 부르는 쪽의 것이다**: 디렉터리 이름의 시각은 로그의 시계(로컬 시각)다.
이 모듈은 설정도 생산자도 모른다 — 의존은 slot_block_log·진단·공급 → 이 모듈 한 방향이다.
"""

from __future__ import annotations

import errno
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

BACKUP_INFIX = ".legacy-"
TIMESTAMP_FORMAT = "%Y%m%d-%H%M%S"
# 같은 초에 같은 로그의 백업이 둘 서는 일은 드물다 — 이 수를 넘기면 이상 상태로 본다.
COLLISION_LIMIT = 1000

_BACKUP_NAME = re.compile(r"^(?P<log>.+)\.legacy-\d{8}-\d{6}(?:-\d+)?$")

Rename = Callable[[Path, Path], None]


@dataclass(frozen=True)
class LegacyLogBackup:
    """백업 디렉터리 하나 — 자리 · 어느 로그의 것인가 · 안쪽 파일의 바이트와 수."""

    path: Path
    log_name: str
    size_bytes: int
    file_count: int

    def name(self) -> str:
        return self.path.name

    def as_dict(self) -> Dict[str, object]:
        return {
            "directory": str(self.path),
            "log": self.log_name,
            "size_bytes": self.size_bytes,
            "file_count": self.file_count,
        }


@dataclass(frozen=True)
class LegacyMove:
    """옮기기 한 판의 결과 — 백업 자리(아무것도 못 옮겼으면 ``None``) · 옮긴 것 · 남은 것과 사유."""

    backup: Optional[Path]
    moved: Tuple[Path, ...]
    left: Tuple[Tuple[Path, str], ...]


def backup_directory_name(log_name: str, now: datetime) -> str:
    """``<이름>.legacy-<YYYYMMDD-HHMMSS>`` — *now* 의 로컬 시각 그대로."""
    return f"{log_name}{BACKUP_INFIX}{now.strftime(TIMESTAMP_FORMAT)}"


def move_into_backup(
    directory: Path,
    log_name: str,
    files: Sequence[Path],
    now: datetime,
    rename: Rename = os.rename,
) -> LegacyMove:
    """*files* 를 *directory* 안의 새 백업 디렉터리로 옮긴다 — 실패는 로그로, 파일은 제자리.

    *rename* 은 이름 바꾸기의 seam 이다(기본값 :func:`os.rename`). 이 함수는 올리지
    않는다 — 새 블록을 여는 자리가 옮기기의 실패로 멈추면 안 되기 때문이다(실패한
    파일은 슬롯 블록 로그의 «건너뛰기» 규칙이 그대로 받는다).
    """
    if not files:
        return LegacyMove(None, (), ())
    try:
        backup = _fresh_directory(directory, backup_directory_name(log_name, now))
    except OSError as unmade:
        reason = f"the backup directory could not be made: {type(unmade).__name__}: {unmade}"
        for path in files:
            _left_loudly(path, reason)
        return LegacyMove(None, (), tuple((path, reason) for path in files))
    moved: List[Path] = []
    left: List[Tuple[Path, str]] = []
    for path in files:
        target = backup / path.name
        try:
            if os.path.lexists(target):
                raise FileExistsError(errno.EEXIST, "the backup already holds this name", str(target))
            rename(path, target)
        except OSError as unmoved:
            reason = f"{type(unmoved).__name__}: {unmoved}"
            _left_loudly(path, reason)
            left.append((path, reason))
            continue
        logger.warning("legacy log file moved — %s → %s", path, target)
        moved.append(path)
    if not moved:
        _undo_empty(backup)
        return LegacyMove(None, (), tuple(left))
    logger.debug(
        "legacy log backup made — %s (%d moved, %d left in place)",
        backup, len(moved), len(left),
    )
    return LegacyMove(backup, tuple(moved), tuple(left))


def _fresh_directory(directory: Path, name: str) -> Path:
    """겹치지 않는 새 디렉터리 — 겹치면 ``-2``·``-3`` … 을 붙인다."""
    for attempt in range(1, COLLISION_LIMIT + 1):
        candidate = directory / (name if attempt == 1 else f"{name}-{attempt}")
        try:
            os.mkdir(candidate)
        except FileExistsError:
            continue
        return candidate
    raise FileExistsError(
        errno.EEXIST,
        f"{COLLISION_LIMIT} backup directory names are already taken",
        str(directory / name),
    )


def _left_loudly(path: Path, reason: str) -> None:
    logger.error(
        "legacy log file left in place — %s could not be moved into a backup "
        "directory (%s); it stays passed over and the next new block retries",
        path, reason,
    )


def _undo_empty(backup: Path) -> None:
    """방금 만든 빈 디렉터리만 되돌린다 — ``rmdir`` 은 비어 있지 않으면 실패한다."""
    try:
        os.rmdir(backup)
    except OSError as kept:
        logger.error(
            "an empty legacy log backup directory could not be removed — %s (%s)",
            backup, kept,
        )
        return
    logger.debug("legacy log backup not made — nothing could be moved (%s)", backup)


# ---------------------------------------------------------------------- 찾기


def backups_of(directory: Path, log_name: Optional[str] = None) -> Tuple[LegacyLogBackup, ...]:
    """*directory* 의 백업 디렉터리 — *log_name* 을 주면 그 로그의 것만, 이름 순.

    폴더가 없으면 빈 답이다. 폴더나 백업을 읽지 못하면 ``OSError`` 를 올린다 —
    모르는 크기를 0 으로 접지 않는다.
    """
    if not directory.is_dir():
        return ()
    found: List[LegacyLogBackup] = []
    with os.scandir(directory) as entries:
        for entry in entries:
            matched = _BACKUP_NAME.match(entry.name)
            if matched is None or not entry.is_dir(follow_symlinks=False):
                continue
            if log_name is not None and matched.group("log") != log_name:
                continue
            size, count = _measured(Path(entry.path))
            found.append(LegacyLogBackup(Path(entry.path), matched.group("log"), size, count))
    return tuple(sorted(found, key=lambda one: one.path.name))


def backups_in(directories: Iterable[Path]) -> Tuple[LegacyLogBackup, ...]:
    """폴더 여럿의 백업 디렉터리 — 준 폴더의 차례대로."""
    found: List[LegacyLogBackup] = []
    for directory in directories:
        found.extend(backups_of(directory))
    return tuple(found)


def _measured(directory: Path) -> Tuple[int, int]:
    size = 0
    count = 0
    with os.scandir(directory) as entries:
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                inner_size, inner_count = _measured(Path(entry.path))
                size += inner_size
                count += inner_count
            else:
                size += entry.stat(follow_symlinks=False).st_size
                count += 1
    return size, count


__all__ = [
    "BACKUP_INFIX",
    "COLLISION_LIMIT",
    "LegacyLogBackup",
    "LegacyMove",
    "TIMESTAMP_FORMAT",
    "backup_directory_name",
    "backups_in",
    "backups_of",
    "move_into_backup",
]
