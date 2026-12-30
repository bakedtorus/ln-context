"""제한된 셸 문법에서 읽기 대상 후보만 얻는다.

실행·확장·파일시스템 조회는 하지 않는다. 따옴표로 감싼 리터럴과 아래 지원표의
옵션만 해석한다. 모르는 구문은 호출 전체를 보류하며 종료 0도 읽음의 증거가 아니다.
셸 함수·별칭·프로그램 내부 접근을 알 수 없으므로 결과는 언제나 후보다.
"""

from __future__ import annotations

import ntpath
import posixpath
import re
import shlex
from pathlib import PurePosixPath, PureWindowsPath
from typing import Any, Callable, Mapping, Optional, Sequence, Tuple

from lncontextservice.hooks.observed_path import OP_READ_CANDIDATE, ObservedPath

SHELL_TOOL_NAME = "Bash"
MAX_COMMAND_CHARS = 16_384
MAX_PATHS = 64


class UnsupportedShell(ValueError):
    """지원 범위 밖 — 명령 원문을 복제하지 않는 진단 사유."""


def _words(command: str) -> list[str]:
    """shlex 앞에서 확장·연산자를 거절해 토큰화가 문법 정보를 지우지 않게 한다."""
    quote = ""
    for char in command:
        if char in "\n\r\0":
            raise UnsupportedShell("multiple lines or control characters")
        if quote == "'":
            if char == "'":
                quote = ""
        elif quote == '"':
            if char == '"':
                quote = ""
            elif char in "$`\\":
                raise UnsupportedShell("expansion or escape in double quotes")
        elif char in "'\"":
            quote = char
        elif char in ";|&()<>$`*?[]{}~#\\":
            raise UnsupportedShell("compound command, expansion or redirection")
    if quote:
        raise UnsupportedShell("unclosed quote")
    return shlex.split(command, posix=True)


def _cat(args: Sequence[str]) -> Sequence[str]:
    index = 0
    while index < len(args) and args[index].startswith("-"):
        option = args[index]
        index += 1
        if option == "--":
            break
        if len(option) < 2 or any(c not in "AbeEnstTuv" for c in option[1:]):
            raise UnsupportedShell("unsupported cat option")
    return args[index:]


def _nl(args: Sequence[str]) -> Sequence[str]:
    index = 0
    while index < len(args) and args[index].startswith("-"):
        option = args[index]
        index += 1
        if option == "--":
            break
        if option[:2] not in ("-b", "-n", "-w", "-v", "-i", "-s"):
            raise UnsupportedShell("unsupported nl option")
        value = option[2:]
        if not value:
            if index == len(args):
                raise UnsupportedShell("missing nl option value")
            value = args[index]
            index += 1
        kind = option[:2]
        if (
            (kind == "-b" and value not in ("a", "t", "n"))
            or (kind == "-n" and value not in ("ln", "rn", "rz"))
            or (kind in ("-w", "-v", "-i") and not value.isdecimal())
        ):
            raise UnsupportedShell("unsupported nl option value")
    # nl has one file operand on the supported host forms.
    if len(args[index:]) != 1:
        raise UnsupportedShell("nl requires one explicit file operand")
    return args[index:]


def _head_tail(args: Sequence[str]) -> Sequence[str]:
    """유한 출력의 리터럴 인자만 받는다. follow·역순·옛 축약 문법은 보류한다."""
    index = 0
    while index < len(args) and args[index].startswith("-"):
        option = args[index]
        index += 1
        if option == "--":
            break
        if option in ("-q", "-v"):
            continue
        if option[:2] not in ("-n", "-c"):
            raise UnsupportedShell("unsupported head/tail option")
        count = option[2:]
        if not count:
            if index == len(args):
                raise UnsupportedShell("missing head/tail count")
            count = args[index]
            index += 1
        if not re.fullmatch(r"[+-]?[0-9]+", count):
            raise UnsupportedShell("unsupported head/tail count")
    paths = args[index:]
    if any(path.startswith("-") for path in paths):
        raise UnsupportedShell("head/tail options after operands are unsupported")
    return paths


