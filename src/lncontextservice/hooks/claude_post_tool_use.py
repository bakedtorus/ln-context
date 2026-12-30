"""Claude Code 의 PostToolUse 명령 진입점 — 호스트 이름만 대고 공통 조립기를 부른다."""

from lncontextservice.hooks.post_tool_dispatch import dispatch

if __name__ == "__main__":
    raise SystemExit(dispatch("claude"))
