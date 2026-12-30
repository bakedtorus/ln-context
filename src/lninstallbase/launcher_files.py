"""launcher_files — how every module installer writes a launcher it owns and checks it on PATH.

The module installers write their launchers into one place by one set of rules, so the rules stand here once:

* 자리 = 이 인터프리터의 스크립트 디렉터리(``sysconfig.get_path("scripts")``) — 그 파이썬을 쓰는 셸이라면 이미
  PATH 에 있는 자리다(:func:`default_launcher_directory`).
* 파일 전체가 우리 것이다: 우리 표식이 있으면 같을 때 무동작, 낡았으면 백업 뒤 갈아 쓰고, 표식 없는 같은 이름의
  파일은 **덮지 않고** 실패로 말한다(:func:`write_owned_file`).
* 세운 뒤 PATH 에서 실제로 잡히는지 본다. Windows 는 사용자 PATH 를 채우고, POSIX 는 경고로만
  말한다(:func:`reported_on_path`).
* pip 이 같은 이름의 진입점을 이미 세웠으면(정규·editable 설치) 쓰지 않는다(:func:`pip_entry_point`).

Module boundary: lnportableio and this package only.
"""

from __future__ import annotations

import dataclasses
import importlib.metadata
import logging
import os
import shutil
import stat
import sys
import sysconfig
from importlib.machinery import ModuleSpec
from pathlib import Path
from typing import Callable, Iterable, Optional

from lninstallbase.install_outcome import InstallOutcome
from lninstallbase.launcher_intent import LauncherIntent, recognised_ownership_marks
from lninstallbase.locations import PROJECT_NAME
from lnportableio.file_lock import IS_WINDOWS
from lnportableio.preserved_text import write_exact
from lnportableio.text_file import read_text

logger = logging.getLogger(__name__)

# pip 이 Windows 에 세우는 진입점 실행기의 이름 — 설치본 꼴의 PATH 확인이 기대하는 자리.
_PIP_WINDOWS_ENTRY_SUFFIX = ".exe"

# 사용자 PATH 에 디렉터리를 덧붙이는 손 — 돌려주는 것은 결과 한 문장. ``None`` 이면
# 그 플랫폼에서는 자동으로 고치지 않는다(POSIX).
PathRegistrar = Callable[[Path], str]

# 이 인터프리터의 import 탐색 — 모듈 이름 → 찾은 spec 또는 ``None``. 시험이 «없다»를 준다.
SpecFinder = Callable[[str], Optional[ModuleSpec]]

# 이 인터프리터의 배포 metadata — 배포 이름 → 그 이름의 배포 전부(sys.path 순서, 없으면 빈 열).
DistributionsLookup = Callable[[str], Iterable[importlib.metadata.Distribution]]


def default_launcher_directory() -> Path:
    """이 인터프리터의 스크립트 디렉터리 — 값은 파이썬이 안다, 사람이 아니다."""
    return Path(sysconfig.get_path("scripts"))


def launcher_file(directory: Path, intent: LauncherIntent, name: str) -> Path:
    """이 플랫폼의 launcher *name* 자리 — sh 는 이름 그대로, Windows 는 ``.cmd``."""
    return directory / (f"{name}.cmd" if intent.windows_flag else name)


def distributions_named(name: str) -> Iterable[importlib.metadata.Distribution]:
    """sys.path 순서로 이름이 ``name`` 인 배포 전부 — 첫 하나가 아니다."""
    return importlib.metadata.distributions(name=name)


