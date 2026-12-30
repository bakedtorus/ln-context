"""wsl_link_path — Windows 에서 WSL 이 만든 심링크의 **기록된 대상**을 읽어 따라간다.

★WSL 의 심링크는 대상 경로를 내용으로 기록한 파일이다. NTFS 위에서는 그 기록이 LX symlink reparse
버퍼(MS-FSCC, tag ``0xA000001D``, Version 2, Target 은 UTF-8 경로)에 들어 있고, Windows 커널은 그것을
해석하지 않는다 — 그래서 ``Path.resolve`` 도 그 이름에서 멈춘다. 이 모듈이 그 기록을 스스로 읽어
Windows 경로로 옮기고, 남은 이름을 그 뒤에 붙여 다시 걷는다. 경로의 **중간 이름**이 링크여도 같다.

★기록 읽기는 두 갈래다(설계 측정): 로컬 볼륨은 ``FSCTL_GET_REPARSE_POINT`` 가
답하고, ``\\\\wsl.localhost``·``\\\\wsl$`` 리디렉터는 그 FSCTL 을 받지 않아(WinError 1) 배포판에게
``readlink`` 로 묻는다.

★따라가지 못하면 받은 경로를 그대로 돌려주고 ERROR 줄에 그 이름과 사유를 남긴다 — 그 뒤 부르는 쪽의
:func:`~lncontext.store.unfollowable_entry.read_entry` 가 판독 불가로 멈춘다.
Windows 가 아닌 플랫폼에서는 아무것도 하지 않는다: POSIX 의 링크는 운영체제가 따라간다.

★이 모듈은 표준 라이브러리만 import 하고, 부르는 쪽(발견·자격 판정·훅 자리·접속 설정)에서만 불린다.

**Not followed by decision**: two places stay as they are. A link on a local volume (NTFS, under
``/mnt/<letter>`` inside WSL) that records an absolute path outside ``/mnt`` names no distribution, so it is not
followed and the caller stops on it as unreadable. A distribution whose ``wsl.conf`` mounts the drives somewhere other
than ``/mnt`` records them as, say, ``/c/…``; that is not moved to ``C:`` — on a local volume it stops the same way,
and under ``\\\\wsl.localhost\\<distribution>`` it is moved inside the share, where discovery refuses a local store on
WSL's file system (``store_on_wsl_file_system``).
"""

from __future__ import annotations

import logging
import ntpath
import os
import re
import struct
import subprocess
import sys
from pathlib import PurePath
from typing import Optional, Tuple, TypeVar

logger = logging.getLogger(__name__)

# WSL 이 만든 심링크의 reparse tag — Windows 는 이것을 따라가지 않는다.
IO_REPARSE_TAG_LX_SYMLINK = 0xA000001D
# MS-FSCC 가 정한 LX 버퍼의 판 — Target 의 꼴을 정한다.
LX_SYMLINK_BUFFER_VERSION = 2
FSCTL_GET_REPARSE_POINT = 0x000900A8
# 이만큼 따라가고도 끝나지 않으면 순환으로 읽는다.
MAX_FOLLOWED_LINKS = 40
# 배포판에게 묻는 한 번의 시한 — 훅 경로에 선다.
WSL_READLINK_TIMEOUT_SECONDS = 10.0

# 이 플랫폼이 WSL 링크를 스스로 따라가야 하는가 — 시험이 대역으로 바꾼다.
_FOLLOWS = sys.platform == "win32"

_MNT_DRIVE = re.compile(r"^/mnt/([a-zA-Z])(?:/(.*))?$")
_WSL_SHARE = re.compile(r"^\\\\(?:wsl\.localhost|wsl\$)\\([^\\]+)(\\.*)?$", re.IGNORECASE)
_WSL_SHARE_ROOT = re.compile(r"^(\\\\(?:wsl\.localhost|wsl\$)\\[^\\]+)", re.IGNORECASE)

PathT = TypeVar("PathT", bound=PurePath)


class LinkNotFollowed(Exception):
    """기록을 읽거나 옮기지 못했다 — 문면이 사유다."""


