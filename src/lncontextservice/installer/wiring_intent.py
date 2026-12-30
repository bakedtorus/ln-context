"""wiring_intent — 이 기계에 **무엇이 적혀 있어야 하는가** 한 벌.

판정도 기입도 이 한 벌을 읽는다. 기대값이 두 자리에 있으면 «같다»의 뜻이 두
갈래로 갈리고, 그때부터 «동일 → 무동작»은 아무것도 보증하지 못한다.

★**배선의 env 에는 검색 주소가 없다**. 임베딩 서버·리랭커·관리 ollama 의 자리는 프로필 홈의
search_settings.json 이다(:mod:`~lncontextservice.search_settings`).

★**이름은 재타이핑하지 않는다**: env 이름의 SSOT는
:mod:`~lncontextservice.surface.server_environment` 이고, 여기서는 그 모듈을 통째로
들여 쓴다. ``-m`` 인자에 실리는 점 이름은 실제 엔트리 모듈
(:mod:`~lncontextservice.surface.mcp_server`)의 객체가 스스로 안다. 문자열로 다시
적으면 이름이 바뀌는 날 배선만 조용히 낡는다.
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass
from typing import Any, Dict, Optional, Sequence, Tuple

import lncontextservice
from lninstallbase.host_places import SERVER_KEY
from lncontextservice.installer.hook_gate import GLOBAL_FLAG, cmd_gate, sh_gate
from lncontextservice.plugin_skill import MANUAL_TRANSPORT_ENV, SESSION_START_TRANSPORT
from lninstallbase.locations import (
    SOURCE_PATH_NAME,
)
from lninstallbase.launcher_intent import (
    BYTECODE_CACHE_ENVIRONMENT_NAME,
    UTF8_MODE_ARGUMENTS,
    LauncherIntent,
    ownership_mark,
    windows_quoted_argument,
)
from lncontextservice.surface import mcp_server


# CC 설정의 «어떻게 부르나» 칸. Codex의 toml에는 이 칸이 없다(그 쪽은 stdio만).
TRANSPORT = "stdio"


# ``-m <서버 모듈>`` — 모듈 객체가 제 점 이름을 안다.
SERVER_ARGUMENTS: Tuple[str, ...] = ("-m", mcp_server.__name__)

# 우리가 세운 훅 핸들러를 **사람이 눈으로** 알아보는 표식. :meth:`WiringIntent.
# hook_command` 가 적는 ``-m`` 인자는 언제나 이 패키지의 모듈을 가리키므로,
# 이름은 패키지 객체에게 묻는다(문자열로 다시 적으면 그날부터 낡는다).
HOOK_COMMAND_MARK = f"-m {lncontextservice.__name__}."

# Claude Code 훅의 **OS 중립 launcher** 이름. 프로젝트의 훅 설정은 두 OS 의 Claude
# Code 가 같은 파일로 읽을 수 있으므로(공유 폴더) 그 항목에는 인터프리터 경로도
# 소스 경로도 셸 변수도 실을 수 없다 — 이름 하나만 싣고, 그 이름의 실물은 기계마다
# 전역 설치기가 제 파이썬의 스크립트 디렉터리에 쓴다: POSIX 는 확장자 없는 sh
# 스크립트, Windows 는 ``.cmd``. sh 는 앞엣것을, cmd 는 뒤엣것을 잡으므로 어느 셸이
# 돌리든 제 기계의 인터프리터로 간다.
LAUNCHER_NAME = "ln-context-hook"
LAUNCHER_CMD_NAME = f"{LAUNCHER_NAME}.cmd"
LAUNCHER_COMMAND_MARK = f"{LAUNCHER_NAME} {lncontextservice.__name__}."
# launcher 파일 자체의 소유 표식 — 두 본문(sh·cmd)의 주석 줄에 같은 문장이 선다.
LAUNCHER_OWNERSHIP_MARK = ownership_mark(LAUNCHER_NAME)


@dataclass(frozen=True)
class WiringIntent(LauncherIntent):
    """배선 하나의 기대값 — 자리 한 벌에서 세 꼴(env · CC 항목 · Codex 항목).

    ★**훅 배선의 꼴은 플랫폼이 고른다**: POSIX 는 종전의 셸
    문면(``PYTHONPATH=… python -m …``) 그대로이고, Windows 는 셸 없이 인터프리터와
    인자 목록으로 선다 — quoting 과 stdin 인계가 셸 종류(cmd·PowerShell·Git Bash)
    에 좌우되지 않게. 판별은 **배선을 짓는 프로세스**의 플랫폼이며, POSIX 문면은
    한 글자도 바뀌지 않으므로 이미 선 설치가 «상이»로 갈리지 않는다.
    이 기계의 launcher 값(인터프리터·소스 뿌리·바이트코드 캐시·짧은 이름의 손)은
    :class:`~lninstallbase.launcher_intent.LauncherIntent` 가 진다 — 이 클래스는 그 위에 ln-context 서비스의
    배선(MCP 항목·훅 명령·``ln-context-hook`` launcher)을 더한다.
    """

    # -------------------------------------------------------------- 조회

    def environment(self) -> Dict[str, str]:
        """서버가 받을 env 전량 — 소스 자리 하나(검색 주소는 search_settings.json).

        ★**저장소를 가리키는 칸이 없다**: 저장소는 서버가 선 자리에서 **발견**되고
        (:mod:`~lncontext.store.store_discovery`), 그것을 배선으로 고정하는
        수단 자체가 없다. 그래서 전역 배선 한 벌이 모든 프로젝트를 먹인다 —
        프로젝트 층이 하는 일이 그 «자리»를 만드는 것뿐인 이유도 이것이다.
        """
        values = {SOURCE_PATH_NAME: self.locations.source_root}
        if self.windows_flag:
            values[BYTECODE_CACHE_ENVIRONMENT_NAME] = self.runtime_bytecode_cache()
        return values

    def stdio_entry(self) -> Dict[str, Any]:
        """The local MCP command, arguments and shared process environment."""
        return {
            "command": self.locations.interpreter,
            "args": list(SERVER_ARGUMENTS),
            "env": self.environment(),
        }

    def claude_entry(self) -> Dict[str, Any]:
        """CC 전역 설정의 ``mcpServers.ln-context`` 한 항목."""
        return {"type": TRANSPORT, **self.stdio_entry()}

    def codex_entry(self) -> Dict[str, Any]:
        """Codex ``config.toml`` 의 ``[mcp_servers.ln-context]`` 한 항목.

        Codex는 매뉴얼을 SessionStart로 운반한다. MCP 설명에는 짧은 안내만 선다.
        """
        return {
            "command": self.locations.interpreter,
            "args": list(SERVER_ARGUMENTS),
            "env": self.codex_environment(),
        }

    def codex_environment(self) -> Dict[str, str]:
        return {
            **self.environment(),
            MANUAL_TRANSPORT_ENV: SESSION_START_TRANSPORT,
        }

    def codex_add_argv(self, executable: str) -> Tuple[str, ...]:
        """``codex mcp add`` 한 벌 — toml을 손으로 짓지 않는다.

        설정 파일의 형태(표 이름·따옴표·구획)는 Codex의 것이라 우리가 지으면
        그쪽 판이 바뀌는 날 조용히 어긋난다. 판정만 우리가 읽고(형태는 tomllib이
        푼다) 쓰기는 그쪽 CLI에 맡긴다.
        """
        argv = [executable, "mcp", "add", SERVER_KEY]
        for name, value in sorted(self.codex_environment().items()):
            argv.extend(("--env", f"{name}={value}"))
        argv.append("--")
        argv.append(self.locations.interpreter)
        argv.extend(SERVER_ARGUMENTS)
        return tuple(argv)

    def hook_command(self, module: str) -> str:
        """훅 프로세스 한 줄(POSIX 셸 문면) — 서버와 같은 소스·인터프리터를 절대경로로 문다.

        훅 설정의 ``command`` 는 argv가 아니라 셸 문면 하나다. 경로에 공백이나
        따옴표가 있어도 같은 두 자리를 가리키도록 이 한 자리에서만 quote한다.
        """
        source = shlex.quote(self.locations.source_root)
        interpreter = shlex.quote(self.locations.interpreter)
        return (
            f"{SOURCE_PATH_NAME}={source} {interpreter} -m "
            f"{shlex.quote(module)}"
        )

    def hook_command_neutral(self, module: str) -> str:
        """훅 설정에 적히는 OS 중립 한 줄 — ``ln-context-hook <모듈>``. 기계 값이 없다."""
        return f"{LAUNCHER_NAME} {module}"

    def launcher_argv(self) -> Tuple[str, ...]:
        """launcher 가 **모듈 이름을 뒤에 받아** 도는 argv 의 앞부분.

        :meth:`hook_argv` 와 같은 두 갈래다 — 설치물이면 ``-m`` 뒤에 모듈이 오고,
        체크아웃이면 부트스트랩이 ``sys.argv[1]`` 의 모듈을 돌린다.
        """
        head = self.interpreter_head()
        # The module name is taken out of sys.argv, so the module sees the arguments after it as ``python -m <module>``
        # would give them: a hook that parses its own arguments does not read its own name as one.
        run = "m=sys.argv.pop(1);runpy.run_module(m,run_name='__main__',alter_sys=True)"
        if self.locations.is_installed_distribution():
            return (*head, "-c", "import runpy,sys;" + run)
        # ascii: the .cmd body is ASCII so cmd.exe's code page cannot garble it.
        bootstrap = (
            "import runpy,sys;"
            f"sys.path.insert(0,{ascii(self.locations.source_root)});"
            + run
        )
        return (*head, "-c", bootstrap)

    def launcher_sh_text(self, storeless: Optional[Sequence[str]] = None) -> str:
        """POSIX launcher 본문 — 이 기계의 인터프리터·소스 뿌리가 박힌 sh 스크립트.

        ``exec`` 앞에 --global 관문과 fast fail 이 선다(:mod:`~lncontextservice.installer.hook_gate`).
        *storeless* 는 저장소 없이도 도는 훅 모듈 이름이다(fast fail 이 거르지 않는다).
        """
        return self.sh_text(
            f"{LAUNCHER_OWNERSHIP_MARK}; the user hook settings name "
            "only this launcher.",
            self.launcher_argv(),
            prelude=sh_gate(_storeless(storeless)),
        )

    def launcher_cmd_text(self, storeless: Optional[Sequence[str]] = None) -> str:
        """Windows launcher 본문 — 같은 두 자리를 cmd 가 되읽게 인용한 ``.cmd``(관문은 미시험)."""
        return self.cmd_text(
            f"{LAUNCHER_OWNERSHIP_MARK}; the user hook settings name "
            "only this launcher.",
            self.launcher_argv(),
            prelude=cmd_gate(_storeless(storeless)),
            arguments="%LN_HOOK_ARGS%",
        )

    @staticmethod
    def hook_command_global(module: str) -> str:
        """사용자 훅 설정에 적히는 한 줄 — ``ln-context-hook --global <모듈>``. 기계 값이 없다."""
        return f"{LAUNCHER_NAME} {GLOBAL_FLAG} {module}"

    def hook_argv(self, module: str) -> Tuple[str, ...]:
        """훅 프로세스의 argv — 셸도 env 도 없이 같은 두 자리를 가리킨다.

        설치물(wheel)이면 패키지가 이미 import 경로에 있으므로 ``-m`` 이고,
        체크아웃·tarball 이면 ``PYTHONPATH`` 를 대신할 부트스트랩 한 줄이 소스
        뿌리를 ``sys.path`` 앞에 넣고 :mod:`runpy` 로 같은 모듈을 ``__main__``
        으로 돌린다. 두 갈래가 도는 코드는 같다 — 다른 것은 «어떻게 찾나»뿐이다.
        """
        interpreter = self.locations.interpreter
        if self.locations.is_installed_distribution():
            return (
                interpreter, *UTF8_MODE_ARGUMENTS, *self.bytecode_arguments(),
                "-m", module,
            )
        bootstrap = (
            "import runpy,sys;"
            f"sys.path.insert(0,{self.locations.source_root!r});"
            f"runpy.run_module({module!r},run_name='__main__',alter_sys=True)"
        )
        return (
            interpreter, *UTF8_MODE_ARGUMENTS, *self.bytecode_arguments(),
            "-c", bootstrap,
        )

    def hook_command_windows(self, module: str) -> str:
        """Windows 명령 한 줄 — :meth:`hook_argv` 를 cmd 도 직접 spawn 도 같은 argv 로
        되읽게 인용한 것.

        MS C 런타임의 규칙(따옴표 앞 백슬래시 배가·따옴표 이스케이프)으로 인용하되,
        인용 조건을 공백·따옴표에서 cmd 메타문자까지 넓힌다(:data:`_WINDOWS_BARE_
        ARGUMENT`). ``list2cmdline`` 을 그대로 쓰지 않는 이유가 그 조건 하나다.
        """
        argv = self.hook_argv(module)
        tainted = [argument for argument in argv if "%" in argument]
        if tainted:
            # cmd 는 큰따옴표 안에서도 %NAME% 을 펼치고 명령줄에는 그것을 막는
            # 이스케이프가 없다. 조용히 깨질 줄을 쓰는 대신 여기서
            # 크게 멈춘다 — 설치기가 이 실패를 보고한다.
            raise ValueError(
                "cannot build a Windows hook command: an argument contains "
                "'%', which cmd.exe expands even inside double quotes and "
                f"cannot be escaped on a command line — {tainted!r}. Install "
                "the interpreter and the source root at paths without '%'."
            )
        return " ".join(windows_quoted_argument(argument) for argument in argv)


def _storeless(given: Optional[Sequence[str]]) -> Sequence[str]:
    """주지 않으면 두 훅 표에서 계산한다 — 설치기와 시험이 같은 launcher 본문을 짓도록."""
    if given is not None:
        return given
    from lncontextservice.installer.launcher_wiring import hook_storeless_modules

    return hook_storeless_modules()
