"""project_registry_step — 설치기 프로젝트 층의 걸음 «project registry».

store label 걸음 뒤에 돈다. 설치 자리에서 발견 규칙을 불러 **그 자리가 쓰는 저장소**를 찾고, 그 저장소의
store_id 와 이름을 runtime home 의 등록부(:mod:`~lncontextservice.access.project_registry`)에 적는다. 본체와 워크트리
처럼 한 저장소를 쓰는 자리가 여럿이어도 줄은 그 저장소 하나다. 등록부에 쓰는 것은 설치기뿐이다.

- 발견이 고른 저장소 디렉터리(redirect 를 따라간 자리)를 읽기 전용으로 열어 store_id 와 이름을 읽는다. 형태를
  세우지 않는다 — 형태는 그 저장소 자신의 도메인 정의로만 선다.
- 외부 서비스가 맡은 저장소(``connection.json``·``managed_by.json``)는 발견이 거절하므로 등록하지 않고 [failed] 로 알린다.

갈래는 넷이고, «자리»는 저장소의 위치(:meth:`RegistryEntry.location`)다.

1. 줄이 없으면 새 줄을 쓴다. 같은 위치에 다른 store_id 로 적힌 낡은 줄은 걷는다.
2. 줄이 같은 위치면 사본 칸(이름)과 설치 자리(registered_from)가 다를 때 그 칸을 맞춘다.
3. 줄이 다른 위치 L 을 가리키고, L 에 저장소가 없거나 다른 store_id 면 위치를 옮겨 적는다.
4. 다른 L 에 같은 store_id 가 살아 있으면 복사본이 둘이다 — 덮지 않고 [different] 로 사람에게 묻는다(답은 두 인자).

★**모듈 경계**: 이 모듈은 :class:`RegistryStepResult` 하나를 답하고 설치기의 줄 꼴을 모른다.
"""

from __future__ import annotations

from lninstallbase.installer_names import AS_NEW_COPY, MOVE_FROM_OLD_PLACE
import logging
import sqlite3
import sys
import time
import uuid
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, List, Optional, Sequence, Tuple

from lncontextservice.installer.project_registry_prune import (
    prune_stale_direct_locked,
    temp_roots as temp_roots_of,
    temporary_place_skip,
)
from lncontextservice.access.project_registry import (
    MODE_DIRECT,
    ProjectRegistry,
    RegistryEntry,
    RegistryUnreadable,
)
from lncontext.body.store_identity import StoreIdentity
from lncontext.body.store_label import SET_BY_INSTALLER, label_from_directory_name, read_label, rename_label
from lncontext.store.external_store_marker import external_marker_in, external_store_statement
from lncontext.store.sqlite_database import open_database
from lncontext.store.store_ownership import StoreAlreadyOwnedError, StoreHold, acquire_store, store_ownership
from lnportableio.sqlite_read_only import ReadMovedWhileRead, read_read_only
from lncontext.store.store_discovery import canonical_path, discover_store
from lncontext.store.store_qualification import STORE_FILE_NAME

logger = logging.getLogger(__name__)

REGISTRY_STEP = "project registry"
# 옛 자리의 쓰기 잠금을 «잡아 보는» 시한 — 기다리지 않는다. 쓰는 프로세스가 있으면 곧바로 거절이다.
OLD_PLACE_LOCK_SECONDS = 0.5
MOVED_SUFFIX = ".moved-"
# 위치가 같은 줄에서 설치기가 맞추는 칸 — 사본(이름)과 설치기를 돌린 자리.
SAME_PLACE_COPIED_FIELDS = ("name", "registered_from")

@dataclass(frozen=True)
class RegistryStepResult:
    """걸음의 결과 — 썼는가, 줄에 실을 말, 그리고 실패·상이면 원인과 조치."""

    acted: bool
    detail: str
    failed: bool = False
    differs: bool = False
    cause: str = ""
    action: str = ""


@dataclass(frozen=True)
class _Found:
    """발견한 저장소 하나 — 줄이 될 값."""

    store_id: str
    name: str
    store_directory: str

    def entry(self, registered_from: str, registered_at: float) -> RegistryEntry:
        return RegistryEntry(
            store_id=self.store_id, mode=MODE_DIRECT, name=self.name, registered_at=registered_at,
            registered_from=registered_from, store_directory=self.store_directory,
        )


