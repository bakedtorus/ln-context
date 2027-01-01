"""hook_wiring_check — at ``initialize``, tell the agent first when this directory's ln-context hooks are missing.

Without the hooks ln-context cannot tie calls to the session, so the elision of
bodies shown once is off, and the session supply, the file observation and the record reminders do not run. That used
to surface only as a quiet notice to the agent; here the server checks the wiring when the host opens the
connection, and when something is missing it puts a paragraph in front of the instructions that tells the agent to
tell the user before anything else, and logs an error.

★**The host is read from ``clientInfo.name``**: a name that contains ``claude`` is Claude Code (the user
settings, ``--global`` groups), one that contains ``codex`` is Codex, and one that contains ``antigravity`` is
Antigravity (its app, CLI and IDE name themselves differently).
The matching host's global hooks are checked.

★**A file that cannot be read is said as such** («could not be checked»), never as «missing». A check that raises does
not break the handshake: it puts a «could not be checked» paragraph with the error and logs the error.

Module boundary: the judgement is :mod:`~lncontextservice.installer.hook_presence` (which reads «ours» from the
wiring tables). The server holds this object through one seam (``McpServer(hook_check=…)``, and the bridge's
``StdioBridge(hook_check=…)``) and :func:`~lncontextservice.surface.mcp_server.main` builds it with the working
directory, the home and the Codex configuration directory as arguments. Taking the seam out leaves the handshake as it
was.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Mapping, Optional

from lncontext.interface_text import text
from lncontextservice.caller_names import AGY_NAMESPACE, CLAUDE_NAMESPACE, CODEX_NAMESPACE
from lncontextservice.hooks.agy_response_spool import PRE_INVOCATION_UNREADABLE

if TYPE_CHECKING:
    from lncontextservice.installer.hook_presence import AgyHookPresence, HookPresence

logger = logging.getLogger(__name__)

# 판정 잎은 함수 안에서 늦게 읽는다 — 설치기의 배선 표(wiring_intent)가 이미 mcp_server 를 import 하므로, 이 모듈이
# 모듈 머리에서 설치기를 물면 mcp_server → 이 모듈 → 배선 표 → mcp_server 순환이 선다. 의존의 뜻(이 모듈이 판정 잎을
# 부른다)은 그대로이고, 판정 잎은 이 모듈을 부르지 않는다.
HOST_CLAUDE = CLAUDE_NAMESPACE
HOST_CODEX = CODEX_NAMESPACE

# 사람이 읽는 호스트 이름 — 경고 문단에만 실린다.
HOST_NAMES = {AGY_NAMESPACE: "Antigravity", HOST_CLAUDE: "Claude Code", HOST_CODEX: "Codex"}
# 훅은 사용자 설정에 서므로 어느 자리에서 전역 설치기를 돌려도 같다.
ANY_DIRECTORY = "any directory"


def host_of(client_name: str) -> Optional[str]:
    """``clientInfo.name`` → 판정할 호스트, 모르는 클라이언트는 ``None``."""
    lowered = client_name.lower()
    if "antigravity" in lowered:
        return AGY_NAMESPACE
    if "claude" in lowered:
        return HOST_CLAUDE
    if "codex" in lowered:
        return HOST_CODEX
    return None


def client_name_of(message: Mapping[str, Any]) -> str:
    """``initialize`` 요청의 ``params.clientInfo.name`` — 없으면 빈 문자열."""
    params = message.get("params")
    if not isinstance(params, Mapping):
        return ""
    info = params.get("clientInfo")
    if not isinstance(info, Mapping):
        return ""
    name = info.get("name")
    return name if isinstance(name, str) else ""


def with_warning(instructions: str, warning: str) -> str:
    """경고 문단을 instructions 맨 앞에 — 경고가 없으면 instructions 그대로(바이트 동일)."""
    if not warning:
        return instructions
    return f"{warning}\n\n{instructions}" if instructions else warning


@dataclass(frozen=True)
class HookWiringCheck:
    """한 연결의 훅 배선 검사 — 자리는 전부 인자다.

    *place* 는 호스트가 서버를 띄운 디렉터리(Claude Code 의 프로젝트), *home* 은 사용자 설정의 홈, *codex_home* 은
    Codex 설정 디렉터리(못 정했으면 ``None``), *global_command* 는 고치는 전역 설치기 줄이다
    (:class:`~lninstallbase.locations.InstallerLocations` 의 전역 명령).
    """

    place: Path
    home: Path
    codex_home: Optional[Path]
    global_command: str

    def warning(self, client_name: str) -> str:
        """그 클라이언트에 실을 경고 문단 — 다 서 있거나 모르는 클라이언트면 빈 문자열."""
        host = host_of(client_name)
        if host is None:
            logger.debug("hook wiring check — client %r is not a host this check knows; not checked", client_name)
            return ""
        host_name = HOST_NAMES[host]
        # 두 호스트의 훅이 모두 사용자 설정에 서므로 고치는 명령은 전역 설치기다.
        installer_command, fix_place = self.global_command, ANY_DIRECTORY
        try:
            presence = self._presence(host)
        except Exception as failed:  # noqa: BLE001 — 악수를 깨지 않되 크게 남기고 문단으로 말한다.
            logger.error("hook wiring check — %s hooks for %s could not be checked: %s", host_name, self.place, failed,
                         exc_info=True)
            return text("hook.wiring_missing.unchecked", host_name=host_name, place=str(self.place),
                        error=f"{type(failed).__name__}: {failed}")
        if presence.missing_events and not presence.unread:
            logger.error(
                "hook wiring check — %s hooks are not wired for %s: missing %s in %s; the session cannot be bound, "
                "so elision, supply, observation and reminders are off — the instructions now tell the agent to "
                "tell the user", host_name, self.place, list(presence.missing_events),
                [str(path) for path in presence.read_paths],
            )
            return text(
                "hook.wiring_missing.notice", host_name=host_name, place=str(self.place),
                events=", ".join(presence.missing_events), files=", ".join(str(p) for p in presence.read_paths),
                installer_command=installer_command, fix_place=fix_place,
            )
        if presence.unread:
            unread = "; ".join(f"{one.path} ({one.reason})" for one in presence.unread)
            logger.error("hook wiring check — %s hooks for %s could not be checked: %s", host_name, self.place, unread)
            return text(
                "hook.wiring_missing.unread", host_name=host_name, place=str(self.place), unread=unread,
                installer_command=installer_command, fix_place=fix_place,
            )
        logger.info("hook wiring check — %s hooks are wired for %s", host_name, self.place)
        return ""

    def agy_pre_invocation_state(self) -> str:
        """What ``hooks.json`` under ``self.home`` says of ``PreInvocation`` now — a check that cannot run
        is a file that cannot be read."""
        try:
            return self.agy_presence().pre_invocation_state
        except Exception as failed:  # noqa: BLE001 — the answer is delivered either way
            logger.warning("hook wiring check — Antigravity's PreInvocation could not be checked: %s", failed)
            return PRE_INVOCATION_UNREADABLE

    def agy_presence(self) -> "AgyHookPresence":
        """Antigravity's hooks under ``self.home`` as they stand now; a check that cannot run raises."""
        from lncontextservice.installer import hook_presence

        return hook_presence.agy_presence(self.home)

    def _presence(self, host: str) -> "HookPresence":
        from lncontextservice.installer import hook_presence

        if host == AGY_NAMESPACE:
            return self.agy_presence()
        if host == HOST_CLAUDE:
            return hook_presence.claude_user_presence(self.home)
        if self.codex_home is None:
            raise ValueError("the Codex configuration directory could not be settled (CODEX_HOME)")
        return hook_presence.codex_presence(self.codex_home)


__all__ = ["ANY_DIRECTORY", "HOST_NAMES", "HookWiringCheck", "client_name_of", "host_of", "with_warning"]
