"""store_label_door — read, write or rename a project's name, whoever holds its store.

A store's project name lives in the store, and one process owns a store at a time. This module finds the
store of a path with ln-context's own discovery and sends the action to whoever may write it now:

* a direct store nobody holds — this process takes the store lock and writes, as the installer does;
* a direct store its owner holds — the owner's ``store_label`` door, so the name changes while sessions
  use the store. An owner that is closing or busy with another call did nothing: it is asked again for some seconds,
  and the store is taken once it has gone. An owner that stopped answering after the request may have reached it is
  not asked again: nobody knows whether the name changed, and that is what the refusal says.

:func:`apply_store_label` is that alone; the installer's name step uses it. :func:`store_label_door` also carries a
name that was written to this machine's project registry row of the store. The store holds the name by then, so a copy
that could not be written is an error line and a word in ``sync_faults``, never a refusal: the next registration brings
it up to date. So is a store id that cannot be read once the name is written. The registry row takes the name the store
holds when the row is written, read again under the registry's lock, so two changes that overlap leave both at the same
name.

The refusals (:class:`StoreLabelRefused`): ``invalid_label`` with the ``label_fault`` of the broken rule,
``invalid_argument``, ``store_not_found``, ``permission_denied``, ``direct_owner_unsupported`` (an owner from before its
door), ``store_owned`` (a holder that answers no such question or stays busy; the name stands), ``outcome_unknown``
(the request may have reached the owner and no answer came; the name may have changed) and
``store_unreadable``.

This is the person's door, for the installer and the command line: no MCP tool calls it.

CLI: ``python -m lncontextservice.access.store_label_door --path PATH --action read|write_if_absent|rename [--name NAME]
[--set-by WHO] [--registry-dir DIR]`` prints one JSON object — ``status`` ``ok`` or ``refused`` — and
ends with 0 or 1.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Optional

from lncontext.body.set_store_label_op import (
    ACTION_READ,
    ACTION_WRITE_IF_ABSENT,
    STORE_LABEL_ACTIONS,
    StoreLabelOutcome,
)
from lncontext.body.schema import install_schema
from lncontext.body.store_label import LabelRefused, read_label, rename_label, write_label_if_absent
from lncontext.store.external_store_marker import ExternalStoreError
from lncontext.store.sqlite_database import open_database
from lncontext.store.store_discovery import discover_store
from lncontext.store.store_ownership import StoreAlreadyOwnedError, store_ownership
from lncontext.store.wsl_link_path import follow_wsl_links
from lncontextservice.access.direct_owner_client import DIRECT_CONTROL_TIMEOUT_SECONDS
from lncontextservice.access.direct_owner_service import (
    DETAIL_FIELD,
    DOOR_STORE_LABEL,
    REASON_OWNER_BUSY,
    REASON_OWNER_CLOSING,
    REFUSED_FIELD,
)
from lncontextservice.access.local_owner_ipc import (
    REASON_TRANSPORT_DRAINING,
    LocalOwnerClientTransport,
    LocalOwnerEndpoint,
    OwnerRefused,
    OwnerUnreachable,
    default_client_transport,
    endpoint_for,
)
from lncontextservice.access.project_registry import ProjectRegistry
from lncontextservice.access.runtime_home import runtime_home_from_environment
from lncontextservice.surface.observation_reads import read_label_of, read_store, read_store_position
from lncontextservice.surface.other_project import default_registry_directory
from lncontextservice.surface.store_label_answers import (
    FIELD_ACTION,
    FIELD_LABEL_FAULT,
    FIELD_NAME,
    FIELD_SET_BY,
    StoreLabelRequestInvalid,
    outcome_fields,
    store_label_answer,
)
from lnmpmc.backoff import BackoffBounds, next_wait
from lnservicepattern.local_socket_access import LocalSocketNotPrivate, LocalSocketPlatformUnsupported
from lnservicepattern.service_wire import REASON_DOOR_UNKNOWN
from lnportableio.sqlite_read_only import ReadMovedWhileRead

logger = logging.getLogger(__name__)

REASON_INVALID_LABEL = "invalid_label"
REASON_INVALID_ARGUMENT = "invalid_argument"
REASON_STORE_NOT_FOUND = "store_not_found"
REASON_PERMISSION_DENIED = "permission_denied"
REASON_OWNER_UNSUPPORTED = "direct_owner_unsupported"
REASON_STORE_OWNED = "store_owned"
REASON_OUTCOME_UNKNOWN = "outcome_unknown"
REASON_STORE_UNREADABLE = "store_unreadable"

MODE_DIRECT = "direct"
MODE_DIRECT_OWNER = "direct_owner"

SET_BY_DOOR = "store_label_door"
# A closing owner lets the store go within its drain; the door asks again this long before it calls the store owned.
OWNER_RETRY = BackoffBounds(initial=0.1, max=0.5, deadline=5.0)

OwnerTransportOf = Callable[[LocalOwnerEndpoint], LocalOwnerClientTransport]


class StoreLabelRefused(Exception):
    """The action was not carried out (module doc); *label_fault* is the rule a name broke."""

    def __init__(self, reason: str, detail: str, label_fault: Optional[str] = None) -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason, self.detail, self.label_fault = reason, detail, label_fault


@dataclass(frozen=True)
class StoreLabelDone:
    """What the action came to: the answer's fields, the store and who wrote it, and what became of its copies."""

    fields: Mapping[str, Any]
    store_id: Optional[str]
    store_directory: Path
    mode: str
    sync_faults: tuple[str, ...] = field(default=())

    @property
    def label(self) -> Optional[str]:
        return self.fields["label"]

    @property
    def wrote(self) -> bool:
        return self.fields["wrote"] is True

    def as_dict(self) -> dict[str, Any]:
        return {"status": "ok", **self.fields, "store_id": self.store_id, "mode": self.mode,
                "sync_faults": list(self.sync_faults)}