def follow_wsl_links(path: PathT) -> PathT:
    """*path* 의 이름마다 WSL 링크를 따라간 경로 — 따라갈 것이 없거나 Windows 가 아니면 *path* 그대로."""
    if not _FOLLOWS:
        return path
    text = str(path)
    followed = 0
    while True:
        try:
            moved = _first_link_moved(text)
        except LinkNotFollowed as why:
            logger.error("WSL link not followed — %s; the path stays %s", why, path)
            return path
        if moved is None:
            return path if followed == 0 else type(path)(text)
        followed += 1
        if followed > MAX_FOLLOWED_LINKS:
            logger.error(
                "WSL link not followed — more than %d links from %s (a cycle); the path stays %s",
                MAX_FOLLOWED_LINKS, path, path,
            )
            return path
        text = moved


def parse_lx_symlink_buffer(data: bytes) -> str:
    """REPARSE_DATA_BUFFER 하나에서 LX symlink 의 Target — 다른 태그나 판이면 LinkNotFollowed."""
    if len(data) < 12:
        raise LinkNotFollowed(f"the reparse buffer is {len(data)} bytes, shorter than an LX symlink header")
    tag, length, _reserved, version = struct.unpack_from("<IHHI", data, 0)
    if tag != IO_REPARSE_TAG_LX_SYMLINK:
        raise LinkNotFollowed(f"the reparse tag is 0x{tag:08x}, not an LX symlink")
    if version != LX_SYMLINK_BUFFER_VERSION:
        raise LinkNotFollowed(f"the LX symlink buffer is version {version}, not {LX_SYMLINK_BUFFER_VERSION}")
    try:
        return data[12:8 + length].decode("utf-8")
    except UnicodeDecodeError as undecodable:
        raise LinkNotFollowed(f"the recorded target is not UTF-8 — {undecodable}") from undecodable


def wsl_share_of(path: str) -> Optional[Tuple[str, str]]:
    """``\\\\wsl.localhost\\<배포판>\\x`` 꼴이면 (배포판, 리눅스 이름 ``/x``), 아니면 None."""
    share = _WSL_SHARE.match(path)
    if share is None:
        return None
    return share.group(1), (share.group(2) or "\\").replace("\\", "/")


def windows_path_of(target: str, link: str, distro: Optional[str]) -> str:
    """*link* (Windows 경로)가 기록한 리눅스 대상의 Windows 이름.

    상대 대상은 링크의 디렉터리 기준, ``/mnt/<문자>`` 는 그 드라이브, 그 밖의 절대 대상은 링크가 놓인
    공유의 접두(``\\\\wsl.localhost\\<배포판>`` 이든 ``\\\\wsl$\\<배포판>`` 이든 그대로) 아래다 — 한 저장소가
    열린 길에 따라 두 문자열로 갈리지 않게 한다. 배포판을 모르면 옮기지 못한다.
    """
    if not target.startswith("/"):
        return ntpath.normpath(ntpath.join(ntpath.dirname(link), target.replace("/", "\\")))
    drive = _MNT_DRIVE.match(target)
    if drive is not None:
        return ntpath.normpath(f"{drive.group(1).upper()}:\\" + (drive.group(2) or "").replace("/", "\\"))
    if not distro:
        raise LinkNotFollowed(
            f"{link} records {target}, a path inside a WSL distribution, and the link does not say which one"
        )
    share = _WSL_SHARE_ROOT.match(link)
    root = share.group(1) if share is not None else f"\\\\wsl.localhost\\{distro}"
    return root + ntpath.normpath(target.replace("/", "\\"))


# ------------------------------------------------------------------ 걷기


def _first_link_moved(text: str) -> Optional[str]:
    """*text* 를 앞에서부터 걸어 처음 만난 WSL 링크를 옮긴 경로 — 링크가 없으면 None."""
    anchor, rest = ntpath.splitdrive(text)
    names = [name for name in rest.split("\\") if name]
    current = anchor + "\\" if anchor else ("\\" if rest.startswith("\\") else "")
    for index, name in enumerate(names):
        candidate = ntpath.join(current, name) if current else name
        tag = _reparse_tag(candidate)
        if tag is None:
            return None  # 없는 이름 — 그 아래는 아직 만들어지지 않은 자리다
        if tag == IO_REPARSE_TAG_LX_SYMLINK:
            share = wsl_share_of(candidate)
            target = _read_record(candidate)
            moved = windows_path_of(target, candidate, share[0] if share else None)
            if _reparse_tag(moved) is None:
                raise LinkNotFollowed(f"{candidate} records {target}, and {moved} does not exist")
            logger.info("WSL link followed: %s -> %s", candidate, moved)
            return ntpath.join(moved, *names[index + 1:]) if index + 1 < len(names) else moved
        current = candidate
    return None


