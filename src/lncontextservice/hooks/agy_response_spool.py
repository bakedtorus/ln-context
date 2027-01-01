"""Session-scoped atomic spool bridging >7KB agy MCP responses to PreInvocation injectSteps.

When an Antigravity session with ``PreInvocation`` wired calls one of the seven essential
ln-context tools and the serialized MCP response exceeds :data:`SPOOL_THRESHOLD_BYTES` (7,000B),
the local stdio MCP surface writes a lossless structured-text rendering into
``~/.ln-context-profiles/oss/agy_spool/<safe_session_id>/`` using monotonic sequence filenames and atomic
replacement (``lnportableio.replacing_file.replace_bytes``, mode 0600), and returns a slim
envelope carrying ``delivered_via: "agy_pre_invocation_inject"``. The immediately following
``PreInvocation`` hook atomically consumes and deletes all pending spool files in order and
injects them inline as ``injectSteps`` ``systemMessage`` steps.

Every ``PreInvocation`` also leaves a readiness marker (:data:`PRE_INVOCATION_MARKER_NAME`) in its session's spool
directory, whether or not anything was spooled. The marker proves that the hook runs for this session.
The spool stands only when a reader does: ``hooks.json`` names a ``PreInvocation`` command (ours, a wrapper
the wiring check does not know, or a file that cannot be read) *and* a fresh marker exists. A command that never ran and
a marker left behind by a hook that was taken out both leave the answer whole.

All failures fail open: if ``PreInvocation`` is not named or not observed, the session id is missing, or writing
to the spool fails, the full original MCP response is returned untouched, and a warning names the session and reason.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
import stat
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol

from lncontextservice.hooks.agy_response_render import (
    BRIDGE_TOOLS,
    DELIVERED_VIA_TAG,
    SPOOL_STEP_MAX_CHARS,
    build_slim_envelope,
    render_tool_response_text,
    split_into_steps,
)
from lncontextservice.hooks.antigravity_compaction import STATE_LOCK_TIMEOUT_SECONDS
from lncontextservice.hooks.hook_journal import HookJournal
from lnportableio.binary_file import DEFAULT_FILE_MODE
from lnportableio.file_lock import exclusive_file_lock
from lnportableio.replacing_file import DURABILITY_NONE, replace_bytes
from lnprofilehome.profile_place import edition_root

logger = logging.getLogger(__name__)

SPOOL_THRESHOLD_BYTES = 7_000
SPOOL_STALE_SECONDS = 3_600
SPOOL_VERSION = 1
SPOOL_LOCK_TIMEOUT_SECONDS = STATE_LOCK_TIMEOUT_SECONDS
SPOOL_DIR_NAME = "agy_spool"
PRE_INVOCATION_MARKER_NAME = ".pre_invocation_ready"
# Why an answer that should have been spooled was returned whole — what *on_fail_open* is told.
FAIL_OPEN_WRITE = "spool_write_failed"
FAIL_OPEN_SLIM = "slim_envelope_oversized"
# What ``hooks.json`` says of the ``PreInvocation`` hook that would read the spool. An unreadable
# file is told apart from one without the hook: only the latter says that no reader stands.
PRE_INVOCATION_WIRED = "wired"
PRE_INVOCATION_UNRECOGNIZED = "unrecognized"
PRE_INVOCATION_ABSENT = "absent"
PRE_INVOCATION_UNREADABLE = "unreadable"
AGY_CONVERSATION_META_KEY = "antigravity.google/conversation_id"

_SAFE_SESSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class _AgyWiringProbe(Protocol):
    @property
    def home(self) -> Path: ...

    def agy_pre_invocation_state(self) -> str: ...


def default_spool_root(home: Path | None = None) -> Path:
    """Return ``<home>/.ln-context-profiles/oss/agy_spool`` (defaults to ``Path.home``)."""
    return edition_root(home) / SPOOL_DIR_NAME


def safe_session_dir_name(session_id: str) -> str:
    """Convert *session_id* into a filesystem-safe directory name without path traversal."""
    cleaned = session_id.strip()
    if _SAFE_SESSION_RE.match(cleaned) and ".." not in cleaned:
        return cleaned
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:32]


def session_spool_dir(session_id: str, spool_root: Path | None = None) -> Path | None:
    """Return the session-specific spool directory, or ``None`` when *session_id* is empty."""
    if not session_id or not session_id.strip():
        return None
    root = spool_root if spool_root is not None else default_spool_root()
    return root / safe_session_dir_name(session_id)


def _mark_pre_invocation(session_dir: Path, journal: HookJournal) -> None:
    """Leave the readiness marker of a ``PreInvocation`` that runs now; its mtime is the observed time.
    A failure is journalled and costs only the marker."""
    try:
        session_dir.mkdir(parents=True, exist_ok=True)
        replace_bytes(session_dir / PRE_INVOCATION_MARKER_NAME, b"ready\n", durability=DURABILITY_NONE,
                      mode=DEFAULT_FILE_MODE)
    except OSError as failed:
        journal.failure("agy PreInvocation readiness marker not written — continuing without it", failed)


def pre_invocation_observed(
    session_id: str,
    *,
    spool_root: Path | None = None,
    now: float | None = None,
    max_age: float = SPOOL_STALE_SECONDS,
) -> bool:
    """Whether a ``PreInvocation`` hook ran for *session_id* within *max_age* seconds. Reads only; an
    absent or unreadable marker is ``False``."""
    session_dir = session_spool_dir(session_id, spool_root)
    if session_dir is None:
        return False
    try:
        found = (session_dir / PRE_INVOCATION_MARKER_NAME).stat()
    except OSError:
        return False
    return stat.S_ISREG(found.st_mode) and found.st_mtime >= (time.time() if now is None else now) - max_age


def _next_sequence(session_dir: Path) -> int:
    highest = 0
    for entry in session_dir.glob("*.json"):
        head, _, _ = entry.name.partition("_")
        if head.isdigit():
            highest = max(highest, int(head))
    return highest + 1


def prune_stale_spools(spool_root: Path, *, now: float | None = None, max_age: float = SPOOL_STALE_SECONDS) -> int:
    """Remove abandoned spool files, readiness markers and empty session directories older than *max_age* seconds."""
    if not spool_root.is_dir():
        return 0
    cutoff = (time.time() if now is None else now) - max_age
    removed = 0
    for session_dir in list(spool_root.iterdir()):
        if not session_dir.is_dir():
            continue
        for entry in [*session_dir.glob("*.json"), session_dir / PRE_INVOCATION_MARKER_NAME]:
            try:
                if entry.stat().st_mtime < cutoff:
                    entry.unlink(missing_ok=True)
                    removed += 1
            except OSError:
                continue
        try:
            remaining = [p for p in session_dir.iterdir() if p.name != ".spool.lock"]
            if not remaining and session_dir.stat().st_mtime < cutoff:
                (session_dir / ".spool.lock").unlink(missing_ok=True)
                session_dir.rmdir()
        except OSError:
            continue
    return removed


def write_spooled_steps(
    session_id: str,
    tool_name: str,
    steps: tuple[str, ...],
    *,
    spool_root: Path | None = None,
) -> Path:
    """Atomically write *steps* to the next sequence file in *session_id*'s spool directory."""
    if not steps:
        raise ValueError("cannot spool an empty step tuple")
    root = spool_root if spool_root is not None else default_spool_root()
    session_dir = session_spool_dir(session_id, root)
    if session_dir is None:
        raise ValueError("session_id is required to write to the agy response spool")
    session_dir.mkdir(parents=True, exist_ok=True)
    lock_path = session_dir / ".spool.lock"
    now = time.time()
    with exclusive_file_lock(lock_path, timeout=SPOOL_LOCK_TIMEOUT_SECONDS):
        seq = _next_sequence(session_dir)
        filename = f"{seq:06d}_{time.time_ns()}_{secrets.token_hex(4)}.json"
        target = session_dir / filename
        document: dict[str, Any] = {"version": SPOOL_VERSION, "tool": tool_name, "created_at": now,
                                    "steps": list(steps)}
        payload = json.dumps(document, ensure_ascii=False).encode("utf-8") + b"\n"
        replace_bytes(target, payload, durability=DURABILITY_NONE, mode=DEFAULT_FILE_MODE)
    try:
        prune_stale_spools(root, now=now)
    except OSError:
        pass
    return target