def pip_entry_point(
    directory: Path, intent: LauncherIntent, distributions_lookup: DistributionsLookup, name: str,
) -> Optional[Path]:
    """스크립트 디렉터리의 ``name`` 이 pip 의 진입점이면 그 자리, 아니면 ``None``.

    파일이 있고, 이름이 lncontext 인 배포 **가운데 하나라도** console_scripts 에 그 이름을
    답하며 그 RECORD 의 한 줄이 locate_file·resolve 뒤 그 파일이면 pip 의 것이다
    (editable 설치도 RECORD 에 진입점을 적는다). 첫 배포만 보면 PYTHONPATH 의 src 에
    남은 egg-info(RECORD 없음)가 venv 의 dist-info 보다 먼저 답해 pip 의 것을 남의
    것으로 읽는다. metadata 만 보이고 파일이 없으면 PATH 에 설 명령이 없으므로 pip 의
    것이 아니다. 어느 배포의 어느 줄이 맞았는지는 debug 로그에 남긴다.
    """
    candidate = directory / (name + _PIP_WINDOWS_ENTRY_SUFFIX if intent.windows_flag else name)
    if not candidate.is_file():
        return None
    wanted = candidate.resolve()
    for distribution in distributions_lookup(PROJECT_NAME):
        # 배포의 이름표는 metadata 자리(…egg-info·…dist-info)다 — 공개 API 에 그 자리가 없어
        # PathDistribution 의 _path 를 읽고, 없는 꼴이면 locate_file 의 뿌리로 대신한다.
        where = getattr(distribution, "_path", None) or distribution.locate_file("")
        if not any(
            entry.group == "console_scripts" and entry.name == name
            for entry in distribution.entry_points
        ):
            logger.debug("%s entry point: the %s distribution at %s declares no console script %s",
                         name, PROJECT_NAME, where, name)
            continue
        for recorded in distribution.files or ():
            if Path(str(distribution.locate_file(recorded))).resolve() == wanted:
                logger.debug("%s entry point: %s is pip's — the %s distribution at %s records it as %s",
                             name, candidate, PROJECT_NAME, where, recorded)
                return candidate
        logger.debug("%s entry point: the %s distribution at %s does not record %s",
                     name, PROJECT_NAME, where, candidate)
    return None


def command_path_advice(name: str) -> Callable[[Path], str]:
    """The action line for a command *name* a terminal does not find through PATH."""
    def advice(path: Path) -> str:
        return (
            f"a terminal finds {name} through PATH, so add "
            f"{path.parent} to PATH (or open the terminal from a shell where "
            f"{os.fspath(path.parent)} is on it)"
        )
    return advice


def default_registrar(
    path_registrar: Optional[PathRegistrar], intent: LauncherIntent,
) -> Optional[PathRegistrar]:
    """*path_registrar*, or on real Windows the user PATH registry hand when none is given."""
    if path_registrar is None and intent.windows_flag and IS_WINDOWS:
        # 실 Windows 에서만 — 플래그만 Windows 인 시험이 winreg 를 부르지 않게.
        return windows_user_path_registrar
    return path_registrar


def write_owned_file(
    where: str, path: Path, body: str, mark: str, intent: LauncherIntent, stamp: str,
    *, unchanged_why: str, foreign_why: str, foreign_action: str,
) -> InstallOutcome:
    """우리 표식이 있는 파일만 갈아 쓴다 — 같으면 무동작, 낡았으면 백업 뒤, 남의 것은 안 덮는다."""
    detail: list[str] = []
    if path.exists():
        current = read_text(path)
        if current == body.replace("\r\n", "\n"):
            return InstallOutcome.unchanged(where, unchanged_why)
        # The em-dash mark of an earlier version is ours too.
        if not any(known in current for known in recognised_ownership_marks(mark)):
            return InstallOutcome.failure(
                where, foreign_why,
                cause=f"{path} does not carry this installer's mark ({mark})",
                action=foreign_action,
            )
        backup = path.with_name(f"{path.name}.ln-context-backup-{stamp}")
        if backup.exists():
            return InstallOutcome.failure(
                where, f"the backup slot is already taken — {backup}",
                cause=f"{backup} exists from an earlier run within the same second",
                action="run the global installer again — the next run takes a new backup name",
            )
        with backup.open("xb") as sink:
            sink.write(path.read_bytes())
        detail.append(f"backup {backup}")
    path.parent.mkdir(parents=True, exist_ok=True)
    write_exact(path, body)
    if not intent.windows_flag:
        mode = path.stat().st_mode
        path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return InstallOutcome.wrote(
        where, f"{path} runs {intent.locations.interpreter}", tuple(detail),
    )