class _NotFound(Exception):
    """이 자리에서 등록할 저장소를 읽지 못했다 — *failed* 면 사람이 볼 일이고, 아니면 등록하지 않는다는 말이다."""

    def __init__(self, detail: str, *, failed: bool = False, cause: str = "", action: str = "") -> None:
        super().__init__(detail)
        self.detail = detail
        self.failed = failed
        self.cause = cause
        self.action = action


def project_registry_step(
    root: Path,
    registry_directory: Path,
    answer: Optional[str] = None,
    clock: Callable[[], float] = time.time,
    temp_roots: Sequence[Path] | None = None,
) -> RegistryStepResult:
    """*root* 가 쓰는 저장소를 *registry_directory* 의 등록부에 적는다.

    이 자리의 발견이 실패해도 낡은 줄을 먼저 걷는다.
    자리나 저장소가 OS 임시 디렉터리 아래이고 등록부는 그 밖이면 새 줄을 적지 않는다 — *temp_roots* 는 시험의
    seam 이고, None 이면 이 프로세스의 임시 루트다.
    """
    place = str(canonical_path(root))
    try:
        found: Optional[_Found] = _found(root)
        absent: Optional[_NotFound] = None
    except _NotFound as not_found:
        found, absent = None, not_found
    registry = ProjectRegistry(registry_directory)
    with registry.locked():
        try:
            pruned_note = prune_stale_direct_locked(registry, _store_id_of, _spared_by(found, place))
            if found is None:
                assert absent is not None  # _found 는 값과 _NotFound 가운데 하나다.
                if absent.failed:
                    return _failed(absent.detail + pruned_note, absent.cause, absent.action)
                return RegistryStepResult(bool(pruned_note), absent.detail + pruned_note)
            entries = list(registry.entries())
        except RegistryUnreadable as unreadable:
            return _failed(f"the registry {registry.path()} could not be read", str(unreadable),
                           f"fix or remove {registry.path()}, then run the project command again")
        if temp_roots is None:
            from lncontextservice.surface.server_environment import process_environment

            temp_roots = temp_roots_of(process_environment())
        skipped = temporary_place_skip((root, Path(found.store_directory)), registry_directory, temp_roots)
        if skipped is not None:
            logger.warning("project registry — %s", skipped)
            return RegistryStepResult(bool(pruned_note), skipped + pruned_note)
        mine = next((entry for entry in entries if entry.store_id == found.store_id), None)
        if mine is None:
            result = _write_new(registry, entries, found, place, clock, answer)
        elif mine.location() == found.entry(place, 0.0).location():
            result = _same_place(registry, entries, mine, found, place, answer)
        else:
            result = _other_place(registry, entries, mine, found, place, clock, answer)
    if pruned_note:
        return replace(result, acted=True, detail=result.detail + pruned_note)
    return result


def prune_registry(registry_directory: Path) -> Optional[RegistryStepResult]:
    """저장소가 사라진 줄을 걷는다 — 전역 층이 부른다. 할 일이 없었으면 None."""
    registry = ProjectRegistry(registry_directory)
    with registry.locked():
        try:
            note = prune_stale_direct_locked(registry, _store_id_of)
        except RegistryUnreadable as unreadable:
            return _failed(f"the registry {registry.path()} could not be read", str(unreadable),
                           f"fix or remove {registry.path()}, then run the installer again")
    if not note:
        return None
    return RegistryStepResult(True, note.removeprefix("; "))


# --------------------------------------------------------------------- 발견


def _found(place: Path) -> _Found:
    """*place* 에서 발견한 저장소의 값 — 없으면 :class:`_NotFound`."""
    resolution = discover_store(place)
    if not resolution.found() or resolution.directory is None:
        raise _NotFound(f"not registered — no store is found from here ({resolution.absence_reason or 'absent'})",
                        failed=resolution.repair_first(), cause=resolution.statement(),
                        action="repair what the cause names, then run the project command again")
    return _direct_found(Path(resolution.directory))