def consume_spooled_steps(
    session_id: str,
    journal: HookJournal,
    *,
    spool_root: Path | None = None,
) -> tuple[str, ...]:
    """Atomically consume and delete all pending spooled steps for *session_id* in FIFO order.

    The readiness marker is written first, even when nothing is spooled. An empty spool is answered without the lock: a
    spool file appears in one rename, before the slim envelope that announces it is returned."""
    root = spool_root if spool_root is not None else default_spool_root()
    session_dir = session_spool_dir(session_id, root)
    if session_dir is None:
        return ()
    _mark_pre_invocation(session_dir, journal)
    collected = _consume_files(session_dir, journal) if any(session_dir.glob("*.json")) else ()
    try:
        prune_stale_spools(root)
    except OSError:
        pass
    return collected


def _consume_files(session_dir: Path, journal: HookJournal) -> tuple[str, ...]:
    """Read and delete the spool files of *session_dir* under its lock, in FIFO order; a failure gives none."""
    collected: list[str] = []
    try:
        lock_path = session_dir / ".spool.lock"
        with exclusive_file_lock(lock_path, timeout=SPOOL_LOCK_TIMEOUT_SECONDS):
            for entry in sorted(session_dir.glob("*.json")):
                try:
                    doc = json.loads(entry.read_bytes().decode("utf-8"))
                except (OSError, UnicodeDecodeError, ValueError) as broken:
                    journal.note(f"agy response spool file {entry.name} unreadable ({type(broken).__name__}) — dropped")
                    entry.unlink(missing_ok=True)
                    continue
                entry.unlink(missing_ok=True)
                raw_steps = doc.get("steps") if isinstance(doc, dict) else None
                if isinstance(raw_steps, list):
                    for step in raw_steps:
                        if isinstance(step, str) and step.strip():
                            collected.append(step)
    except Exception as failed:  # noqa: BLE001 — fail-open hook boundary
        journal.failure("agy response spool consume failed — continuing without spooled steps", failed)
        return ()
    return tuple(collected)


