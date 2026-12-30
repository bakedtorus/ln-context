"""Codex 의 PostToolUse 명령 진입점 — 호스트 이름만 대고 공통 조립기를 부른다."""

from lncontextservice.hooks.post_tool_dispatch import dispatch
from lncontextservice.hooks.tool_compat import default_shell_argument

if __name__ == "__main__":
    raise SystemExit(dispatch("codex", default_shell=default_shell_argument()))