def _direct_found(directory: Path) -> _Found:
    database = directory / STORE_FILE_NAME
    if not database.is_file():
        raise _NotFound(f"not registered — {directory} holds no store file yet")
    try:
        identity, label = _read_store(database)
    except (sqlite3.Error, ValueError, LookupError, ReadMovedWhileRead) as unreadable:
        logger.error("project registry — the store at %s could not be read why=%s", directory,
                     type(unreadable).__name__)
        raise _NotFound(f"the store at {directory} could not be read", failed=True,
                        cause=f"{type(unreadable).__name__}: {unreadable}",
                        action="make the store readable, then run the project command again") from unreadable
    name = label if label is not None else directory.parent.name
    return _Found(identity.store_id, name, str(canonical_path(directory)))


def _read_store(database: Path) -> Tuple[StoreIdentity, Optional[str]]:
    """The store's identity and label, read once by the one read-only rule — a store whose owner is
    closed gets no -wal or -shm beside it."""
    def read(connection: sqlite3.Connection) -> Tuple[StoreIdentity, Optional[str]]:
        identity = StoreIdentity.read(connection)
        label = read_label(connection) if _has_label_table(connection) else None
        return identity, (label.name if label is not None else None)

    return read_read_only(database, read, busy_seconds=OLD_PLACE_LOCK_SECONDS)


def _has_label_table(connection: sqlite3.Connection) -> bool:
    """A store older than the label has no table for it."""
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'store_label'").fetchone() is not None


def _store_id_of(database: Path) -> str:
    return _read_store(database)[0].store_id


def _spared_by(found: _Found | None, place: str) -> Callable[[RegistryEntry], bool]:
    """이 걸음이 등록하는 저장소의 줄과 그 위치의 줄 — 등록 갈래가 다루므로 낡은 줄 정리가 건드리지 않는다."""
    if found is None:
        return lambda entry: False
    location = found.entry(place, 0.0).location()
    return lambda entry: entry.store_id == found.store_id or entry.location() == location


# --------------------------------------------------------------------- 갈래


def _write_new(
    registry: ProjectRegistry, entries: List[RegistryEntry], found: _Found, place: str,
    clock: Callable[[], float], answer: Optional[str], note: str = "",
) -> RegistryStepResult:
    entry = found.entry(place, clock())
    stale = [old for old in entries if old.location() == entry.location()]
    kept = [old for old in entries if old.location() != entry.location()]
    kept.append(entry)
    registry.replace_entries(kept, lock_held=True)
    dropped = f"; dropped the stale entry of store {stale[0].store_id[:8]} at this place" if stale else ""
    logger.info("project registered — store=%s at=%s from=%s name=%r", entry.store_id, entry.location(), place,
                entry.name)
    return RegistryStepResult(
        True, f"registered {entry.name!r} (store {entry.store_id[:8]}, {_where(entry)}){note}{dropped}"
              f"{_ignored(answer)}")


def _same_place(
    registry: ProjectRegistry, entries: List[RegistryEntry], mine: RegistryEntry, found: _Found, place: str,
    answer: Optional[str],
) -> RegistryStepResult:
    """위치가 같은 줄 — 사본 칸(이름)과 설치 자리가 다르면 그 칸을 맞춘다."""
    current = found.entry(place, mine.registered_at)
    changed = {field: getattr(current, field) for field in SAME_PLACE_COPIED_FIELDS
               if getattr(current, field) != getattr(mine, field)}
    if not changed:
        return RegistryStepResult(
            False, f"already registered as {mine.name!r} (store {mine.store_id[:8]}, {_where(mine)}){_ignored(answer)}")
    updated = replace(mine, **changed)
    registry.replace_entries([updated if entry is mine else entry for entry in entries], lock_held=True)
    logger.info("project registry row updated — store=%s fields=%s", mine.store_id, sorted(changed))
    words = ", ".join(f"{field} {getattr(mine, field)!r} -> {value!r}" for field, value in sorted(changed.items()))
    return RegistryStepResult(True, f"updated store {mine.store_id[:8]} ({_where(mine)}): {words}{_ignored(answer)}")