def _reparse_tag(path: str) -> Optional[int]:
    """이름의 reparse tag(없으면 0) — 이름이 없으면 None. 읽기 실패는 LinkNotFollowed."""
    try:
        return int(getattr(os.lstat(path), "st_reparse_tag", 0))
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as unreadable:
        raise LinkNotFollowed(f"{path} could not be read — {unreadable}") from unreadable


def _read_record(link: str) -> str:
    """링크가 기록한 대상 — 리디렉터 아래는 배포판에게, 로컬 볼륨은 reparse 버퍼에게 묻는다."""
    share = wsl_share_of(link)
    if share is not None:
        return _read_record_through_wsl(link, *share)
    return parse_lx_symlink_buffer(_reparse_buffer(link))


def _read_record_through_wsl(link: str, distro: str, linux_path: str) -> str:
    try:
        done = subprocess.run(
            ["wsl.exe", "-d", distro, "--", "readlink", "-n", linux_path],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=WSL_READLINK_TIMEOUT_SECONDS,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
        )
    except (OSError, subprocess.SubprocessError) as failed:
        raise LinkNotFollowed(f"wsl.exe could not read {link} — {failed}") from failed
    if done.returncode != 0:
        said = done.stderr.decode("utf-8", "replace").strip()
        raise LinkNotFollowed(f"wsl.exe readlink {linux_path} in {distro} exited {done.returncode}: {said}")
    try:
        return done.stdout.decode("utf-8")
    except UnicodeDecodeError as undecodable:
        raise LinkNotFollowed(f"wsl.exe answered a target for {link} that is not UTF-8") from undecodable


def _reparse_buffer(link: str) -> bytes:
    """FSCTL_GET_REPARSE_POINT 의 답 — 링크 자신을 연다(따라가지 않는다)."""
    if sys.platform == "win32":  # kernel32 is win32's; the environment gate reads this branch
        import ctypes
        import ctypes.wintypes as wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined]
        create = kernel32.CreateFileW
        create.restype = ctypes.c_void_p
        create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                           wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p)
        control = kernel32.DeviceIoControl
        control.restype = wintypes.BOOL
        control.argtypes = (ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                            ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p)
        close = kernel32.CloseHandle
        close.argtypes = (ctypes.c_void_p,)
        # 접근 0, 읽기·쓰기·삭제 공유, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT|FILE_FLAG_BACKUP_SEMANTICS
        handle = create(link, 0, 7, None, 3, 0x00200000 | 0x02000000, None)
        if handle in (None, ctypes.c_void_p(-1).value):
            code = ctypes.get_last_error()  # type: ignore[attr-defined]
            raise LinkNotFollowed(f"{link} could not be opened — WinError {code}: {ctypes.FormatError(code)}")  # type: ignore[attr-defined]
        try:
            buffer = ctypes.create_string_buffer(16 * 1024)
            returned = wintypes.DWORD()
            if not control(handle, FSCTL_GET_REPARSE_POINT, None, 0, buffer, len(buffer),
                           ctypes.byref(returned), None):
                code = ctypes.get_last_error()  # type: ignore[attr-defined]
                raise LinkNotFollowed(
                    f"the reparse buffer of {link} could not be read — WinError {code}: "
                    f"{ctypes.FormatError(code)}"  # type: ignore[attr-defined]
                )
            return buffer.raw[:returned.value]
        finally:
            close(handle)
    raise LinkNotFollowed("reparse buffers are read on Windows only")


__all__ = [
    "FSCTL_GET_REPARSE_POINT",
    "IO_REPARSE_TAG_LX_SYMLINK",
    "LX_SYMLINK_BUFFER_VERSION",
    "LinkNotFollowed",
    "MAX_FOLLOWED_LINKS",
    "WSL_READLINK_TIMEOUT_SECONDS",
    "follow_wsl_links",
    "parse_lx_symlink_buffer",
    "windows_path_of",
    "wsl_share_of",
]
