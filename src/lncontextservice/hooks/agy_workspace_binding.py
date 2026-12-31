"""agy_workspace_binding — which store an Antigravity conversation works on, and where that is written down.

The Antigravity app runs one MCP server for every conversation, in a directory that is no project. Only the hooks are
told the folders of a conversation (``cwd`` and ``workspacePaths``); the MCP server is told the conversation id alone.
So the hook writes the folders down here and the server reads them back by the id, and both choose the store with the
one function :func:`resolve_workspace_store`.

* **The choice** (:func:`resolve_workspace_store`) looks at ``cwd`` first. A store found from it is the one, and a
  place a person has to look at first stops the choice there. Without a ``cwd``, or with one that simply has no store,
  each workspace folder is looked up: one store is taken, several are refused as ambiguous, none is an absence. Folders
  that lead to the same store file (worktrees, redirects, another spelling of one folder's name) count once.
* **The record** is one file per conversation, ``<runtime root>/agy_workspaces/<safe id>.json``, replaced whole in one
  rename. Two conversations never write the same file, so there is no lock; the next hook of the conversation writes
  it again, so there is no ``fsync``. A record nobody renewed for a day is removed.

Module boundary: this module judges and stores. It reads no process environment (the runtime root is an argument) and
builds no refusal; the hook and the MCP server each say the outcome in their own way.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from lncontext.store.store_discovery import (
    ABSENT_MULTIPLE_WORKSPACE_STORES,
    ABSENT_NO_WORKSPACE,
    ABSENT_WORKSPACE_UNRECORDED,
    StoreResolution,
    discover_store,
)
from lncontextservice.hooks.agy_response_spool import safe_session_dir_name
from lnportableio.binary_file import DEFAULT_FILE_MODE
from lnportableio.replacing_file import DURABILITY_NONE, replace_bytes
from lnportableio.text_file import ENCODING, read_text

logger = logging.getLogger(__name__)

BINDING_DIRECTORY_NAME = "agy_workspaces"
BINDING_VERSION = 1
BINDING_STALE_SECONDS = 86_400
_DIRECTORY_MODE = 0o700
# The record itself and the temporary file an interrupted replacement can leave.
_PRUNED_SUFFIXES = (".json", ".tmp")

CHOICE_FOUND = "found"
CHOICE_AMBIGUOUS = "ambiguous"
CHOICE_ABSENT = "absent"
CHOICE_NO_WORKSPACE = "no_workspace"


@dataclass(frozen=True)
class WorkspaceBinding:
    """The folders the host last named for one conversation."""

    conversation_id: str
    cwd: str
    workspace_paths: Tuple[str, ...]
    root_conversation_id: str
    updated_at: float

    def names_a_folder(self) -> bool:
        return bool(self.cwd.strip()) or any(path.strip() for path in self.workspace_paths)


@dataclass(frozen=True)
class WorkspaceCandidate:
    """One store of a conversation's folders and the first folder that led to it."""

    folder: str
    database_path: str


@dataclass(frozen=True)
class WorkspaceStoreChoice:
    """The outcome of one choice: ``found``, ``ambiguous``, ``absent`` or ``no_workspace``.

    *resolution* is the discovery the outcome rests on; its statement names the folder, the cause and what to do. Only
    ``no_workspace`` has none.
    """

    kind: str
    database_path: Optional[str] = None
    workspace_cwd: Optional[str] = None
    resolution: Optional[StoreResolution] = None
    candidates: Tuple[WorkspaceCandidate, ...] = ()

    def found(self) -> bool:
        return self.kind == CHOICE_FOUND


# ---------------------------------------------------------------- the choice


def resolve_workspace_store(cwd: str, workspace_paths: Sequence[str]) -> WorkspaceStoreChoice:
    """The store of a conversation that works in *cwd* and *workspace_paths* (module doc)."""
    place = cwd.strip()
    from_cwd: Optional[StoreResolution] = None
    if place:
        from_cwd = discover_store(Path(place))
        if from_cwd.found():
            return _found(place, from_cwd)
        if from_cwd.repair_first():
            return WorkspaceStoreChoice(CHOICE_ABSENT, workspace_cwd=place, resolution=from_cwd)
    looked_up = [(folder, discover_store(Path(folder))) for folder in _distinct_folders(workspace_paths)]
    stores: Dict[str, Tuple[str, StoreResolution]] = {}
    for folder, resolution in looked_up:
        if resolution.found():
            database_path = resolution.opened()[0]
            if not any(_same_file(known, database_path) for known in stores):
                stores[database_path] = (folder, resolution)
    needs_a_look = [(folder, resolution) for folder, resolution in looked_up if resolution.repair_first()]
    if stores:
        for folder, resolution in needs_a_look:
            logger.warning("workspace folder %s is passed over — %s", folder, resolution.statement())
    if len(stores) == 1:
        ((folder, resolution),) = stores.values()
        return _found(folder, resolution)
    if stores:
        return _ambiguous(place, stores)
    absences = [*needs_a_look, *([(place, from_cwd)] if from_cwd is not None else []), *looked_up]
    if not absences:
        return WorkspaceStoreChoice(CHOICE_NO_WORKSPACE)
    folder, resolution = absences[0]
    return WorkspaceStoreChoice(CHOICE_ABSENT, workspace_cwd=folder, resolution=resolution)


