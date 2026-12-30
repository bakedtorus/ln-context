"""unfollowable_entry — 이름은 있으나 **따라갈 수 없는** 항목을 링크 종류에 기대지 않고 읽는다.

★발단은 Windows 가 WSL 이 만든 링크를 만나는 자리다. 그 링크는
Windows 에서 LX reparse(``0xA000001D``)를 단 **보통 파일**로 보여 ``is_symlink`` 가
거짓이고, 따라가면 NTFS 자리(``/mnt/c``)에서는 WinError 1920 이, ``\\\\wsl.localhost``
자리에서는 WinError 3 이 난다. pathlib 의 ``exists``·``is_dir`` 은 앞의 것을 올리고
뒤의 것을 삼켜 «없음»으로 만든다 — 한쪽은 날 예외, 다른 쪽은 조용한 부재다.

★그래서 «이름이 있는가»와 «따라갈 수 있는가»를 따로 묻는다: ``lstat`` 이 서고
``stat`` 이 서지 않으면 그 이름은 따라갈 수 없는 항목이다. POSIX 의 깨진 심링크도
같은 꼴이라, 이 판정 하나가 두 플랫폼의 «깨진 링크»를 함께 받는다.

★기능 ⊥ 판정: 이 모듈은 경로 하나를 읽어 값 하나를 답할 뿐 멈출지
말지는 정하지 않는다. 멈춤은 부르는 쪽(자격 판정 · 발견 · 훅 자리)이 진다.
"""

from __future__ import annotations

import os
import stat
from dataclasses import dataclass
from pathlib import Path

from lncontext.store.wsl_link_path import IO_REPARSE_TAG_LX_SYMLINK

# 읽기의 결과 셋.
ENTRY_ABSENT = "absent"
ENTRY_FOLLOWABLE = "followable"
ENTRY_UNFOLLOWABLE = "unfollowable"


@dataclass(frozen=True)
class EntryReading:
    """이름 하나를 읽은 결과 — 종류와, 따라갈 수 없으면 그 사유 한 줄."""

    kind: str
    reason: str = ""

    def absent(self) -> bool:
        return self.kind == ENTRY_ABSENT

    def unfollowable(self) -> bool:
        return self.kind == ENTRY_UNFOLLOWABLE


def read_entry(path: Path) -> EntryReading:
    """*path* 를 따라가지 않고 읽은 뒤 따라가 본다 — 없음 · 따라갈 수 있음 · 따라갈 수 없음."""
    try:
        own = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return EntryReading(ENTRY_ABSENT)
    except OSError as unreadable:
        return EntryReading(
            ENTRY_UNFOLLOWABLE, f"the entry could not be read — {unreadable}"
        )
    try:
        os.stat(path)
    except OSError as broken:
        return EntryReading(ENTRY_UNFOLLOWABLE, _unfollowable_reason(own, broken))
    return EntryReading(ENTRY_FOLLOWABLE)


def _unfollowable_reason(own: os.stat_result, broken: OSError) -> str:
    """따라감이 실패한 이름의 사유 — 링크 종류를 아는 만큼 말한다."""
    if getattr(own, "st_reparse_tag", 0) == IO_REPARSE_TAG_LX_SYMLINK:
        return (
            f"a WSL symbolic link (reparse tag 0x{IO_REPARSE_TAG_LX_SYMLINK:08x}), "
            "which Windows does not follow"
        )
    if stat.S_ISLNK(own.st_mode):
        return "a symbolic link whose target is gone"
    return f"an entry that cannot be followed — {broken}"


__all__ = [
    "ENTRY_ABSENT",
    "ENTRY_FOLLOWABLE",
    "ENTRY_UNFOLLOWABLE",
    "EntryReading",
    "IO_REPARSE_TAG_LX_SYMLINK",
    "read_entry",
]
