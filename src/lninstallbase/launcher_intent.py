"""launcher_intent — what a launcher this installer writes runs, and the sh and ``.cmd`` text of it.

Every module installer writes launchers into the same place (the interpreter's script directory) by the same rules:
the machine's interpreter in UTF-8 mode with the bytecode cache moved to this machine's cache place, a module run as
``__main__`` (``-m`` for an installed distribution, a ``sys.path`` bootstrap for a checkout), an ownership mark on the
comment line, and a ``.cmd`` body that is ASCII only. :class:`LauncherIntent` holds the machine's values and builds
those parts; each module installer names its own launchers and their comments (``ln-context-hook`` in
lncontextservice).

Module boundary: lnportableio and this package only. The default bytecode cache place is read from the environment
mapping the installer's entry passes in, never from the process environment here.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass, field
from typing import Mapping, Sequence, Tuple

from lninstallbase.installer_environment import process_environment
from lninstallbase.installer_names import INSTALLER_MODULE
from lninstallbase.locations import InstallerLocations
from lninstallbase.windows_short_path import ShortPath, windows_short_path
from lnportableio.file_lock import IS_WINDOWS
from lnportableio.windows_long_path import extended_length_text

# 소유 표식은 ASCII 문장이다 — .cmd 본문 전체가 ASCII 여야 cmd.exe 가 어느 코드 페이지로 읽어도 줄이
# 갈리지 않는다. 앞 판의 표식은 이름 뒤에 em dash 를 썼다. 그 표식을 단 launcher 도 이 설치기의 것이므로 알아보기만
# 하는 옛 표식으로 남긴다.
_OWNERSHIP_SEPARATOR = " - written by"
_LEGACY_OWNERSHIP_SEPARATOR = " \u2014 written by"


def ownership_mark(name: str) -> str:
    """The ownership mark of the launcher *name* — the sentence both bodies (sh and ``.cmd``) carry on their comment."""
    return f"{name}{_OWNERSHIP_SEPARATOR} the ln-context installer for this machine"


def recognised_ownership_marks(mark: str) -> Tuple[str, ...]:
    """*mark* 와 그 옛 꼴(em dash) — 둘 가운데 하나를 담은 파일은 이 설치기의 것이다."""
    return (mark, mark.replace(_OWNERSHIP_SEPARATOR, _LEGACY_OWNERSHIP_SEPARATOR, 1))


# Windows 명령 한 줄에서 **인용 없이 둘 수 있는** 인자 — 이 밖의 글자가 하나라도
# 있으면 인용한다. 공백·따옴표는 MS C 런타임의 조건이고, ``& | < > ^  % !`` 는
# cmd 의 메타문자다: Codex 의 ``commandWindows`` 는 «명령 대체 문자열»이라 cmd 를
# 지날 수 있고, 그때 ``C:\R&D\python.exe`` 의 ``&`` 는 명령 구분자가
# 된다. 큰따옴표 안에서 cmd 는 ``& | < > ^`` 를 글자로 읽고, MS C 런타임은 그
# 따옴표를 벗겨 같은 argv 를 되돌린다. ``%NAME%`` 꼴만은 따옴표 안에서도 cmd 가
# 펼치므로 그 이름의 변수가 없는 한 그대로다 — 이것이 남는 경계다.
_WINDOWS_BARE_ARGUMENT = re.compile(r"^[A-Za-z0-9_\-./:\\=+@,~]+$")

# Windows 훅 argv 의 앞머리 — UTF-8 모드로 띄운다. 로캘 코드 페이지의 콘솔에서
# stdin 의 JSON(한글 경로)이 깨지지 않게 하는 인터프리터 스위치이고, 진입점의
# 스트림 재설정과 겹쳐도 무해하다.
UTF8_MODE_ARGUMENTS: Tuple[str, ...] = ("-X", "utf8")

# 바이트코드 캐시를 **이 기계**의 로컬 캐시 자리로 돌리는 스위치의 이름. 소스 폴더는
# 두 OS 가 공유할 수 있으므로 그 안의 ``__pycache__`` 에 두 인터프리터가
# 동시에 쓰게 두지 않는다 — 캐시는 그대로 살고(훅 기동 시간 불변) 공유 폴더에는
# 손이 가지 않는다. 기계 값이므로 launcher 와 Windows 꼴 명령에만 실린다. 자리는
# 프로필 홈이 아니다(옛 자리의 캐시 쓰기가 옛 홈을 다시 만들었다).
BYTECODE_CACHE_SWITCH = "pycache_prefix"
BYTECODE_CACHE_ENVIRONMENT_NAME = "PYTHONPYCACHEPREFIX"

# .cmd 본문의 원인·조치 주석 — 소유 표식 줄 다음에 이 차례로 선다.
CMD_CODE_PAGE_NOTES: Tuple[str, ...] = (
    "cmd.exe reads this file's bytes in the console code page, so only ASCII is written here.",
    "If this fails on a path with non-ASCII characters: install at an ASCII path, or turn on 8.3 names for "
    "that volume, then run the installer again.",
)


def default_bytecode_cache(environ: Mapping[str, str] | None = None) -> str:
    """이 기계의 바이트코드 캐시 자리 — 플랫폼의 로컬 캐시 뿌리 아래.

    환경은 경계 함수가 읽어 넘긴다; *environ* 을 주지 않으면 설치기 진입점의 경계가 읽는다.
    """
    from lnportableio.local_paths import default_bytecode_cache_directory

    return str(default_bytecode_cache_directory(process_environment() if environ is None else environ))


@dataclass(frozen=True)
class LauncherIntent:
    """이 기계의 launcher 값 한 벌 — 인터프리터·소스 뿌리, 바이트코드 캐시 자리, 플랫폼, 짧은 이름의 손."""

    locations: InstallerLocations
    windows_flag: bool = field(default=IS_WINDOWS)
    bytecode_cache: str = field(default_factory=default_bytecode_cache)
    # .cmd 본문의 비ASCII 경로를 8.3 짧은 이름으로 바꾸는 손 — 시험은 대역을 준다.
    short_path: ShortPath = field(default=windows_short_path, compare=False, repr=False)

    def runtime_bytecode_cache(self) -> str:
        """Keep the cache destination, allowing Windows long cache filenames."""
        return extended_length_text(self.bytecode_cache) if self.windows_flag else self.bytecode_cache

    def bytecode_arguments(self) -> Tuple[str, ...]:
        """바이트코드 캐시를 이 기계의 자리로 돌리는 인터프리터 인자."""
        return ("-X", f"{BYTECODE_CACHE_SWITCH}={self.runtime_bytecode_cache()}")

    def interpreter_head(self) -> Tuple[str, ...]:
        """launcher 가 부르는 인터프리터와 그 스위치 — UTF-8 모드와 이 기계의 바이트코드 캐시."""
        return (self.locations.interpreter, *UTF8_MODE_ARGUMENTS, *self.bytecode_arguments())

    def module_launcher_argv(self, module: str) -> Tuple[str, ...]:
        """모듈 하나를 ``__main__`` 으로 돌리는 launcher 의 argv — 설치물은 ``-m``, 체크아웃은 부트스트랩."""
        head = self.interpreter_head()
        if self.locations.is_installed_distribution():
            return (*head, "-m", module)
        bootstrap = (
            "import runpy,sys;"
            f"sys.path.insert(0,{ascii(self.locations.source_root)});"
            f"runpy.run_module({ascii(module)},run_name='__main__',alter_sys=True)"
        )
        return (*head, "-c", bootstrap)

    def installer_rerun_line(self) -> str:
        """The .cmd launcher's last note: the global installer command to run again, in ASCII.

        A non-ASCII path is written as its 8.3 short name; without one it is named, not spelled.
        """
        interpreter = self._ascii_path(self.locations.interpreter, "<the Python that ran the installer>")
        command = f'"{interpreter}" -m {INSTALLER_MODULE}'
        if self.locations.is_installed_distribution():
            return f"Run the global installer again: {command}"
        root = self._ascii_path(self.locations.source_root, "<the ln-context checkout's src>")
        return f'Run the global installer again: set "PYTHONPATH={root}" && {command}'

    def _ascii_path(self, path: str, unnamed: str) -> str:
        if path.isascii():
            return path
        short = self.short_path(path)
        return short if short is not None and short.isascii() else unnamed

    def sh_text(self, comment: str, argv: Sequence[str], prelude: str = "") -> str:
        """POSIX launcher 한 장 — 주석 한 줄(소유 표식), *prelude*, 인자를 그대로 넘기는 ``exec`` 한 줄."""
        return sh_text(comment, argv, prelude=prelude)

    def cmd_text(self, comment: str, argv: Sequence[str],
                 environment: Sequence[Tuple[str, str]] = (), prelude: str = "",
                 arguments: str = "%*") -> str:
        """Windows launcher 한 장 — 이 기계의 짧은 이름 손과 다시 돌릴 설치기 명령을 실은 ``.cmd``."""
        return cmd_text(comment, argv, self.short_path, environment=environment, rerun=self.installer_rerun_line(),
                        prelude=prelude, arguments=arguments)


def sh_text(comment: str, argv: Sequence[str], prelude: str = "") -> str:
    """sh launcher 한 장 — 주석 한 줄(소유 표식), *prelude*(``exec`` 앞에 도는 줄들), 인자를 넘기는 ``exec`` 한 줄."""
    quoted = " ".join(shlex.quote(argument) for argument in argv)
    return f'#!/bin/sh\n# {comment}\n{prelude}exec {quoted} "$@"\n'


def cmd_text(
    comment: str, argv: Sequence[str], short_path: ShortPath,
    environment: Sequence[Tuple[str, str]] = (), rerun: str = "", prelude: str = "", arguments: str = "%*",
) -> str:
    """``.cmd`` launcher 한 장 — ``%`` 가 든 인자는 cmd 가 펼치므로 쓰기 전에 크게 멈춘다.

    본문 전체가 ASCII 다: cmd.exe 는 batch 파일을 console 코드 페이지로 읽으므로
    비ASCII 경로 인자는 *short_path* 가 답한 8.3 짧은 이름으로 적고, 그것이 없으면 멈춘다. 명령 위의 rem 줄은
    소유 표식, 그 까닭, 비ASCII 경로에서 실패했을 때의 조치, 다시 돌릴 설치기 명령(*rerun*)을 싣는다 — 실패한
    launcher 를 열어 본 에이전트가 원인을 바로 읽는다.
    *environment* 가 있으면 ``setlocal`` 아래 ``set "이름=값"`` 줄로 명령 앞에 세운다 — 사람이 콘솔에서
    띄워도 그 콘솔의 변수는 바뀌지 않는다.
    """
    tainted = [argument for argument in argv if "%" in argument]
    if tainted:
        raise ValueError(
            "cannot build the Windows launcher: an argument contains '%', "
            "which cmd.exe expands even inside double quotes — "
            f"{tainted!r}. Install the interpreter, the source root and "
            "the profile home at paths without '%'."
        )
    ascii_argv = [_ascii_cmd_argument(index, argument, short_path) for index, argument in enumerate(argv)]
    quoted = " ".join(windows_quoted_argument(argument) for argument in ascii_argv)
    settings = "".join(f'set "{name}={value}"\r\n' for name, value in environment)
    local = "setlocal\r\n" if environment else ""
    notes = "".join(f"rem {line}\r\n" for line in (comment, *CMD_CODE_PAGE_NOTES, *((rerun,) if rerun else ())))
    # *prelude* (CRLF lines) runs before the command; *arguments* is what follows it (``%*`` unless a prelude set them).
    body = f"@echo off\r\n{notes}{local}{settings}{prelude}{quoted} {arguments}\r\n"
    if not body.isascii():
        # Loud: a non-ASCII byte is read in the console code page and can break the line.
        raise ValueError(f"cannot build the Windows launcher: its text is not ASCII — {ascii(body)}")
    return body


def _ascii_cmd_argument(index: int, argument: str, short_path: ShortPath) -> str:
    """ASCII 인자는 그대로, 비ASCII 인터프리터·바이트코드 캐시 경로는 ASCII 짧은 이름으로 — 없으면 ValueError."""
    if argument.isascii():
        return argument
    prefix = f"{BYTECODE_CACHE_SWITCH}="
    if index == 0:
        named = short_path(argument)
        replaced = named
    elif argument.startswith(prefix):
        named = short_path(argument[len(prefix):], make_directory=True)
        replaced = None if named is None else prefix + named
    else:
        named = replaced = None
    if replaced is not None and replaced.isascii():
        return replaced
    why = (
        "it is neither the interpreter nor the bytecode cache path" if index != 0 and not argument.startswith(prefix)
        else "the volume gave it no short name" if named is None
        else f"its short name {named!r} is not ASCII either"
    )
    raise ValueError(
        f"cannot build the Windows launcher: the argument {argument!r} is not ASCII and cmd.exe reads a "
        f"launcher in the console code page, which would garble it; {why}. Install the interpreter, the "
        "source root and the profile home at ASCII paths, or turn on 8.3 short names for that volume."
    )


def windows_quoted_argument(argument: str) -> str:
    r"""인자 하나를 MS C 런타임 규칙으로 인용한다 — 필요 없으면 그대로.

    규칙(``CommandLineToArgvW`` 와 같다): 따옴표로 감싸고, 안의 따옴표는 ``\"``,
    따옴표 **바로 앞**의 백슬래시 열은 배가한다. 다른 자리의 백슬래시는 그대로다
    — Windows 경로의 ``\`` 가 그 자리라 배가하면 경로가 깨진다.
    """
    if argument and _WINDOWS_BARE_ARGUMENT.match(argument):
        return argument
    result = ['"']
    backslashes = 0
    for character in argument:
        if character == "\\":
            backslashes += 1
            continue
        if character == '"':
            result.append("\\" * (backslashes * 2 + 1) + '"')
            backslashes = 0
            continue
        result.append("\\" * backslashes + character)
        backslashes = 0
    result.append("\\" * (backslashes * 2) + '"')
    return "".join(result)


def command_text(argv: Sequence[str]) -> str:
    """실행할 명령 한 줄 — 보고가 «무엇을 쳤나»를 그대로 싣는다."""
    return " ".join(argv)


__all__ = [
    "BYTECODE_CACHE_ENVIRONMENT_NAME",
    "BYTECODE_CACHE_SWITCH",
    "CMD_CODE_PAGE_NOTES",
    "LauncherIntent",
    "UTF8_MODE_ARGUMENTS",
    "cmd_text",
    "command_text",
    "default_bytecode_cache",
    "ownership_mark",
    "recognised_ownership_marks",
    "sh_text",
    "windows_quoted_argument",
]
