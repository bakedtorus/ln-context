"""local_paths — 이 사용자의 **로컬** 캐시·실행 영역을 플랫폼이 고른다.

프로필 홈은 유사 환경끼리 **공유**해도 되는 설정의 자리이고, 실행 상태(잠금·PID·
소켓·기동 로그)와 바이트코드 캐시는 **이 실행 환경만의** 것이다 — 호스트와 VM,
컨테이너가 같은 프로필을 읽어도 각자의 실행 영역을 써야 잠금이 VM 경계를 넘어
거짓 소유를 만들지 않는다. 그래서 둘의 자리는 프로필 홈 아래가 아니라 OS 가 사용자
전용으로 두는 로컬 영역에서 나온다.

★**홈·프로필 경로만 보고 «비공유»라고 추정하지 않는다.** 여기서 고르는 자리는 그
OS 의 관례(XDG · macOS Library · Windows LOCALAPPDATA)이고, 그 관례가 공유
마운트에 걸린 배치는 사람이 명시 변수로 자리를 옮긴다 — 그 변수가 곧 «내가 공유
여부를 안다»는 진술이다.

★기능 ⊥ 판정: 이 모듈은 경로 둘을 답할 뿐 만들지도 잠그지도 않는다.
**프로세스 환경을 스스로 열지 않는다** — 환경은 경계
(:mod:`~lncontextservice.surface.server_environment`)가 한 번 읽어 인자로 흘려보낸다.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

# 자리를 옮기는 명시 변수 둘 — 실행 영역은 최종 경로 그대로이고, 캐시 뿌리는 그
# 아래에 pycache·(기본) runtime 이 선다.
ENV_RUNTIME_HOME = "LN_CONTEXT_RUNTIME_HOME"
ENV_CACHE_HOME = "LN_CONTEXT_CACHE_HOME"

# This edition's own directory: its caches, locks and sockets never meet another ln-context edition's.
PRODUCT_DIRECTORY_NAME = "ln-context-oss"
RUNTIME_DIRECTORY_NAME = "runtime"
BYTECODE_CACHE_DIRECTORY_NAME = "pycache"

PLATFORM_WINDOWS = "win32"
PLATFORM_MACOS = "darwin"


def local_cache_base(
    environ: Mapping[str, str],
    home: Optional[Path] = None,
    platform: Optional[str] = None,
) -> Path:
    """이 사용자의 로컬 캐시 뿌리 — 그 아래에 pycache·(기본) runtime 이 선다.

    명시 ``LN_CONTEXT_CACHE_HOME`` 이 있으면 그 경로가 뿌리다. 없으면 Linux 는
    ``$XDG_CACHE_HOME`` (없으면 ``~/.cache``), macOS 는 ``~/Library/Caches``,
    Windows 는 ``%LOCALAPPDATA%`` (없으면 ``~/AppData/Local``) 아래 ``ln-context-oss/``.
    """
    source = environ
    explicit = source.get(ENV_CACHE_HOME, "").strip()
    if ENV_CACHE_HOME in source and not explicit:
        raise ValueError(
            f"{ENV_CACHE_HOME} is set but empty — either name the cache "
            "directory or remove the variable to keep the platform default."
        )
    if explicit:
        return Path(explicit)
    root = Path.home() if home is None else Path(home)
    system = sys.platform if platform is None else platform
    if system == PLATFORM_WINDOWS:
        local = source.get("LOCALAPPDATA", "").strip()
        base = Path(local) if local else root / "AppData" / "Local"
    elif system == PLATFORM_MACOS:
        base = root / "Library" / "Caches"
    else:
        xdg = source.get("XDG_CACHE_HOME", "").strip()
        base = Path(xdg) if xdg else root / ".cache"
    return base / PRODUCT_DIRECTORY_NAME


# 실행 영역이 «이 실행 환경만의 것»이라고 볼 수 있는 근거 셋 — 없으면 unassured.
ASSURED_EXPLICIT = "explicit " + ENV_RUNTIME_HOME
ASSURED_XDG_RUNTIME = "XDG_RUNTIME_DIR (per-login, OS-owned)"
ASSURED_PLATFORM_LOCAL = "platform-local user area (macOS Library/Caches, Windows LOCALAPPDATA)"
UNASSURED_SHARED_HOME = (
    "a Linux home-directory cache (~/.cache) — a home mounted into a VM or "
    "container would share it, so locks cannot be trusted there; "
    f"set {ENV_RUNTIME_HOME} to a directory local to this environment"
)


@dataclass(frozen=True)
class RuntimeArea:
    """실행 영역의 자리와 그 확신 — 왜 이 자리를 로컬로 믿는가(또는 못 믿는가)."""

    root: Path
    assured: bool
    reason: str


def runtime_area(
    environ: Mapping[str, str],
    home: Optional[Path] = None,
    platform: Optional[str] = None,
) -> RuntimeArea:
    """실행 영역 — 명시 변수가 있으면 그 경로 그대로, 없으면 플랫폼 관례.

    Linux 에서 ``$XDG_RUNTIME_DIR`` 이 서 있으면 그 아래를 쓴다 — 로그인 세션마다
    OS 가 비우는 사용자 전용 자리라 잠금의 뜻에 가장 가깝다. 그것도 없는 Linux 는
    ``~/.cache`` 아래로 물러서되 **unassured** 다: 홈이 VM·컨테이너에
    같이 마운트된 배치에서는 호스트와 그 안의 잠금이 한 파일이 된다. 홈 경로만
    보고 «비공유»라고 추정하지 않는다 — 그 배치의 로컬 자리는
    사람이 명시 변수로 준다.
    """
    source = environ
    explicit = source.get(ENV_RUNTIME_HOME, "").strip()
    if ENV_RUNTIME_HOME in source and not explicit:
        raise ValueError(
            f"{ENV_RUNTIME_HOME} is set but empty — either name the runtime "
            "directory or remove the variable to keep the platform default."
        )
    if explicit:
        return RuntimeArea(Path(explicit), True, ASSURED_EXPLICIT)
    system = sys.platform if platform is None else platform
    if system in (PLATFORM_WINDOWS, PLATFORM_MACOS):
        return RuntimeArea(
            local_cache_base(source, home, system) / RUNTIME_DIRECTORY_NAME,
            True, ASSURED_PLATFORM_LOCAL,
        )
    xdg_runtime = source.get("XDG_RUNTIME_DIR", "").strip()
    if xdg_runtime:
        return RuntimeArea(
            Path(xdg_runtime) / PRODUCT_DIRECTORY_NAME, True, ASSURED_XDG_RUNTIME
        )
    return RuntimeArea(
        local_cache_base(source, home, system) / RUNTIME_DIRECTORY_NAME,
        False, UNASSURED_SHARED_HOME,
    )


def default_runtime_home(
    environ: Mapping[str, str],
    home: Optional[Path] = None,
    platform: Optional[str] = None,
) -> Path:
    """실행 영역의 경로만 — 확신까지 필요한 자리는 :func:`runtime_area` 를 쓴다."""
    return runtime_area(environ, home, platform).root


def default_bytecode_cache_directory(
    environ: Mapping[str, str],
    home: Optional[Path] = None,
    platform: Optional[str] = None,
) -> Path:
    """바이트코드 캐시 — 명시 변수가 있으면 그 경로, 없으면 로컬 캐시 뿌리 아래.

    캐시는 프로필 홈과 무관한 로컬 자리다.
    """
    return local_cache_base(environ, home, platform) / BYTECODE_CACHE_DIRECTORY_NAME


__all__ = [
    "ASSURED_EXPLICIT",
    "ASSURED_PLATFORM_LOCAL",
    "ASSURED_XDG_RUNTIME",
    "BYTECODE_CACHE_DIRECTORY_NAME",
    "ENV_CACHE_HOME",
    "ENV_RUNTIME_HOME",
    "PRODUCT_DIRECTORY_NAME",
    "RUNTIME_DIRECTORY_NAME",
    "RuntimeArea",
    "UNASSURED_SHARED_HOME",
    "default_bytecode_cache_directory",
    "default_runtime_home",
    "local_cache_base",
    "runtime_area",
]
