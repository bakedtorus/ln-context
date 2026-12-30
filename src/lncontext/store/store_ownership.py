"""store_ownership — one process owns a store file: an OS exclusive lock beside it.

The store is opened by one owner process (the design «저장소 파일은 OS 배타 락으로 단일 소유자만 열어 외부 프로세스
쓰기 경합을 없앤다»). That owner holds ``store.lock`` (:data:`STORE_LOCK_NAME`) in the store's directory with
:class:`~lnportableio.file_lock.HeldFileLock`, taken without waiting: a second process that opens the same store for
writing is refused at once with :class:`StoreAlreadyOwnedError`, which names the store, the lock and what to do — end
the owner; the sessions that share a store reach it through its one local owner process. Nothing here waits, retries or takes the
lock from another process; the OS releases it when the owner ends.

Inside the owner process the hold is counted per store directory: the service assembly, the writer CLIs it may call and
a nested opener all go through :func:`acquire_store`, the first one takes the OS lock and the last release lets it go.
The count is needed and is not a convenience — ``flock`` binds to an open file description, so a second open of the
same lock file in the same process would be refused like a foreign process, and closing any one would release them all.

A store that is not a file — ``""``, ``":memory:"`` or a ``file:`` URI — has no directory to lock and passes untouched.
The key of a file store is the resolved parent of its path; every store file of one directory shares the lock.

One hold per directory may be **exclusive**: the service assembly takes it, because an assembly owns
the store's one writer and index. A second exclusive hold in the same process is refused with
:class:`StoreAlreadyOwnedError` (``within_process``) instead of building a second writer that would race the first;
counted holds of the writer CLIs a running assembly calls still pass.

A POSIX ``fork`` child inherits the parent's holdings and the lock's open file description. The holdings carry the
owner's pid and the child forgets them after the fork (closing its copy of the descriptor, never unlocking it), so the
child is a separate process to the lock: it is refused while the parent holds the store.
"""

from __future__ import annotations

import logging
import os
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterator, Optional

from lnportableio.file_lock import HeldFileLock

logger = logging.getLogger(__name__)

STORE_LOCK_NAME = "store.lock"


class StoreAlreadyOwnedError(RuntimeError):
    """Another process holds the store's lock; this process was refused at once and holds nothing of it."""

    def __init__(self, database_path: str, lock_path: Path, *, within_process: bool = False) -> None:
        self.database_path = database_path
        self.lock_path = lock_path
        self.within_process = within_process
        if within_process:
            super().__init__(
                f"the store {database_path} is already open in a service assembly of this process (it holds "
                f"{lock_path}). One assembly owns a store's writer and index: use the open assembly, or stop it "
                "before opening the store again.")
            return
        super().__init__(
            f"the store {database_path} is owned by another process (it holds {lock_path}). One process owns a store "
            "at a time: end the process that has it open, or, when several sessions must use this store at once, run "
            "it through ln-context sessions, which share one local owner process, instead of opening the file directly.")


@dataclass
class _Holding:
    lock: HeldFileLock
    count: int
    owner_pid: int
    exclusive: bool = False


_holdings: Dict[Path, _Holding] = {}
_guard = threading.Lock()


def _forget_after_fork() -> None:
    """In a forked child: drop the parent's holdings and close the inherited lock copies without unlocking them."""
    global _guard
    inherited = list(_holdings.values())
    _holdings.clear()
    _guard = threading.Lock()
    for holding in inherited:
        holding.lock.forget_inherited()


if hasattr(os, "register_at_fork"):
    os.register_at_fork(after_in_child=_forget_after_fork)


def is_lockless(database_path: str) -> bool:
    """Whether *database_path* names no store file (memory or URI), so there is nothing to lock."""
    return database_path in ("", ":memory:") or database_path.startswith("file:")


def store_lock_path(database_path: str) -> Path:
    """The lock file of the store at *database_path*: :data:`STORE_LOCK_NAME` in its resolved directory."""
    return Path(database_path).resolve().parent / STORE_LOCK_NAME


