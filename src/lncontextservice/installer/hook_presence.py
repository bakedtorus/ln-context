"""hook_presence — which of our hook events are missing from a host's settings.

Two places ask this: the MCP server at ``initialize`` (:mod:`~lncontextservice.surface.hook_wiring_check`), and the
project layer for the other worktrees of the same repository (:mod:`~lncontextservice.installer.project_layer`). Both
read the answer here, and this module reads "ours" from the two placement tables that write the wiring —
:data:`~lncontextservice.installer.claude_hook_wiring.PLACEMENTS` and
:data:`~lncontextservice.installer.codex_hook_wiring.PLACEMENTS` — through their ``owns``. Nothing here names a hook
module or an event again: an event added to a table is checked the day it is added.

★**A missing hook is judged across every file the host reads.** Claude Code runs the hooks of the project's
``settings.json``, its ``settings.local.json`` and the user's ``settings.json`` together, so an event counts as present
when any of them carries our group for it. Codex reads the user's ``hooks.json``.

★**A file that cannot be read is not a missing hook.** An absent file is an empty document (nothing is wired there);
a file that exists but cannot be read or is not a JSON object is reported apart, as unread, so the caller says «could
not be checked» instead of «is missing».

Module boundary: the judgement (:func:`missing_events`) is pure — it takes documents. The readers take every path as
an argument and read neither the working directory, the home nor the environment.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, List, Mapping, Optional, Protocol, Sequence, Tuple

from lninstallbase.host_places import CODEX_HOOKS_NAME, default_claude_settings
from lncontextservice.hooks.agy_response_spool import PRE_INVOCATION_UNREADABLE
from lncontextservice.installer import claude_hook_wiring, codex_hook_wiring
from lncontextservice.installer.hook_gate import GLOBAL_FLAG
from lncontextservice.installer.wiring_intent import LAUNCHER_NAME
from lncontextservice.caller_names import AGY_NAMESPACE, CLAUDE_NAMESPACE, CODEX_NAMESPACE
from lnportableio.text_file import read_text

logger = logging.getLogger(__name__)

HOOKS_KEY = "hooks"

# The two hosts this module judges — the values the callers pass, read from the one place host names live.
HOST_CLAUDE = CLAUDE_NAMESPACE
HOST_CODEX = CODEX_NAMESPACE


class _Placement(Protocol):
    @property
    def event(self) -> str: ...

    def owns(self, group: Any) -> bool: ...

    @property
    def legacy(self) -> Sequence["_Placement"]: ...


def _carried(placement: _Placement, groups: Sequence[Any]) -> bool:
    """A group of ours stands for this placement — its current form or a form it absorbed (``legacy``).

    An older wiring the installer would upgrade in place still runs our hooks, so it is not «missing».
    """
    forms = (placement, *placement.legacy)
    return any(form.owns(group) for form in forms for group in groups)


@dataclass(frozen=True)
class UnreadSettings:
    """A settings file that exists but could not be judged — its path and why."""

    path: Path
    reason: str


@dataclass(frozen=True)
class HookPresence:
    """The answer for one host at one place: the events none of the files carry, and the files not read."""

    host: str
    missing_events: Tuple[str, ...]
    unread: Tuple[UnreadSettings, ...]
    read_paths: Tuple[Path, ...]

    def complete(self) -> bool:
        """Every event is wired and every file was read."""
        return not self.missing_events and not self.unread


@dataclass(frozen=True)
class AgyHookPresence(HookPresence):
    """Antigravity's answer, with what its file says of ``PreInvocation``: one of the ``PRE_INVOCATION_*`` states of
    :mod:`~lncontextservice.hooks.agy_response_spool`."""

    pre_invocation_state: str


def _placements(host: str) -> Sequence[_Placement]:
    if host == HOST_CLAUDE:
        return claude_hook_wiring.PLACEMENTS
    if host == HOST_CODEX:
        return codex_hook_wiring.PLACEMENTS
    raise ValueError(f"unknown host {host!r} — expected {HOST_CLAUDE!r} or {HOST_CODEX!r}")


def _global_form(group: Any) -> bool:
    """그룹의 핸들러가 ``ln-context-hook --global …`` 로 부르는가 — 사용자 훅의 꼴."""
    handlers = group.get(HOOKS_KEY) if isinstance(group, Mapping) else None
    mark = f"{LAUNCHER_NAME} {GLOBAL_FLAG} "
    return isinstance(handlers, list) and any(
        isinstance(handler, Mapping) and isinstance(handler.get("command"), str) and handler["command"].startswith(mark)
        for handler in handlers
    )


def missing_events(host: str, documents: Iterable[Mapping[str, Any]], *, global_form: bool = False) -> Tuple[str, ...]:
    """The events of *host*'s placement table that no document carries a group of ours for, in table order.

    The documents are read together: a group of ours in any of them covers its event. With *global_form* only a
    group written as ``ln-context-hook --global …`` counts — the launcher ends any other command.
    """
    groups_by_event: dict[str, List[Any]] = {}
    for document in documents:
        hooks = document.get(HOOKS_KEY)
        if not isinstance(hooks, Mapping):
            continue
        for event, groups in hooks.items():
            if isinstance(groups, list):
                groups_by_event.setdefault(str(event), []).extend(groups)
    missing: List[str] = []
    for placement in _placements(host):
        if placement.event in missing:
            continue
        groups = groups_by_event.get(placement.event, [])
        if global_form:
            groups = [group for group in groups if _global_form(group)]
        if not _carried(placement, groups):
            missing.append(placement.event)
    return tuple(missing)


def _document(path: Path) -> Tuple[Optional[Mapping[str, Any]], Optional[UnreadSettings]]:
    """One settings file → its document, an empty one when absent, or the reason it could not be read."""
    if not path.exists():
        return {}, None
    try:
        parsed = json.loads(read_text(path))
    except (OSError, UnicodeDecodeError, ValueError) as failed:
        return None, UnreadSettings(path, f"{type(failed).__name__}: {failed}")
    if not isinstance(parsed, Mapping):
        return None, UnreadSettings(path, f"the top level is {type(parsed).__name__}, not an object")
    return parsed, None


def presence_in(host: str, paths: Sequence[Path], *, global_form: bool = False) -> HookPresence:
    """Read *paths* (the files *host* reads its hooks from) and judge them together."""
    documents: List[Mapping[str, Any]] = []
    unread: List[UnreadSettings] = []
    for path in paths:
        document, failure = _document(path)
        if failure is not None:
            unread.append(failure)
            logger.warning("hook presence — %s could not be read: %s", failure.path, failure.reason)
        elif document is not None:
            documents.append(document)
    missing = missing_events(host, documents, global_form=global_form)
    logger.debug("hook presence — host=%s missing=%s unread=%d paths=%s", host, list(missing), len(unread),
                 [str(path) for path in paths])
    return HookPresence(host, missing, tuple(unread), tuple(paths))


def claude_settings_paths(project: Path, home: Path) -> Tuple[Path, ...]:
    """The files Claude Code reads hooks from for *project*: the project's two and the user's one."""
    return (
        claude_hook_wiring.default_project_settings(project),
        claude_hook_wiring.local_project_settings(project),
        default_claude_settings(home),
    )


def claude_presence(project: Path, home: Path) -> HookPresence:
    """Our Claude Code hooks at *project*, the user's settings under *home* included."""
    return presence_in(HOST_CLAUDE, claude_settings_paths(project, home))