# ---------------------------------------------------------------- the two ways to the store


def apply_store_label(path: Path, action: str, *, name: Optional[str] = None, set_by: str = SET_BY_DOOR,
                      environment: Mapping[str, str],
                      owner_transport_of: OwnerTransportOf = default_client_transport,
                      clock: Callable[[], float] = time.time, sleep: Callable[[float], None] = time.sleep,
                      ) -> StoreLabelDone:
    """Carry *action* out on the store found from *path* (module doc), or :class:`StoreLabelRefused`."""
    payload = {FIELD_ACTION: action, FIELD_NAME: name, FIELD_SET_BY: set_by}
    if action not in STORE_LABEL_ACTIONS:
        raise StoreLabelRefused(REASON_INVALID_ARGUMENT, f"action has to be one of {STORE_LABEL_ACTIONS}")
    store = discover_store(follow_wsl_links(Path(path)))
    if not store.found() or store.directory is None:
        raise StoreLabelRefused(REASON_STORE_NOT_FOUND, store.statement())
    directory = Path(store.directory)
    if store.database_path is None or not Path(store.database_path).is_file():
        raise StoreLabelRefused(REASON_STORE_NOT_FOUND, f"{directory} holds no store file yet")
    database = Path(store.database_path)
    started, attempt = time.monotonic(), 1
    while True:
        try:
            if action == ACTION_READ:
                held = StoreLabelOutcome(ACTION_READ, read_label_of(database))
                return _done(database, outcome_fields(held), MODE_DIRECT)
            with store_ownership(str(database)):
                return _done(database, store_label_answer(_UnheldStore(database, clock), payload), MODE_DIRECT)
        except StoreAlreadyOwnedError as owned:
            try:
                return _done(database, _through_owner(directory, payload, environment, owner_transport_of),
                             MODE_DIRECT_OWNER)
            except _AskAgain as busy:
                wait = next_wait(OWNER_RETRY, attempt, time.monotonic() - started)
                if wait is None:
                    raise StoreLabelRefused(REASON_STORE_OWNED, f"{owned} {busy}") from busy
                attempt += 1
                sleep(wait)
        except LabelRefused as broken:
            raise StoreLabelRefused(REASON_INVALID_LABEL, str(broken), broken.reason_tag) from broken
        except StoreLabelRequestInvalid as wrong:
            raise StoreLabelRefused(REASON_INVALID_ARGUMENT, str(wrong)) from wrong
        except ExternalStoreError as managed:
            raise StoreLabelRefused(REASON_STORE_OWNED, str(managed)) from managed
        except (PermissionError, sqlite3.Error, OSError, LookupError, ValueError, ReadMovedWhileRead) as failed:
            raise _unreadable(database, failed) from failed