def _other_place(
    registry: ProjectRegistry, entries: List[RegistryEntry], mine: RegistryEntry, found: _Found, place: str,
    clock: Callable[[], float], answer: Optional[str],
) -> RegistryStepResult:
    old_site = Path(mine.store_directory)
    old_database = old_site / STORE_FILE_NAME
    if not old_database.exists():
        return _moved(registry, entries, mine, found, place, answer, "no store is left there")
    try:
        old_identity, _ = _read_store(old_database)
    except (sqlite3.Error, ValueError, LookupError, OSError, ReadMovedWhileRead) as unreadable:
        logger.error("project registry — the old place %s could not be read why=%s", old_site,
                     type(unreadable).__name__)
        return _failed(f"the old place {old_site} could not be read",
                       f"{type(unreadable).__name__}: {unreadable}",
                       "make the old place readable or remove its store, then run the project command again")
    if old_identity.store_id != mine.store_id:
        return _moved(registry, entries, mine, found, place, answer, "the store there now has another store_id")
    if external_marker_in(old_site) is not None:
        return _protected_store(old_site)
    here = _where(found.entry(place, 0.0))
    if answer == AS_NEW_COPY:
        try:
            renewed, label = _renew_identity(Path(found.store_directory) / STORE_FILE_NAME, clock())
        except StoreAlreadyOwnedError as owned:
            logger.error("project registry — %s why=store_owned", owned)
            return _failed(f"the store_id of {here} was not renewed: another process owns the store", str(owned),
                           f"end the process that has it open, then run the project command again with {AS_NEW_COPY}")
        return _write_new(registry, entries, replace(found, store_id=renewed, name=label or found.name), place, clock,
                          None,
                          note=f" as a new copy (was {mine.store_id[:8]}, still registered at {old_site})")
    if answer == MOVE_FROM_OLD_PLACE:
        return _move_from_old_place(registry, entries, mine, found, place, old_site)
    return RegistryStepResult(
        False, f"store {mine.store_id[:8]} is registered at {old_site} and is alive there too",
        failed=True, differs=True,
        cause=(f"the {here} and the store at {old_site} carry the same store_id {mine.store_id[:8]}; the "
               "registry keeps one store per store_id, so one of them must change"),
        action=(f"ask the user whether this is a copy or a move: for a copy run the project command again with "
                f"{AS_NEW_COPY} (this store gets a new store_id); for a move, with {MOVE_FROM_OLD_PLACE} (the old "
                "place's store is set aside and the registry points here)"),
    )


def _moved(
    registry: ProjectRegistry, entries: List[RegistryEntry], mine: RegistryEntry, found: _Found, place: str,
    answer: Optional[str], why: str,
) -> RegistryStepResult:
    moved = found.entry(place, mine.registered_at)
    registry.replace_entries([moved if entry is mine else entry for entry in entries
                              if entry is mine or entry.location() != moved.location()], lock_held=True)
    logger.info("project registry moved — store=%s from=%s to=%s why=%s", mine.store_id, mine.location(),
                moved.location(), why)
    return RegistryStepResult(True, f"moved from {_where(mine)} to {_where(moved)} ({why}){_ignored(answer)}")


def _protected_store(old_site: Path) -> RegistryStepResult:
    return _failed(f"cannot set aside {old_site}", external_store_statement(old_site),
                   "take that store back from the service that owns it, then run the project command again")


def _move_from_old_place(
    registry: ProjectRegistry, entries: List[RegistryEntry], mine: RegistryEntry, found: _Found, place: str,
    old_site: Path,
) -> RegistryStepResult:
    database = old_site / STORE_FILE_NAME
    # Setting the old store aside writes it, so this process owns it first: a process that has the old
    # store open holds its lock and the move is refused before anything moves.
    try:
        hold = acquire_store(str(database))
    except StoreAlreadyOwnedError as owned:
        logger.error("project registry — the old place %s is owned by another process why=old_place_locked", old_site)
        return _failed(f"the old place {old_site} is being written", str(owned),
                       "stop the agent or server using the old place, then run the project command again "
                       f"with {MOVE_FROM_OLD_PLACE}")
    try:
        return _set_aside(registry, entries, mine, found, place, old_site, database, hold)
    finally:
        hold.release()


