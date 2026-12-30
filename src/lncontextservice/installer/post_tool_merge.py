"""post_tool_merge — PostToolUse 의 옛 두 그룹을 통합 그룹 하나로 갈아 끼우는 판정.

두 호스트 표(Claude Code·Codex)는 그룹의 꼴이 달라도 «matcher + hooks 열» 의
같은 모양이라 이행 판정은 한 자리에서 한다. 판정은 순수 함수다 — 파일을 안 읽고
이벤트 하나의 그룹 열만 받는다.

★**옛 그룹은 발행된 꼴일 때만 지운다**: 모듈 이름이 들어 있다는 것만으로 지우지
않고, 그 호스트 표가 실제로 써 둔 기본 배선(기계 유래 칸의 차이만 허용)과 같을
때만 «이행»으로 친다. 사람이 timeout·matcher·핸들러를 고친 그룹은 «상이»로
보고만 한다.

경우의 표:

* 우리 것이 없다 → 부재(통합 하나 추가).
* 통합 하나뿐 → 동일·낡음·상이는 종전 판정.
* 옛 것만(파일·상기 각 최대 하나) → 발행 꼴이면 낡음(교체), 아니면 상이.
* 통합 + 옛 것 → 통합이 동일·낡음이고 옛 것이 발행 꼴이면 낡음(옛 것 제거).
* 통합 둘 이상·같은 역할 둘 이상 → 상이(두 번 돌 위험).
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Mapping, Sequence, Tuple

from lncontextservice.installer.hook_gate import GLOBAL_FLAG
from lninstallbase.config_verdict import (
    STATE_DIFFERENT,
    STATE_SAME,
    STATE_STALE,
    ConfigVerdict,
    compare_entry,
    upgraded,
)

Owns = Callable[[Any], bool]


@dataclass(frozen=True)
class LegacyRole:
    """통합이 흡수하는 옛 역할 하나 — 알아보는 손과 발행했던 꼴들."""

    name: str
    owns: Owns
    issued: Tuple[Mapping[str, Any], ...]


def judge_unified(
    groups: Sequence[Any],
    expected: Mapping[str, Any],
    owns_unified: Owns,
    legacy: Sequence[LegacyRole],
    owned_keys: Sequence[str],
) -> ConfigVerdict:
    """이벤트 하나의 그룹 열 → 통합 그룹 기준의 판정."""
    unified = [group for group in groups if owns_unified(group)]
    if len(unified) > 1:
        return ConfigVerdict.different((
            f"there are {len(unified)} of our unified groups — risk of running twice",
        ))
    lines: List[str] = []
    identities: Dict[str, Tuple[str, ...]] = {}
    for role in legacy:
        found = [group for group in groups if role.owns(group)]
        if not found:
            continue
        if len(found) > 1:
            return ConfigVerdict.different((
                f"there are {len(found)} of our {role.name} groups — risk of running twice",
            ))
        if not _is_issued(found[0], role, owned_keys):
            return ConfigVerdict.different((
                f"the {role.name} group differs from what the installer issued — "
                "not migrated; leave it or restore the default first",
            ))
        identities[role.name] = execution_identity(found[0], role.name)
        lines.append(f"replacing the {role.name} group with the unified one")
    if unified and identities:
        # 통합 그룹이 이미 있으면 그것의 실행 정체성도 같은 집합에 든다.
        identities["unified"] = execution_identity(unified[0], _module_of(expected))
    if len(set(identities.values())) > 1:
        # 두 옛 역할이 다른 소스·인터프리터를 부른다 — 어느 쪽으로 합칠지 설치기가
        # 고를 일이 아니다. 그대로 두고 차이를 보고한다.
        return ConfigVerdict.different((
            "the legacy PostToolUse groups run from different sources or "
            "interpreters — " + "; ".join(
                f"{name}: {' '.join(identity)}" for name, identity in identities.items()
            ) + " — not merged; align them first",
        ))
    if not unified:
        if not lines:
            return ConfigVerdict.absent()
        return ConfigVerdict.stale(tuple(lines))
    verdict = compare_entry(expected, unified[0], owned_keys)
    if verdict.state == STATE_DIFFERENT:
        return verdict
    if verdict.state == STATE_STALE:
        lines = list(verdict.differences) + lines
    if lines:
        return ConfigVerdict.stale(tuple(lines))
    return ConfigVerdict.same()


def merged_groups(
    groups: Sequence[Any],
    expected: Mapping[str, Any],
    owns_unified: Owns,
    legacy: Sequence[LegacyRole],
    owned_keys: Sequence[str],
) -> List[Any]:
    """«낡음»을 올린 그룹 열 — 첫 우리 자리에 통합 하나, 나머지 우리 것은 제거."""
    ours: List[int] = []
    current: Any = None
    for index, group in enumerate(groups):
        if owns_unified(group):
            ours.append(index)
            current = group
        elif any(role.owns(group) for role in legacy):
            ours.append(index)
    merged: Dict[str, Any] = (
        upgraded(expected, current, owned_keys) if isinstance(current, Mapping)
        else dict(expected)
    )
    if not ours:
        return [*groups, merged]
    result: List[Any] = []
    for index, group in enumerate(groups):
        if index == ours[0]:
            result.append(merged)
        elif index in ours:
            continue
        else:
            result.append(group)
    return result


def _module_of(group: Mapping[str, Any]) -> str:
    """기대 그룹의 첫 핸들러가 부르는 모듈 이름 — 명령 줄의 마지막 항."""
    for handler in group.get("hooks", []):
        command = handler.get("command", "") if isinstance(handler, Mapping) else ""
        if isinstance(command, str) and command.split():
            return command.split()[-1]
    return ""


def _is_issued(
    group: Any, role: LegacyRole, owned_keys: Sequence[str],
) -> bool:
    """발행했던 꼴 중 하나와 «동일 또는 기계 유래 칸만 다름»이고, 그 칸도 발행 모양인가.

    소유 칸(명령 줄)이 달라도 되는 것은 **기계 값**(인터프리터·소스 뿌리)뿐이다 —
    사람이 인자를 덧붙인 명령은 기계 값이 아니라 변경값이라 이행하지 않는다.
    """
    if not any(
        compare_entry(issued, group, owned_keys).state in (STATE_SAME, STATE_STALE)
        for issued in role.issued
    ):
        return False
    handlers = group.get("hooks") if isinstance(group, Mapping) else None
    if not isinstance(handlers, list):
        return False
    return all(
        isinstance(handler, Mapping) and handler_is_issued(handler, role.name)
        for handler in handlers
    )


def handler_is_issued(handler: Mapping[str, Any], module: str) -> bool:
    """핸들러의 명령 칸들이 설치기가 내는 모양인가 — 기계 값만 다른 채."""
    command = handler.get("command")
    if isinstance(command, str) and not command_is_issued(command, module, handler):
        return False
    windows = handler.get("commandWindows")
    if isinstance(windows, str) and not _windows_line_is_issued(windows, module):
        return False
    return True


def command_is_issued(command: str, module: str, handler: Mapping[str, Any]) -> bool:
    """``ln-context-hook <m>`` · ``PYTHONPATH=<x> <interp> -m <m>`` · exec 형태의 실행 파일.

    모양은 **전체**를 본다 — 접미부만 맞는 명령(사람이 인터프리터 옵션을 더한 것)은
    발행 꼴이 아니다.
    """
    # launcher 한 줄 — 프로젝트 꼴과 사용자 훅의 --global 꼴.
    if command in tuple(f"ln-context-hook {flag}{module}" for flag in ("", f"{GLOBAL_FLAG} ")):
        return True
    if isinstance(handler.get("args"), list):
        # exec 형태 — command 는 실행 파일이고 모듈은 args 에 선다.
        return _interpreter_argv_is_issued(list(handler["args"]), module)
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    return (
        len(tokens) == 4
        and tokens[0].startswith("PYTHONPATH=")
        and tokens[2] == "-m"
        and tokens[3] == module
    )


def _interpreter_argv_is_issued(arguments: Sequence[Any], module: str) -> bool:
    """인터프리터 뒤의 인자 열이 정확히 발행 모양인가.

    ``-X utf8 [-X pycache_prefix=<dir>] -m <module>`` 또는 같은 머리에 ``-c
    <부트스트랩 전체>`` — 그 밖의 항이 하나라도 있으면 발행 꼴이 아니다.
    """
    if not all(isinstance(one, str) for one in arguments):
        return False
    rest = list(arguments)
    if rest[:2] != ["-X", "utf8"]:
        return False
    rest = rest[2:]
    if len(rest) >= 2 and rest[0] == "-X" and rest[1].startswith("pycache_prefix="):
        rest = rest[2:]
    if len(rest) == 2 and rest[0] == "-m" and rest[1] == module:
        return True
    return len(rest) == 2 and rest[0] == "-c" and _is_bootstrap(rest[1], module)


def _windows_line_is_issued(line: str, module: str) -> bool:
    """``commandWindows`` 한 줄을 MS C 런타임 규칙으로 되읽어 argv 전체를 본다."""
    argv = ms_crt_argv(line)
    return len(argv) >= 2 and _interpreter_argv_is_issued(argv[1:], module)


_BOOTSTRAP = re.compile(
    r"import runpy,sys;sys\.path\.insert\(0,(?P<root>'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")\);"
    r"runpy\.run_module\((?P<module>'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"),"
    r"run_name='__main__',alter_sys=True\)"
)


def _is_bootstrap(text: str, module: str) -> bool:
    """부트스트랩 문자열 **전체**가 발행 모양이고 그 모듈을 돌리는가."""
    found = _BOOTSTRAP.fullmatch(text)
    return found is not None and found.group("module").strip("'\"") == module


def ms_crt_argv(line: str) -> List[str]:
    """CommandLineToArgvW 규칙의 되읽기 — 백슬래시·큰따옴표 규칙 그대로."""
    argv: List[str] = []
    current = ""
    in_quotes = False
    in_argument = False
    i = 0
    while i < len(line):
        ch = line[i]
        if ch == "\\":
            run = 0
            while i < len(line) and line[i] == "\\":
                run += 1
                i += 1
            if i < len(line) and line[i] == '"':
                current += "\\" * (run // 2)
                if run % 2:
                    current += '"'
                    i += 1
                else:
                    in_quotes = not in_quotes
                    i += 1
            else:
                current += "\\" * run
            in_argument = True
            continue
        if ch == '"':
            in_quotes = not in_quotes
            in_argument = True
            i += 1
            continue
        if ch in " \t" and not in_quotes:
            if in_argument:
                argv.append(current)
                current = ""
                in_argument = False
            i += 1
            continue
        current += ch
        in_argument = True
        i += 1
    if in_argument:
        argv.append(current)
    return argv


def execution_identity(group: Mapping[str, Any], module: str) -> Tuple[str, ...]:
    """그룹이 실제로 무엇을 실행하는가 — (인터프리터, 소스 뿌리) 또는 launcher.

    launcher 한 줄은 기계가 정하므로 정체성이 «launcher» 하나이고, PYTHONPATH
    문면과 exec 형태는 인터프리터와 소스 뿌리가 정체성이다.
    """
    identity: List[str] = []
    for handler in group.get("hooks", []):
        if not isinstance(handler, Mapping):
            continue
        command = handler.get("command")
        if command in (f"ln-context-hook {module}", f"ln-context-hook {GLOBAL_FLAG} {module}"):
            identity.append("launcher")
            continue
        if isinstance(handler.get("args"), list) and isinstance(command, str):
            identity.append(command)
            identity.append(_source_of(list(handler["args"])))
            continue
        if isinstance(command, str):
            try:
                tokens = shlex.split(command)
            except ValueError:
                tokens = []
            if len(tokens) == 4 and tokens[0].startswith("PYTHONPATH="):
                identity.append(tokens[1])
                identity.append(tokens[0][len("PYTHONPATH="):])
        windows = handler.get("commandWindows")
        if isinstance(windows, str):
            argv = ms_crt_argv(windows)
            if argv:
                identity.append(argv[0])
                identity.append(_source_of(argv[1:]))
    return tuple(identity)


def _source_of(arguments: Sequence[str]) -> str:
    """인자 열이 가리키는 소스 뿌리 — 부트스트랩의 sys.path 항, ``-m`` 이면 설치물."""
    for argument in arguments:
        found = _BOOTSTRAP.fullmatch(argument)
        if found is not None:
            return found.group("root").strip("'\"")
    return "installed"