def _same_file(known: str, candidate: str) -> bool:
    """Whether two store paths name one file: a file system that ignores case keeps each spelling it was given."""
    if known == candidate:
        return True
    try:
        return os.path.samefile(known, candidate)
    except OSError as unreadable:
        logger.debug("%s and %s are compared by name only: %s", known, candidate, unreadable)
        return os.path.normcase(known) == os.path.normcase(candidate)


def _distinct_folders(workspace_paths: Sequence[str]) -> List[str]:
    return list(dict.fromkeys(path.strip() for path in workspace_paths if path.strip()))


def _found(folder: str, resolution: StoreResolution) -> WorkspaceStoreChoice:
    database_path = resolution.opened()[0]
    return WorkspaceStoreChoice(CHOICE_FOUND, database_path, folder, resolution,
                                (WorkspaceCandidate(folder, database_path),))


def _ambiguous(cwd: str, stores: Mapping[str, Tuple[str, StoreResolution]]) -> WorkspaceStoreChoice:
    candidates = tuple(WorkspaceCandidate(folder, database) for database, (folder, _) in stores.items())
    listed = "; ".join(f"{one.folder} (store {one.database_path})" for one in candidates)
    detail = (
        f"this conversation has {len(candidates)} workspace folders with different stores: {listed}. None is chosen, "
        "so nothing is read or written. Open the main project's folder as the conversation's working directory, or "
        "give each project a conversation of its own; to read the other project from there, pass its name as the "
        "project_text argument of the reading tools."
    )
    resolution = StoreResolution.absent(cwd or candidates[0].folder, ABSENT_MULTIPLE_WORKSPACE_STORES, detail=detail)
    return WorkspaceStoreChoice(CHOICE_AMBIGUOUS, resolution=resolution, candidates=candidates)


def unrecorded_workspace(server_place: str, installer_command: str) -> StoreResolution:
    """The absence of a conversation whose folders no hook wrote down, asked at a server that stands on no store."""
    detail = (
        "the ln-context hooks have not written down which folders this conversation has open, or the record cannot be "
        f"read, and the server itself stands in {server_place}, where there is no store. If no project folder is open "
        "in the conversation, open one. Otherwise wire the Antigravity hooks with the machine-wide installer, "
        f"python -m lninstaller (on this machine: {installer_command}), and start a new conversation. Setting up a "
        "store does not help here: a project that already has one gets the same answer until its hooks run."
    )
    return StoreResolution.absent(server_place, ABSENT_WORKSPACE_UNRECORDED, detail=detail)


def no_workspace_folder(server_place: str) -> StoreResolution:
    """The absence of a conversation the hooks wrote down with no folder open, asked at a server on no store."""
    detail = (
        "no workspace folder is open in this conversation, so there is no project whose store it could use, and the "
        f"server itself stands in {server_place}, where there is no store. Open the project's folder, then start a "
        "conversation there. Setting up a store does not help while no folder is open."
    )
    return StoreResolution.absent(server_place, ABSENT_NO_WORKSPACE, detail=detail)


# ---------------------------------------------------------------- the record


def binding_path(conversation_id: str, runtime_root: Path) -> Path:
    return Path(runtime_root) / BINDING_DIRECTORY_NAME / f"{safe_session_dir_name(conversation_id)}.json"