def _oversized_success(answer: Mapping[str, Any], threshold_bytes: int) -> tuple[str, Mapping[str, Any]] | None:
    """The text and the surface document of a successful answer over *threshold_bytes*, or ``None``."""
    rpc_result = answer.get("result")
    if not isinstance(rpc_result, Mapping) or rpc_result.get("isError"):
        return None
    blocks = rpc_result.get("content")
    if not isinstance(blocks, list) or not blocks or not isinstance(blocks[0], Mapping):
        return None
    raw_text = blocks[0].get("text")
    if not isinstance(raw_text, str) or len(raw_text.encode("utf-8")) <= threshold_bytes:
        return None
    try:
        surface = json.loads(raw_text)
    except ValueError:
        return None
    return (raw_text, surface) if isinstance(surface, Mapping) and surface.get("ok") is True else None


def maybe_spool_agy_jsonrpc_answer(
    message: Mapping[str, Any],
    answer: dict[str, Any],
    *,
    hook_check: _AgyWiringProbe | None,
    agy_session_id: str = "",
    spool_root: Path | None = None,
    threshold_bytes: int = SPOOL_THRESHOLD_BYTES,
    step_max_chars: int = SPOOL_STEP_MAX_CHARS,
    on_fail_open: Callable[[str, str], None] | None = None,
) -> dict[str, Any]:
    """Spool oversized (>7,000B) essential agy MCP responses and return a slim envelope.

    *agy_session_id* must be the conversation UUID verified as belonging to ``AGY_NAMESPACE``
    by the caller attribution layer (``McpServer``). Fail-open: returns
    *answer* untouched when caller is not attributed to agy, tool is outside :data:`BRIDGE_TOOLS`,
    response is an error/refusal or within *threshold_bytes*, ``PreInvocation`` is not named in ``hooks.json`` or
    not observed for the session, or spool writing fails. The last two leave a warning.
    *on_fail_open* hears the reason (:data:`FAIL_OPEN_WRITE`, :data:`FAIL_OPEN_SLIM`) and its detail when an answer
    meant for the spool is returned whole.
    """
    params = message.get("params")
    tool_name = str(params.get("name", "")) if isinstance(params, Mapping) else ""
    if tool_name not in BRIDGE_TOOLS:
        return answer
    session_id = agy_session_id.strip()
    oversized = _oversized_success(answer, threshold_bytes) if session_id else None
    if oversized is None:
        return answer
    raw_text, surface = oversized
    target_root = spool_root
    if target_root is None:
        target_root = default_spool_root(None if hook_check is None else hook_check.home)
    state = PRE_INVOCATION_ABSENT if hook_check is None else hook_check.agy_pre_invocation_state()
    unread_because = ""
    if state == PRE_INVOCATION_ABSENT:
        unread_because = "hooks.json names no PreInvocation hook"
    elif not pre_invocation_observed(session_id, spool_root=target_root):
        unread_because = f"PreInvocation was not observed for this session within {SPOOL_STALE_SECONDS} s"
    if unread_because:
        logger.warning("agy response not spooled for %s (session=%s, bytes=%d) — %s; returning full MCP response",
                       tool_name, session_id, len(raw_text.encode("utf-8")), unread_because)
        return answer
    try:
        rendered = render_tool_response_text(tool_name, surface)
        steps = split_into_steps(rendered, max_chars=step_max_chars)
        slim = build_slim_envelope(tool_name, surface, len(steps))
        slim_text = json.dumps(slim, ensure_ascii=False)
        if len(slim_text.encode("utf-8")) > threshold_bytes:
            # Drop verbose commit_calls or notices from slim envelope if ever oversized; keep full in spool.
            result_part = slim.get("result")
            if isinstance(result_part, dict):
                result_part.pop("commit_calls", None)
                result_part.pop("notice_kinds", None)
            slim_text = json.dumps(slim, ensure_ascii=False)
            if len(slim_text.encode("utf-8")) > threshold_bytes:
                logger.warning("agy response not spooled for %s (session=%s) — its slim envelope is over %d bytes; "
                               "returning full MCP response", tool_name, session_id, threshold_bytes)
                if on_fail_open is not None:
                    on_fail_open(FAIL_OPEN_SLIM, "")
                return answer
        write_spooled_steps(session_id, tool_name, steps, spool_root=target_root)
    except Exception as failed:  # noqa: BLE001 — fail-open: return full MCP response on spool fault
        logger.warning(
            "agy response spool failed for %s (session=%s) — returning full MCP response: %s",
            tool_name,
            session_id,
            failed,
        )
        if on_fail_open is not None:
            on_fail_open(FAIL_OPEN_WRITE, f"{type(failed).__name__}: {failed}")
        return answer
    logger.debug(
        "agy response spooled — tool=%s session=%s raw_bytes=%d slim_bytes=%d steps=%d",
        tool_name,
        session_id,
        len(raw_text.encode("utf-8")),
        len(slim_text.encode("utf-8")),
        len(steps),
    )
    new_result = dict(answer["result"])
    first, *rest = new_result["content"]
    new_result["content"] = [{**first, "text": slim_text}, *rest]
    rewritten = dict(answer)
    rewritten["result"] = new_result
    return rewritten


__all__ = [
    "AGY_CONVERSATION_META_KEY",
    "BRIDGE_TOOLS",
    "DELIVERED_VIA_TAG",
    "FAIL_OPEN_SLIM",
    "FAIL_OPEN_WRITE",
    "PRE_INVOCATION_ABSENT",
    "PRE_INVOCATION_MARKER_NAME",
    "PRE_INVOCATION_UNREADABLE",
    "PRE_INVOCATION_UNRECOGNIZED",
    "PRE_INVOCATION_WIRED",
    "SPOOL_STALE_SECONDS",
    "SPOOL_STEP_MAX_CHARS",
    "SPOOL_THRESHOLD_BYTES",
    "consume_spooled_steps",
    "default_spool_root",
    "maybe_spool_agy_jsonrpc_answer",
    "pre_invocation_observed",
    "prune_stale_spools",
    "safe_session_dir_name",
    "session_spool_dir",
    "write_spooled_steps",
]
