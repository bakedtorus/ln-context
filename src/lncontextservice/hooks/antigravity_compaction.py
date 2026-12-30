"""Antigravity compaction state tracking.

Tracks per-session transcript byte offsets, inodes, and CHECKPOINT step indices under
``artifactDirectoryPath/scratch/.ln_context_compaction_state.json`` (falling back to a
session-scoped file beside ``transcriptPath`` or a temp directory). All I/O uses atomic
replacement via :mod:`lnportableio.replacing_file` and fails open.
"""

from __future__ import annotations

import hashlib
import json
import logging
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from lncontextservice.hooks.hook_journal import HookJournal
from lncontextservice.hooks.hook_payload import HookPayload
from lnportableio.binary_file import DEFAULT_FILE_MODE
from lnportableio.file_lock import exclusive_file_lock
from lnportableio.replacing_file import DURABILITY_NONE, replace_bytes

logger = logging.getLogger(__name__)

STATE_FILE_NAME = ".ln_context_compaction_state.json"
FALLBACK_DIR_NAME = "ln_context_agy_hooks"
CHECKPOINT_TYPE = "CHECKPOINT"
CHECKPOINT_MARKER = b'"CHECKPOINT"'
STATE_VERSION = 1
COLD_START_MAX_STEP_GAP = 3
STATE_LOCK_TIMEOUT_SECONDS = 2.0


@dataclass(frozen=True)
class CompactionCheck:
    """Result of one PreInvocation incremental CHECKPOINT inspection."""

    compacted: bool
    checkpoint_step: int = -1
    cold_start: bool = False
    offset: int = 0


def _session_suffix(session_id: str) -> str:
    if not session_id:
        return ""
    return hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:16]


def _session_key(session_id: str) -> str:
    return session_id or "_default"


def state_file_path(artifact_dir: str, transcript_path: str, session_id: str) -> Path | None:
    """Return the session-scoped compaction state file path, or ``None`` when unidentifiable."""
    if artifact_dir:
        return Path(artifact_dir) / "scratch" / STATE_FILE_NAME
    if transcript_path:
        suffix = _session_suffix(session_id)
        name = f".ln_context_compaction_state.{suffix}.json" if suffix else STATE_FILE_NAME
        return Path(transcript_path).parent / name
    if session_id:
        suffix = _session_suffix(session_id)
        return Path(tempfile.gettempdir()) / FALLBACK_DIR_NAME / f"compaction_state.{suffix}.json"
    return None