def _sed(args: Sequence[str]) -> Sequence[str]:
    rest = list(args)
    if rest and rest[0] == "-n":
        rest.pop(0)
    if rest and rest[0] in ("-e", "--"):
        rest.pop(0)
    if not rest or not re.fullmatch(r"[0-9]+(?:,[0-9]+)?p", rest.pop(0)):
        raise UnsupportedShell("only numeric sed print ranges are supported")
    if any(arg.startswith("-") for arg in rest):
        raise UnsupportedShell("unsupported sed option")
    return rest


def _rg(args: Sequence[str]) -> Sequence[str]:
    index = 0
    pattern = False
    while index < len(args):
        arg = args[index]
        if arg == "--":
            index += 1
            break
        if arg == "-e":
            if index + 1 == len(args):
                raise UnsupportedShell("missing rg pattern")
            pattern = True
            index += 2
            continue
        if arg.startswith("-"):
            if arg not in (
                "-n",
                "-H",
                "-i",
                "-F",
                "-S",
                "--line-number",
                "--with-filename",
                "--no-heading",
                "--color=never",
            ):
                raise UnsupportedShell("unsupported rg option or listing mode")
            index += 1
            continue
        break
    if not pattern:
        if index == len(args):
            raise UnsupportedShell("missing rg pattern")
        index += 1
    paths = args[index:]
    if any(path.startswith("-") for path in paths):
        raise UnsupportedShell("rg options after operands are unsupported")
    return paths


READ_COMMANDS: Mapping[str, Callable[[Sequence[str]], Sequence[str]]] = {
    "cat": _cat,
    "nl": _nl,
    "head": _head_tail,
    "tail": _head_tail,
    "sed": _sed,
    "rg": _rg,
}


def command_text(value: Any) -> str:
    """공식 command 문자열과 셸 argv 봉투만 연다 — 임의 argv를 이어 붙이지 않는다."""
    if isinstance(value, str):
        return value
    if (
        isinstance(value, list)
        and len(value) == 3
        and all(isinstance(part, str) for part in value)
        and PurePosixPath(value[0]).name in ("bash", "zsh", "sh")
        and value[1] in ("-c", "-lc")
    ):
        return str(value[2])
    raise UnsupportedShell("unsupported command envelope")


def observe(
    tool_input: Mapping[str, Any],
    cwd: str,
    at: float,
    outcome: str,
) -> Tuple[Tuple[ObservedPath, ...], Optional[str]]:
    """후보들·보류 사유. 진행 중은 완료 이벤트에서 다시 수집한다."""
    if outcome == "running":
        return (), "Bash still running; awaiting completion"
    try:
        command = command_text(tool_input.get("command"))
        if len(command) > MAX_COMMAND_CHARS:
            raise UnsupportedShell("command exceeds the parsing budget")
        words = _words(command)
        if not words:
            raise UnsupportedShell("empty command")
        parser = READ_COMMANDS.get(words[0])
        if parser is None:
            raise UnsupportedShell("unsupported read command")
        paths = tuple(dict.fromkeys(parser(words[1:])))
        if not paths or len(paths) > MAX_PATHS:
            raise UnsupportedShell("missing operands or too many candidate paths")
        # The command may use a POSIX shell on Windows; its cwd identifies
        # the filesystem dialect, not the Python host running this parser.
        cwd_ops = ntpath if PureWindowsPath(cwd).is_absolute() else posixpath
        found = []
        for path in paths:
            # An explicitly POSIX absolute operand keeps its own spelling.
            path_ops = posixpath if path.startswith("/") and not path.startswith("//") else cwd_ops
            if path.startswith("-"):
                raise UnsupportedShell("option-like operand; use an explicit ./ path")
            if not path or path == "-" or path.endswith("/") or path in (".", ".."):
                raise UnsupportedShell("stdin or directory operand")
            if not path_ops.isabs(path):
                if not path_ops.isabs(cwd):
                    raise UnsupportedShell(
                        "execution directory is unknown; use an absolute file operand "
                        "or supply an absolute tool_input.workdir/cwd or payload.cwd"
                    )
                path = path_ops.join(cwd, path)
            found.append(
                ObservedPath(
                    path_ops.normpath(path),
                    OP_READ_CANDIDATE,
                    at,
                    outcome=outcome,
                    evidence="literal command operand",
                )
            )
        return tuple(found), None
    except (UnsupportedShell, ValueError) as error:
        return (), f"Bash observation unavailable: {error}"
