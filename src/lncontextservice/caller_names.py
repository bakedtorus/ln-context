"""caller_names — how a caller key is spelled.

A caller key is «<namespace>:<host session id>», with «/agent:<id>» appended for a sub-agent. The hooks, the MCP server
and the Hermes plugin all form and read keys with these names, so one host session is the same caller on every door.

Module boundary: constants only.
"""

from __future__ import annotations

AGY_NAMESPACE = "agy"
CLAUDE_NAMESPACE = "claude"
CODEX_NAMESPACE = "codex"
HERMES_NAMESPACE = "hermes"
# The joint between a session key and its sub-agent id: «claude:<session>/agent:<agent id>».
AGENT_KEY_INFIX = "/agent:"

__all__ = ["AGENT_KEY_INFIX", "AGY_NAMESPACE", "CLAUDE_NAMESPACE", "CODEX_NAMESPACE", "HERMES_NAMESPACE"]