def _is_valid_json_line(raw: bytes) -> bool:
    stripped = raw.strip()
    if not stripped:
        return True
    try:
        json.loads(stripped.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return False
    return True


def scan_transcript(
    transcript_path: str,
    start_offset: int,
    *,
    expected_inode: int | None = None,
) -> tuple[int, int, bool, int | None]:
    """Scan *transcript_path* from *start_offset* for CHECKPOINT rows.

    Rescans from byte 0 if the file shrank below *start_offset* or its inode changed
    (e.g. replaced via ``Path.replace`` with a same-size or larger file).
    Uses a raw bytes prefilter before JSON decoding so the PreInvocation critical path
    skips non-checkpoint chunks without parsing JSON.
    """
    if not transcript_path:
        return (0, -1, False, None)
    path = Path(transcript_path)
    if not path.is_file():
        return (0, -1, False, None)
    stat = path.stat()
    file_size = stat.st_size
    current_inode = stat.st_ino
    replaced = expected_inode is not None and current_inode != expected_inode
    offset = 0 if replaced or start_offset < 0 or file_size < start_offset else start_offset
    if not replaced and file_size == offset:
        return (offset, -1, False, current_inode)
    with path.open("rb") as stream:
        stream.seek(offset)
        chunk = stream.read()
    if chunk.endswith(b"\n"):
        complete = chunk
    else:
        last_newline = chunk.rfind(b"\n")
        tail = chunk[last_newline + 1 :]
        if _is_valid_json_line(tail):
            complete = chunk
        else:
            complete = chunk[: last_newline + 1] if last_newline >= 0 else b""
    next_offset = offset + len(complete)
    if CHECKPOINT_MARKER not in complete:
        return (next_offset, -1, False, current_inode)
    max_step = -1
    found = False
    for raw_line in complete.splitlines():
        if CHECKPOINT_MARKER not in raw_line:
            continue
        try:
            row = json.loads(raw_line.decode("utf-8", errors="replace"))
        except ValueError:
            continue
        if not isinstance(row, dict) or row.get("type") != CHECKPOINT_TYPE:
            continue
        step_index = row.get("step_index")
        if type(step_index) is int and step_index >= 0:
            found = True
            max_step = max(max_step, step_index)
    return (next_offset, max_step, found, current_inode)


def _read_sessions_map(path: Path, journal: HookJournal, label: str) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        parsed = json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as failed:
        journal.note(f"antigravity {label} unreadable ({type(failed).__name__}) — resetting")
        return {}
    if not isinstance(parsed, dict):
        journal.note(f"antigravity {label} malformed (not an object) — resetting")
        return {}
    sessions = parsed.get("sessions")
    if isinstance(sessions, dict):
        return dict(sessions)
    return {}


def _write_sessions_map(path: Path, sessions: dict[str, Any]) -> None:
    payload = json.dumps({"version": STATE_VERSION, "sessions": sessions}, ensure_ascii=False).encode("utf-8") + b"\n"
    replace_bytes(path, payload, durability=DURABILITY_NONE, mode=DEFAULT_FILE_MODE)


def _state_record(offset: int, last_step: int, inode: int | None) -> dict[str, Any]:
    record: dict[str, Any] = {"offset": offset, "last_checkpoint_step": last_step}
    if inode is not None:
        record["inode"] = inode
    return record


def _valid_state_entry(raw: Any) -> tuple[int, int, int | None] | None:
    if not isinstance(raw, dict):
        return None
    offset = raw.get("offset")
    last_step = raw.get("last_checkpoint_step")
    raw_inode = raw.get("inode")
    inode = raw_inode if type(raw_inode) is int and raw_inode >= 0 else None
    if type(offset) is int and offset >= 0 and type(last_step) is int and last_step >= -1:
        return (offset, last_step, inode)
    return None


def record_session_start(payload: HookPayload, journal: HookJournal) -> None:
    """Record initial transcript offset, inode, and max CHECKPOINT step_index at SessionStart."""
    transcript_path = payload.text("transcript_path")
    if not transcript_path:
        return
    path = state_file_path(payload.text("artifact_directory_path"), transcript_path, payload.session())
    if path is None:
        return
    session_key = _session_key(payload.session())
    try:
        offset, max_step, _found, inode = scan_transcript(transcript_path, 0)
        path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = path.with_name(f"{path.name}.lock")
        with exclusive_file_lock(lock_path, timeout=STATE_LOCK_TIMEOUT_SECONDS):
            sessions = _read_sessions_map(path, journal, "compaction state")
            sessions[session_key] = _state_record(offset, max_step, inode)
            _write_sessions_map(path, sessions)
        logger.debug(
            "antigravity session start baseline — session=%s offset=%d inode=%s max_checkpoint=%d",
            session_key,
            offset,
            inode,
            max_step,
        )
    except Exception as failed:  # noqa: BLE001 — fail-open hook boundary
        journal.failure("antigravity compaction baseline could not be recorded — continuing", failed)


def check_and_advance_compaction(payload: HookPayload, journal: HookJournal) -> CompactionCheck:
    """Detect a new CHECKPOINT step incrementally and advance state atomically before supply."""
    transcript_path = payload.text("transcript_path")
    if not transcript_path:
        return CompactionCheck(False)
    transcript_file = Path(transcript_path)
    if not transcript_file.is_file():
        return CompactionCheck(False)
    path = state_file_path(payload.text("artifact_directory_path"), transcript_path, payload.session())
    if path is None:
        return CompactionCheck(False)
    session_key = _session_key(payload.session())
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = path.with_name(f"{path.name}.lock")
        with exclusive_file_lock(lock_path, timeout=STATE_LOCK_TIMEOUT_SECONDS):
            sessions = _read_sessions_map(path, journal, "compaction state")
            existing = _valid_state_entry(sessions.get(session_key))
            if existing is None:
                next_offset, max_step, found, inode = scan_transcript(transcript_path, 0)
                initial_steps = payload.integer("initial_num_steps")
                adopted = (
                    found
                    and max_step >= 0
                    and initial_steps is not None
                    and 0 <= (initial_steps - max_step) <= COLD_START_MAX_STEP_GAP
                )
                sessions[session_key] = _state_record(next_offset, max_step, inode)
                _write_sessions_map(path, sessions)
                return CompactionCheck(
                    compacted=adopted,
                    checkpoint_step=max_step if adopted else -1,
                    cold_start=True,
                    offset=next_offset,
                )
            last_offset, last_checkpoint, last_inode = existing
            stat = transcript_file.stat()
            replaced = last_inode is not None and stat.st_ino != last_inode
            if not replaced and stat.st_size == last_offset:
                return CompactionCheck(False, offset=last_offset)
            next_offset, max_step, found, current_inode = scan_transcript(
                transcript_path, last_offset, expected_inode=last_inode
            )
            compacted = found and max_step > last_checkpoint
            new_checkpoint = max_step if compacted else last_checkpoint
            if (
                next_offset != last_offset
                or new_checkpoint != last_checkpoint
                or current_inode != last_inode
            ):
                sessions[session_key] = _state_record(next_offset, new_checkpoint, current_inode)
                _write_sessions_map(path, sessions)
            return CompactionCheck(
                compacted=compacted,
                checkpoint_step=max_step if compacted else -1,
                cold_start=False,
                offset=next_offset,
            )
    except Exception as failed:  # noqa: BLE001 — fail-open hook boundary
        journal.failure("antigravity compaction check failed — continuing without injection", failed)
        return CompactionCheck(False)
