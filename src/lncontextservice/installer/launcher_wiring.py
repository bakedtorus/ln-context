"""launcher_wiring — Claude Code 훅의 **OS 중립 launcher** 를 이 기계에 세운다.

프로젝트의 ``.claude/settings.json`` 은 맥과 Windows VM 이 같은 폴더로 볼 수 있는
파일이라 훅 항목에 인터프리터 경로·소스 경로·셸 변수를 실을 수 없다. 항목은
``ln-context-hook <모듈>`` 한 줄이고(:mod:`.claude_hook_wiring`), 그 이름의 실물을
기계마다 이 모듈이 쓴다 — Claude Code 가 훅을 돌릴 때 PATH 에서 찾는다.

★**자리 = 이 인터프리터의 스크립트 디렉터리**(``sysconfig.get_path("scripts")``):
맥의 ``miniconda3/bin``, Windows 의 ``…\\Scripts``. 그 파이썬을 쓰는 셸이라면 이미
PATH 에 있는 자리라 새 PATH 편집을 요구하지 않는다. 그래도 PATH 에 없으면 세운 뒤
``which`` 로 확인해 **크게** 말한다 — 조용히 세우고 훅이 «command not found» 로
죽으면 그 결손은 세션 하나가 지나서야 드러난다.

★**플랫폼당 한 파일**: POSIX 는 확장자 없는 sh(실행 비트), Windows 는 ``.cmd``.
파일 전체가 우리 것이라(남의 내용이 섞일 자리가 없다) 우리 표식이 있으면 갈아 쓰고,
표식 없는 같은 이름의 파일이 있으면 **덮지 않고** 실패로 말한다.

★**Windows 는 사용자 PATH 도 채운다**: 스크립트 디렉터리가 PATH 에
없으면 사람에게 편집을 시키지 않고 레지스트리의 사용자 PATH 에 덧붙인다 — 그 뒤에
뜨는 셸부터 유효하므로 결과에 «Claude Code 를 다시 열라»를 싣는다. POSIX 의 PATH 는
셸 프로필의 것이라 자동으로 고치지 않고 경고로만 말한다.

★**쓰기 규칙과 PATH 확인은 뼈대가 진다**(:mod:`lninstallbase.launcher_files`).
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional, Tuple

from lninstallbase.install_outcome import InstallOutcome
from lncontextservice.installer.hook_gate import storeless_modules
from lninstallbase.launcher_files import (
    PathRegistrar,
    default_registrar,
    launcher_file,
    reported_on_path,
    write_owned_file,
)
from lncontextservice.installer.wiring_intent import (
    LAUNCHER_NAME,
    LAUNCHER_OWNERSHIP_MARK,
    WiringIntent,
)

WHERE = "Claude Code hook launcher"


def hook_storeless_modules() -> Tuple[str, ...]:
    """The hook modules of both hosts' tables that run without a store — the launcher's fast fail passes them by.

    Read from the two placement tables (the one place the hook modules are named) and each module's own
    :data:`~lncontextservice.installer.hook_gate.STORELESS_MARK`.
    """
    from lncontextservice.hooks import antigravity
    from lncontextservice.installer import claude_hook_wiring, codex_hook_wiring

    modules = [handler.module for placement in claude_hook_wiring.PLACEMENTS for handler in placement.handlers]
    modules += [placement.module for placement in codex_hook_wiring.PLACEMENTS]
    return storeless_modules([*modules, antigravity.__name__])


def launcher_path(directory: Path, intent: WiringIntent) -> Path:
    """이 플랫폼의 launcher 자리 — sh 는 이름 그대로, Windows 는 ``.cmd``."""
    return launcher_file(directory, intent, LAUNCHER_NAME)


def install_launcher(
    directory: Path,
    intent: WiringIntent,
    stamp: str,
    path_registrar: Optional[PathRegistrar] = None,
) -> InstallOutcome:
    """launcher 를 세운다 — 같으면 무동작, 우리 것이 낡았으면 백업 뒤 갱신.

    ``stamp`` 는 낡은 우리 파일의 백업 이름에 붙는다(다른 배선과 같은 규약).
    ``path_registrar`` 는 PATH 에 없을 때 사용자 PATH 를 고치는 손이고, 주지
    않으면 Windows 에서는 레지스트리 손을, POSIX 에서는 없음을 쓴다.
    """
    path_registrar = default_registrar(path_registrar, intent)
    path = launcher_path(directory, intent)
    storeless = hook_storeless_modules()
    body = (
        intent.launcher_cmd_text(storeless) if intent.windows_flag
        else intent.launcher_sh_text(storeless)
    )
    outcome = write_owned_file(
        WHERE, path, body, LAUNCHER_OWNERSHIP_MARK, intent, stamp,
        unchanged_why=f"{path} already runs this machine's interpreter",
        foreign_why=(
            f"{path} exists and was not written by this installer — "
            "move it aside and run again; nothing was overwritten"
        ),
        foreign_action=f"ask the person whether {path} may be moved aside; once it is, run the global installer "
                       "again",
    )
    if outcome.failed:
        return outcome
    return reported_on_path(outcome, path, path_registrar, LAUNCHER_NAME, (
        "Claude Code resolves the hook command through PATH, so add "
        f"{path.parent} to PATH (or start Claude Code from a shell where "
        f"{os.fspath(path.parent)} is on it)"
    ))