def claude_user_presence(home: Path) -> HookPresence:
    """Our Claude Code hooks where they stand now — the user settings, in the ``--global`` form."""
    return presence_in(HOST_CLAUDE, (default_claude_settings(home),), global_form=True)


def agy_presence(home: Path) -> AgyHookPresence:
    """Our Antigravity hooks in the user's ``hooks.json`` under *home*."""
    from lncontextservice.installer import agy_wiring

    path = agy_wiring.config_dir(home) / agy_wiring.HOOK_FILE
    document, error = _document(path)
    held = dict(document or {})
    state = PRE_INVOCATION_UNREADABLE if error else agy_wiring.pre_invocation_state(held)
    return AgyHookPresence(AGY_NAMESPACE, agy_wiring.missing_hooks(held), (error,) if error else (), (path,), state)


def codex_presence(codex_home: Path) -> HookPresence:
    """Our Codex hooks in the user's ``hooks.json`` under *codex_home* (the Codex configuration directory)."""
    return presence_in(HOST_CODEX, (codex_home / CODEX_HOOKS_NAME,))


__all__ = [
    "AgyHookPresence",
    "HOST_CLAUDE",
    "HOST_CODEX",
    "HookPresence",
    "UnreadSettings",
    "claude_presence",
    "claude_user_presence",
    "claude_settings_paths",
    "codex_presence",
    "missing_events",
    "presence_in",
]