def _set_aside(
    registry: ProjectRegistry, entries: List[RegistryEntry], mine: RegistryEntry, found: _Found, place: str,
    old_site: Path, database: Path, hold: StoreHold,
) -> RegistryStepResult:
    connection = sqlite3.connect(str(database), timeout=OLD_PLACE_LOCK_SECONDS, isolation_level=None)
    try:
        try:
            connection.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as held:
            logger.error("project registry — the old place %s is being written why=old_place_locked", old_site)
            return _failed(f"the old place {old_site} is being written",
                           f"a process holds the old store's write lock ({held})",
                           "stop the agent or server using the old place, then run the project command again "
                           f"with {MOVE_FROM_OLD_PLACE}")
        # Recheck after taking the write lock, even when the operator explicitly requested a move.
        if external_marker_in(old_site) is not None:
            return _protected_store(old_site)
        aside = old_site.with_name(f"{old_site.name}{MOVED_SUFFIX}{time.strftime('%Y%m%dT%H%M%S')}")
        if sys.platform != "win32":
            old_site.rename(aside)
            connection.rollback()
        else:
            # Windows refuses to rename a directory holding an open file: the lock showed no writer, so it is let go
            # and the rename itself refuses if any process opened the old store meanwhile.
            connection.rollback()
            connection.close()
            hold.release()
            try:
                old_site.rename(aside)
            except PermissionError as held:
                logger.error("project registry — the old place %s is in use; nothing moved why=old_place_in_use",
                             old_site)
                return _failed(f"the old place {old_site} is in use",
                               f"Windows refused to set it aside while a process holds a file in it ({held})",
                               "stop the agent or server using the old place, then run the project command again "
                               f"with {MOVE_FROM_OLD_PLACE}")
    finally:
        connection.close()
    return _moved(registry, entries, mine, found, place, None, f"the old store was set aside at {aside}")


def _renew_identity(database: Path, at: float) -> Tuple[str, Optional[str]]:
    """이 저장소에 새 store_id 와 incarnation, 그리고 제 프로젝트 디렉터리의 이름을 준다 — 같은 쓰기 잠금 아래 한
    트랜잭션이다. (새 store_id, 새 이름)을 답한다. 디렉터리 이름에 쓸 수 있는 글자가 없거나 이름 표가 없는
    저장소면 이름은 그대로 두고 None 이다.

    이 프로세스가 저장소를 소유하는 동안 쓴다; 다른 프로세스가 쥐었으면 :class:`StoreAlreadyOwnedError` 다.
    """
    with store_ownership(str(database)):
        return _renew_owned(database, at)


def _renew_owned(database: Path, at: float) -> Tuple[str, Optional[str]]:
    label, _ = label_from_directory_name(database.parent.parent.name)
    connection = open_database(str(database))
    try:
        connection.execute("BEGIN IMMEDIATE")
        try:
            old = StoreIdentity.read(connection)
            store_id = uuid.uuid4().hex
            connection.execute(
                "UPDATE store_identity SET store_id = ?, incarnation = ? WHERE singleton = 1",
                (store_id, uuid.uuid4().hex),
            )
            if label is not None and not _has_label_table(connection):
                label = None
            if label is not None:
                rename_label(connection, label, SET_BY_INSTALLER, at)
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
    finally:
        connection.close()
    logger.info("store identity renewed as a new copy — from=%s to=%s label=%s", old.store_id, store_id,
                "kept" if label is None else repr(label))
    return store_id, label


def _where(entry: RegistryEntry) -> str:
    return f"store at {entry.store_directory}"


def _failed(subject: str, cause: str, action: str) -> RegistryStepResult:
    return RegistryStepResult(False, subject, failed=True, cause=cause, action=action)


def _ignored(answer: Optional[str]) -> str:
    return f" — {answer} ignored: there are not two live copies" if answer else ""


__all__ = [
    "REGISTRY_STEP",
    "RegistryStepResult",
    "SAME_PLACE_COPIED_FIELDS",
    "project_registry_step",
    "prune_registry",
]
