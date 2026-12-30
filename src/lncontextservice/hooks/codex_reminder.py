"""Codex 상기의 명령 진입점."""

from lncontextservice.hooks.reminder_hook import main
from lncontextservice.hooks.tool_compat import default_shell_argument

if __name__ == "__main__":
    raise SystemExit(main("codex", default_shell=default_shell_argument()))
