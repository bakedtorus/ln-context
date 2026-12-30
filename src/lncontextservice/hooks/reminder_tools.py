"""Small, explicit evidence vocabulary; never execute or retain tool input."""

from __future__ import annotations

import shlex
from typing import Any, Mapping

from lncontextservice.hooks.powershell_tools import parse_content_command
from lncontextservice.hooks.tool_compat import (
    SHELL_TOOLS, canonical_tool_name, shell_command, shell_kind,
)
from lncontextservice.surface.response_envelope import surface_object_of

COMMITS = frozenset(
    {
        "commit_draft",
        "modify_and_commit_draft",
        "commit_draft_as_verdict",
        "modify_and_commit_draft_as_verdict",
        # 명사·컨셉의 다듬은 확정.
        "modify_and_commit_noun_draft",
        "modify_and_commit_concept_draft",
    }
)
READS = frozenset(
    {
        "get_nodes",
        "retrieve_nodes",
        "get_subtree",
        "get_unresolved_leaves",
        "get_links_around_nodes",
        "get_changelog_of_node",
        "get_node_revision",
        "get_changelog_during_period",
        "get_upstream_report",
        "get_work_chain_omitting_bodies_in_context",
    }
)
EDIT_TOOLS = frozenset(
    {
        "Edit",
        "Write",
        "MultiEdit",
        "NotebookEdit",
        "apply_patch",
        "functions.apply_patch",
        "write_file",
        "patch",
    }
)
# SHELL_TOOLS lives in tool_compat — file observation and this gate share one list.


def record_name(name: str, *, native: bool = False) -> str:
    for prefix in ("mcp__ln_context__", "mcp__ln-context__"):
        if name.startswith(prefix):
            return name[len(prefix) :]
    return name if native else ""


def record_outcome(name: str, value: Any, *, native: bool = False) -> str | None:
    """ln-context 도구 응답의 판정 — ``record``·``read``·``candidate``(대상 밖이면 ``None``).

    응답 그릇(JSON 문자열·``{"content": [블록 하나]}`` 봉투·Claude Code 의 내용 블록
    열)은 :func:`~lncontextservice.surface.response_envelope.surface_object_of` 가 벗긴다.
    그 함수가 표면 객체를 못 꺼내면 후보이고, 꺼낸 객체 위에서
    이 함수는 제 판정만 한다 — ``ok`` 가 참이고 ``result`` 가 사전이며, 확정 문이면
    ``result.node_no`` 가 양의 정수일 때 기록이다. 맨 겉 봉투가 ``isError`` 를 켰으면
    안을 보지 않고 후보다.
    """
    operation = record_name(name, native=native)
    if operation not in COMMITS | READS:
        return None
    if isinstance(value, Mapping) and value.get("isError"):
        return "candidate"
    surface = surface_object_of(value)
    if surface is None or surface.get("isError") or surface.get("ok") is not True:
        return "candidate"
    result = surface.get("result")
    if not isinstance(result, dict):
        return "candidate"
    if operation in COMMITS:
        number = result.get("node_no")
        return "record" if type(number) is int and number > 0 else "candidate"
    return "read"


def write_intent(tool: str, inputs: Mapping[str, Any]) -> bool:
    """PreToolUse 의 쓰기 의도 — 준비 게이트가 이것으로 쓰기를 가린다.

    도구 이름은 호스트 별칭을 접어 읽고, 셸 방언은 명시된 ``tool_input.shell`` 만
    본다. PowerShell 이면 리터럴 Set/Add-Content 가 쓰기다. 셸 칸이 없으면 지금까지처럼
    POSIX 로 읽는다 — Hermes ``terminal``·POSIX Codex ``exec_command`` 가 그 꼴로 오고,
    Windows Codex 는 진입점의 ``--default-shell`` 이 칸을 먼저 채운다.
    """
    tool = canonical_tool_name(tool)
    if tool in EDIT_TOOLS:
        return True
    if tool not in SHELL_TOOLS:
        return False
    try:
        command = shell_command(inputs)
        if "shell" in inputs:
            kind = shell_kind(tool, inputs)
            if kind == "powershell":
                return parse_content_command(command).writing
            if kind != "posix":
                return False
    except ValueError:
        return False
    # Restrict to literal commands. Arbitrary interpreters/expansions are unknown.
    if any(c in command for c in "\n\r$`"):
        return False
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|<>")
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:
        return False
    if not words:
        return False
    # Compound commands and redirects require execution evidence we do not have.
    if any(word in {";", "&&", "||", "|", "&", "<", ">", ">>"} for word in words):
        return False
    executable = words[0].rsplit("/", 1)[-1]
    if executable in {
        "touch",
        "mkdir",
        "rmdir",
        "rm",
        "mv",
        "cp",
        "install",
        "chmod",
        "chown",
        "truncate",
        "tee",
    }:
        return len(words) > 1 and not any(
            word in {"--help", "--version"} for word in words[1:]
        )
    return (
        executable == "git"
        and len(words) > 1
        and words[1]
        in {
            "add",
            "commit",
            "mv",
            "rm",
            "apply",
            "cherry-pick",
            "merge",
            "rebase",
            "reset",
            "restore",
            "checkout",
            "switch",
        }
    )