def record_agy_workspace(conversation_id: str, cwd: str, workspace_paths: Sequence[str], root_conversation_id: str,
                         *, runtime_root: Path, now: Optional[float] = None) -> WorkspaceBinding:
    """Write down the folders of *conversation_id*, replacing what stood there, and remove stale records."""
    if not conversation_id.strip():
        raise ValueError("a workspace record needs a conversation id")
    at = time.time() if now is None else now
    binding = WorkspaceBinding(conversation_id, cwd, tuple(workspace_paths), root_conversation_id, at)
    path = binding_path(conversation_id, runtime_root)
    path.parent.mkdir(mode=_DIRECTORY_MODE, parents=True, exist_ok=True)
    document = {
        "version": BINDING_VERSION, "conversation_id": binding.conversation_id, "cwd": binding.cwd,
        "workspace_paths": list(binding.workspace_paths), "root_conversation_id": binding.root_conversation_id,
        "updated_at": binding.updated_at,
    }
    data = (json.dumps(document, ensure_ascii=False) + "\n").encode(ENCODING)
    replace_bytes(path, data, durability=DURABILITY_NONE, mode=DEFAULT_FILE_MODE)
    prune_stale_workspaces(runtime_root, now=now)
    return binding


def read_agy_workspace(conversation_id: str, *, runtime_root: Path) -> Optional[WorkspaceBinding]:
    """The folders written down for *conversation_id*, or ``None``.

    A conversation started by another one can be told no folder of its own; then the folders of its root conversation
    are read, one step and no further.
    """
    binding = _read_one(conversation_id, runtime_root)
    if binding is None or binding.names_a_folder():
        return binding
    root = binding.root_conversation_id
    if not root or root == conversation_id:
        return binding
    above = _read_one(root, runtime_root)
    if above is None:
        return binding
    return replace(binding, cwd=above.cwd, workspace_paths=above.workspace_paths)


def prune_stale_workspaces(runtime_root: Path, *, now: Optional[float] = None,
                           max_age: float = BINDING_STALE_SECONDS) -> int:
    """Remove the records not written for *max_age* seconds; how many went."""
    directory = Path(runtime_root) / BINDING_DIRECTORY_NAME
    cutoff = (time.time() if now is None else now) - max_age
    removed = 0
    try:
        entries = list(directory.iterdir())
    except FileNotFoundError:
        return 0
    except OSError as unreadable:
        logger.warning("stale workspace records under %s could not be listed: %s", directory, unreadable)
        return 0
    for entry in entries:
        if entry.suffix not in _PRUNED_SUFFIXES:
            continue
        try:
            if entry.stat().st_mtime < cutoff:
                entry.unlink()
                removed += 1
        except FileNotFoundError:
            continue  # another hook removed it first
        except OSError as stuck:
            logger.warning("stale workspace record %s could not be removed: %s", entry, stuck)
    return removed


def _read_one(conversation_id: str, runtime_root: Path) -> Optional[WorkspaceBinding]:
    path = binding_path(conversation_id, runtime_root)
    try:
        return _binding_of(json.loads(read_text(path)), conversation_id)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as broken:
        logger.warning("workspace record %s cannot be used, so this conversation has none until its next hook: %s",
                       path, broken)
        return None


def _binding_of(document: Any, conversation_id: str) -> WorkspaceBinding:
    """The record in *document*; ``ValueError`` names what is wrong with it."""
    if not isinstance(document, dict) or document.get("version") != BINDING_VERSION:
        raise ValueError(f"it is not a version {BINDING_VERSION} workspace record")
    if document.get("conversation_id") != conversation_id:
        raise ValueError("it names another conversation")
    cwd, root, paths = (document.get(name) for name in ("cwd", "root_conversation_id", "workspace_paths"))
    updated_at = document.get("updated_at")
    if not isinstance(cwd, str) or not isinstance(root, str):
        raise ValueError("cwd and root_conversation_id have to be strings")
    if not isinstance(paths, list) or not all(isinstance(path, str) for path in paths):
        raise ValueError("workspace_paths has to be a list of strings")
    if isinstance(updated_at, bool) or not isinstance(updated_at, (int, float)):
        raise ValueError("updated_at has to be a number")
    return WorkspaceBinding(conversation_id, cwd, tuple(paths), root, float(updated_at))


__all__ = [
    "BINDING_DIRECTORY_NAME",
    "BINDING_STALE_SECONDS",
    "CHOICE_ABSENT",
    "CHOICE_AMBIGUOUS",
    "CHOICE_FOUND",
    "CHOICE_NO_WORKSPACE",
    "WorkspaceBinding",
    "WorkspaceCandidate",
    "WorkspaceStoreChoice",
    "binding_path",
    "prune_stale_workspaces",
    "no_workspace_folder",
    "read_agy_workspace",
    "record_agy_workspace",
    "resolve_workspace_store",
    "unrecorded_workspace",
]