def _unreadable(database: Path, failed: BaseException) -> StoreLabelRefused:
    denied = isinstance(failed, PermissionError) or "readonly" in str(failed)
    return StoreLabelRefused(REASON_PERMISSION_DENIED if denied else REASON_STORE_UNREADABLE,
                             f"{database}: {type(failed).__name__}: {failed}")


def _done(database: Path, fields: Mapping[str, Any], mode: str) -> StoreLabelDone:
    store_id, faults = _store_id_after(lambda: read_store(str(database), read_store_position).store_id)
    return StoreLabelDone(fields, store_id, database.parent, mode, faults)


def _store_id_after(read: Callable[[], Any]) -> tuple[Optional[str], tuple[str, ...]]:
    """The store's id, read once the action is done: the name is as the answer says by then, so an id that cannot be
    read is a fault to tell, not a refusal."""
    try:
        store_id = read()
    except Exception as unread:  # noqa: BLE001 — whatever it was, the action is done.
        logger.error("store label done, the store's id not read — %s: %s why=store_id_unread", type(unread).__name__,
                     unread)
        return None, (f"store id: {type(unread).__name__}: {unread}",)
    return (store_id if isinstance(store_id, str) and store_id else None), ()


class _UnheldStore:
    """The store this process took the lock of: its schema installed, then one write transaction."""

    def __init__(self, database: Path, clock: Callable[[], float]) -> None:
        self._database, self._clock = database, clock

    def read_store_label(self) -> StoreLabelOutcome:
        return StoreLabelOutcome(ACTION_READ, read_label_of(self._database))

    def set_store_label(self, action: str, name: str, set_by: str) -> StoreLabelOutcome:
        connection = open_database(str(self._database))
        try:
            install_schema(connection)
            connection.execute("BEGIN IMMEDIATE")
            try:
                before = read_label(connection)
                if action == ACTION_WRITE_IF_ABSENT:
                    wrote = write_label_if_absent(connection, name, set_by, self._clock())
                else:
                    rename_label(connection, name, set_by, self._clock())
                    wrote = True
                outcome = StoreLabelOutcome(action, read_label(connection), wrote,
                                            None if before is None else before.name)
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
        finally:
            connection.close()
        return outcome


class _AskAgain(Exception):
    """The owner surely did nothing — it is going, busy, or never got the request: ask again in a moment."""


def _through_owner(directory: Path, payload: Mapping[str, Any], environment: Mapping[str, str],
                   transport_of: OwnerTransportOf) -> Mapping[str, Any]:
    """The direct owner's answer (module doc)."""
    try:
        endpoint = endpoint_for(directory, runtime_home_from_environment(environment).root())
        answer = transport_of(endpoint).call(DOOR_STORE_LABEL, payload, DIRECT_CONTROL_TIMEOUT_SECONDS)
    except OwnerRefused as refused:
        if refused.reason_tag == REASON_TRANSPORT_DRAINING:
            raise _AskAgain("Its owner is closing.") from refused
        if refused.reason_tag == REASON_DOOR_UNKNOWN:
            raise StoreLabelRefused(
                REASON_OWNER_UNSUPPORTED, f"the process that owns {directory} runs an ln-context from before its name "
                                          "could be changed while in use; end the sessions that use this project, "
                                          "then try again") from refused
        raise StoreLabelRefused(REASON_STORE_OWNED, f"its owner refused: {refused}") from refused
    except OwnerUnreachable as silent:
        if silent.sent_possibly:
            raise StoreLabelRefused(REASON_OUTCOME_UNKNOWN, f"the owner of {directory} did not answer in time, and the "
                                                            f"request may have reached it ({silent}); read the name "
                                                            "before another try") from silent
        raise _AskAgain(f"That process answers no question about the name ({silent}).") from silent
    except LocalSocketNotPrivate as opening:
        # An owner binds its socket and then makes it private; one that stays open to others is refused at the deadline.
        raise _AskAgain(f"Its owner's socket is not private ({opening}).") from opening
    except (LocalSocketPlatformUnsupported, ValueError) as barred:
        raise StoreLabelRefused(REASON_STORE_OWNED, f"{directory} is in use and its owner cannot be asked: {barred}") \
            from barred
    if not isinstance(answer, Mapping):
        raise StoreLabelRefused(REASON_STORE_OWNED, f"its owner answered something else: {answer!r}")
    if REFUSED_FIELD not in answer:
        return answer
    detail, fault = str(answer.get(DETAIL_FIELD, "")), answer.get(FIELD_LABEL_FAULT)
    if answer[REFUSED_FIELD] in (REASON_OWNER_CLOSING, REASON_OWNER_BUSY):
        raise _AskAgain(detail)
    if isinstance(fault, str):
        raise StoreLabelRefused(REASON_INVALID_LABEL, detail, fault)
    raise StoreLabelRefused(REASON_INVALID_ARGUMENT, detail)


