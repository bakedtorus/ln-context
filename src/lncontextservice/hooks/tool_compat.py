"""Host spelling and shell selection; never guess a dialect from command text.

File observation and the write-preparation gate read one tool call through this
module so they cannot disagree about it: only the exact ``functions.`` aliases a
host is seen to send are folded, ``cmd``/``command`` must agree, and the shell
dialect comes from ``tool_input.shell`` or the Codex entry's ``--default-shell``.
"""

from __future__ import annotations

import argparse
from typing import Any, Mapping, Sequence

ALIASES = {
    "functions.apply_patch": "apply_patch",
    "functions.exec_command": "exec_command",
}
SHELL_TOOLS = frozenset({"Bash", "exec_command", "functions.exec_command", "terminal"})


def canonical_tool_name(name: str) -> str:
    # Do not strip arbitrary namespaces (in particular, MCP server names).
    return ALIASES.get(name, name)


def is_shell_tool(name: str) -> bool:
    return canonical_tool_name(name) in SHELL_TOOLS


def shell_command(inputs: Mapping[str, Any]) -> str:
    values = [inputs[key] for key in ("cmd", "command") if key in inputs]
    if (
        not values
        or any(not isinstance(value, str) for value in values)
        or any(value != values[0] for value in values)
        or not values[0].strip()
        or len(values[0]) > 100000
    ):
        raise ValueError("Missing, conflicting or oversized shell command")
    return values[0]


def shell_kind(tool: str, inputs: Mapping[str, Any]) -> str:
    if "shell" not in inputs:
        # Preserve the legacy/Claude Bash default. The Codex entry supplies
        # its explicit machine default first: Codex also names PowerShell Bash.
        return "posix" if canonical_tool_name(tool) == "Bash" else "unknown"
    shell = inputs["shell"]
    if not isinstance(shell, str):
        return "unknown"
    name = shell.replace("\\", "/").rsplit("/", 1)[-1].lower()
    if name in {"powershell", "powershell.exe", "pwsh", "pwsh.exe"}:
        return "powershell"
    if name in {"bash", "bash.exe", "sh", "sh.exe", "zsh", "dash"}:
        return "posix"
    return "unknown"


def default_shell_argument(argv: Sequence[str] | None = None) -> str:
    """Only the Codex command entry points accept this deployment setting."""
    parser = argparse.ArgumentParser(description="ln-context Codex hook")
    parser.add_argument(
        "--default-shell", default="",
        choices=("powershell", "pwsh", "bash", "sh", "zsh", "dash"),
        help="dialect for Codex Bash/exec_command when tool_input.shell is absent",
    )
    return parser.parse_args(argv).default_shell