class StoreHold:
    """One counted hold of a store; :meth:`release` gives it back once (later calls do nothing)."""

    def __init__(self, database_path: str, key: Optional[Path], *, exclusive: bool = False) -> None:
        self._database_path = database_path
        self._key = key
        self._exclusive = exclusive
        self._owner_pid = os.getpid()
        self._released = False
        self._lock = threading.Lock()

    def database_path(self) -> str:
        return self._database_path

    def holds_lock(self) -> bool:
        """Whether this hold counts toward an OS lock (false for a memory or URI store, after release, and in a forked
        child, which holds nothing through its parent's hold)."""
        return self._key is not None and not self._released and self._owner_pid == os.getpid()

    def release(self) -> None:
        with self._lock:
            if self._released:
                return
            self._released = True
        if self._key is None:
            return
        if self._owner_pid != os.getpid():
            logger.debug("store ownership — a hold of %s taken by pid %d is not released in forked pid %d",
                         self._key / STORE_LOCK_NAME, self._owner_pid, os.getpid())
            return
        _release(self._key, self._exclusive)


def acquire_store(database_path: str, *, exclusive: bool = False) -> StoreHold:
    """Hold the store at *database_path* for this process; :class:`StoreAlreadyOwnedError` when another owns it.

    The first hold of a directory takes its OS lock without waiting; later holds in this process only count. An
    *exclusive* hold (the service assembly's) is refused, ``within_process``, while another exclusive hold of the
    directory stands in this process.
    """
    if is_lockless(database_path):
        logger.debug("store ownership — %r is not a file store; no lock", database_path)
        return StoreHold(database_path, None)
    lock_path = store_lock_path(database_path)
    key = lock_path.parent
    with _guard:
        holding = _holdings.get(key)
        if holding is not None and holding.owner_pid != os.getpid():
            # register_at_fork clears this in a child; a holding of another pid here is one it could not clear.
            logger.error("store ownership — %s holding of pid %d found in pid %d; forgetting it",
                         lock_path, holding.owner_pid, os.getpid())
            del _holdings[key]
            holding.lock.forget_inherited()
            holding = None
        if holding is not None:
            if exclusive and holding.exclusive:
                logger.error("store ownership refused — %s already has a service assembly in this process "
                             "(store %s) why=store_assembly_open", lock_path, database_path)
                raise StoreAlreadyOwnedError(database_path, lock_path, within_process=True)
            holding.count += 1
            holding.exclusive = holding.exclusive or exclusive
            logger.debug("store ownership — %s held again in this process (holds %d, exclusive %s)", lock_path,
                         holding.count, holding.exclusive)
            return StoreHold(database_path, key, exclusive=exclusive)
        lock = HeldFileLock(lock_path)
        if not lock.try_acquire():
            logger.error("store ownership refused — %s is held by another process (store %s) why=store_owned",
                         lock_path, database_path)
            raise StoreAlreadyOwnedError(database_path, lock_path)
        _holdings[key] = _Holding(lock, 1, os.getpid(), exclusive)
    logger.info("store ownership taken — %s%s", lock_path, " (exclusive)" if exclusive else "")
    return StoreHold(database_path, key, exclusive=exclusive)


def _release(key: Path, exclusive: bool) -> None:
    with _guard:
        holding = _holdings.get(key)
        if holding is None:
            logger.error("store ownership — a release of %s found no hold in this process", key / STORE_LOCK_NAME)
            return
        holding.count -= 1
        if exclusive:
            holding.exclusive = False
        if holding.count > 0:
            logger.debug("store ownership — %s still held (holds %d)", key / STORE_LOCK_NAME, holding.count)
            return
        del _holdings[key]
        holding.lock.release()
    logger.info("store ownership released — %s", key / STORE_LOCK_NAME)


def held_count(database_path: str) -> int:
    """How many holds this process has on the store's directory (0 when none, and for a memory or URI store)."""
    if is_lockless(database_path):
        return 0
    with _guard:
        holding = _holdings.get(store_lock_path(database_path).parent)
        return 0 if holding is None or holding.owner_pid != os.getpid() else holding.count


def holds_exclusively(database_path: str) -> bool:
    """Whether a service assembly of this process holds the store's directory exclusively."""
    if is_lockless(database_path):
        return False
    with _guard:
        holding = _holdings.get(store_lock_path(database_path).parent)
        return holding is not None and holding.owner_pid == os.getpid() and holding.exclusive


@contextmanager
def store_ownership(database_path: str, *, exclusive: bool = False) -> Iterator[StoreHold]:
    """Hold the store for the body of the ``with``; released on the way out, whatever happens in it."""
    hold = acquire_store(database_path, exclusive=exclusive)
    try:
        yield hold
    finally:
        hold.release()


__all__ = [
    "STORE_LOCK_NAME",
    "StoreAlreadyOwnedError",
    "StoreHold",
    "acquire_store",
    "held_count",
    "holds_exclusively",
    "is_lockless",
    "store_lock_path",
    "store_ownership",
]