# ---------------------------------------------------------------- the door


def store_label_door(path: Path, action: str, *, environment: Mapping[str, str], home: Path,
                     registry_directory: Optional[Path] = None, **asked: Any) -> StoreLabelDone:
    """:func:`apply_store_label`, then a written name carried to its copy (module doc)."""
    done = apply_store_label(path, action, environment=environment, **asked)
    logger.info("store label — path=%s mode=%s %s", path, done.mode, dict(done.fields))
    if not done.wrote:
        return done
    faults = list(done.sync_faults)

    def current_name() -> Optional[str]:
        again = {key: value for key, value in asked.items() if key not in ("name", "set_by")}
        return apply_store_label(path, ACTION_READ, environment=environment, **again).label

    directory = default_registry_directory() if registry_directory is None else registry_directory
    try:
        if done.store_id is None:
            faults.append("project registry: not updated — the store's id is not known")
        elif directory is not None:
            ProjectRegistry(directory).sync_name(done.store_id, current_name)
    except (StoreLabelRefused, OSError, ValueError, RuntimeError) as failed:
        logger.error("store label written, the project registry's copy not — %s: %s why=registry_copy_unwritten",
                     type(failed).__name__, failed)
        faults.append(f"project registry: {failed}")
    return replace(done, sync_faults=tuple(faults))


def main(argv: list[str]) -> int:
    """The CLI of the module doc."""
    import argparse

    from lncontextservice.surface.server_environment import process_environment

    parser = argparse.ArgumentParser(prog="python -m lncontextservice.access.store_label_door")
    parser.add_argument("--path", required=True, help="a directory of the project")
    parser.add_argument("--action", required=True, choices=STORE_LABEL_ACTIONS)
    parser.add_argument("--name", help="the name to write")
    parser.add_argument("--set-by", default=SET_BY_DOOR, help="who sets it")
    parser.add_argument("--registry-dir", type=Path, help="the project registry's directory")
    parsed = parser.parse_args(argv)
    try:
        done = store_label_door(Path(parsed.path), parsed.action, name=parsed.name, set_by=parsed.set_by,
                                environment=process_environment(), home=Path.home(),
                                registry_directory=parsed.registry_dir)
    except StoreLabelRefused as refused:
        logger.warning("store label refused — path=%s action=%s %s", parsed.path, parsed.action, refused)
        print(json.dumps({"status": "refused", "reason": refused.reason, "detail": refused.detail,
                          FIELD_LABEL_FAULT: refused.label_fault}, ensure_ascii=False))
        return 1
    print(json.dumps(done.as_dict(), ensure_ascii=False))
    return 0


__all__ = ["MODE_DIRECT", "MODE_DIRECT_OWNER", "REASON_INVALID_ARGUMENT", "REASON_INVALID_LABEL",
           "REASON_OUTCOME_UNKNOWN",
           "REASON_OWNER_UNSUPPORTED", "REASON_PERMISSION_DENIED", "REASON_STORE_NOT_FOUND", "REASON_STORE_OWNED",
           "REASON_STORE_UNREADABLE", "StoreLabelDone", "StoreLabelRefused",
           "apply_store_label", "main", "store_label_door"]


if __name__ == "__main__":
    import sys

    raise SystemExit(main(sys.argv[1:]))