def reported_on_path(
    outcome: InstallOutcome, path: Path, path_registrar: Optional[PathRegistrar],
    command: str, advice: str, subject: str = "launcher",
) -> InstallOutcome:
    """세운 자리가 PATH 에서 실제로 잡히는지를 결과에 싣는다 — 안 잡히면 고치거나 크게."""
    found = shutil.which(command)
    if found and Path(found).resolve() == path.resolve():
        return outcome
    reachable = f"on PATH as {found}" if found else "not on PATH"
    if path_registrar is not None and not found:
        try:
            line = path_registrar(path.parent)
        except OSError as blocked:
            return outcome.with_warning(
                f"could not add {path.parent} to the user PATH",
                cause=f"the user PATH registry value could not be changed — {type(blocked).__name__}: {blocked}",
                action=f"add {path.parent} to the user PATH by hand, then start the agent from a new terminal",
            )
        return _with_detail(outcome, line)
    return outcome.with_warning(
        f"{command} is {reachable} in this shell, but the {subject} stands in {path.parent}",
        cause="this shell's PATH " + (f"finds {found} first" if found else f"does not hold {path.parent}"),
        action=advice,
    )


def _with_detail(outcome: InstallOutcome, line: str) -> InstallOutcome:
    return dataclasses.replace(outcome, detail=(*outcome.detail, line))


def windows_user_path_registrar(directory: Path) -> str:
    """HKCU\\Environment 의 Path 에 디렉터리를 덧붙인다 — 이미 있으면 그대로.

    사용자 PATH 는 그 사용자의 것이라 시스템 PATH 를 건드리지 않고, 값은 뒤에
    덧붙여 앞선 항목의 우선순위를 바꾸지 않는다. 새로 뜨는 셸부터 유효하다.
    """
    if sys.platform != "win32":
        # winreg 는 Windows 에만 있다 — 다른 플랫폼에서는 그 import 와 같은 오류로 멈춘다.
        raise ModuleNotFoundError(
            f"No module named 'winreg' — the user PATH registrar runs only on Windows "
            f"(this is {sys.platform})",
            name="winreg",
        )
    import winreg

    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER, "Environment", 0,
        winreg.KEY_READ | winreg.KEY_WRITE,
    ) as key:
        try:
            current, kind = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            current, kind = "", winreg.REG_EXPAND_SZ
        entries = [entry for entry in str(current).split(os.pathsep) if entry]
        wanted = os.fspath(directory)
        if any(entry.rstrip("\\").lower() == wanted.rstrip("\\").lower() for entry in entries):
            return (
                f"{wanted} is already on the user PATH but not on this "
                "process's — start Claude Code from a new terminal"
            )
        winreg.SetValueEx(key, "Path", 0, kind, os.pathsep.join([*entries, wanted]))
    _broadcast_environment_change()
    return (
        f"added {wanted} to the user PATH (registry) — it takes effect in "
        "shells started from now on: start Claude Code from a new terminal"
    )


def _broadcast_environment_change() -> None:
    """탐색기·시작 메뉴에 «환경이 바뀌었다»를 알린다 — 안 알리면 로그오프까지 옛 PATH.

    레지스트리만 고치면 새 콘솔은 읽지만 탐색기가 띄우는 앱은 제 사본을 쓴다.
    ``setx`` 가 하는 것과 같은 WM_SETTINGCHANGE 방송이고, 실패는 삼킨다 — 방송이
    안 돼도 새 터미널에서는 유효하며 결과 문면이 그 길을 이미 말한다.
    """
    import ctypes

    HWND_BROADCAST = 0xFFFF
    WM_SETTINGCHANGE = 0x001A
    SMTO_ABORTIFHUNG = 0x0002
    try:
        ctypes.windll.user32.SendMessageTimeoutW(  # type: ignore[attr-defined]
            HWND_BROADCAST, WM_SETTINGCHANGE, 0, "Environment",
            SMTO_ABORTIFHUNG, 5000, ctypes.byref(ctypes.c_ulong()),
        )
    except (AttributeError, OSError):
        pass


__all__ = [
    "DistributionsLookup",
    "PathRegistrar",
    "SpecFinder",
    "command_path_advice",
    "default_launcher_directory",
    "default_registrar",
    "distributions_named",
    "launcher_file",
    "pip_entry_point",
    "reported_on_path",
    "windows_user_path_registrar",
    "write_owned_file",
]
