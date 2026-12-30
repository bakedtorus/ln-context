"""message_partner — the one place that reads another project's sent messages.

A partner is another store of this machine. Its rows are read through
:func:`~lncontextservice.surface.other_project.open_other_project`, a read-only sqlite connection opened and closed for
every read (:class:`_DirectPartner` says why). The message tools and the session supply see only
:class:`MessagePartner`; :func:`rows_of_every_partner` reads what every registered project wrote to this one.

Three refusals: a project that cannot be resolved (registry, self, stale row) is
:class:`~lncontextservice.surface.other_project.OtherProjectRefused` as it is, a partner that keeps its text sealed is
:class:`PartnerSealed`, and one that could not be read is :class:`PartnerUnreadable` with its reason — ``read_failed``,
``read_timeout`` or ``read_changed`` (its owner wrote while the rows were read, so the rows were thrown away).

Module boundary: the registry's place, this project's store id and the time bound are explicit arguments.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, Optional, Protocol, Tuple

from lncontextservice.access.project_registry import ProjectRegistry, RegistryUnreadable
from lncontext.body.project_message import MessageRow, ProjectMessageStore
from lncontext.body.revision_text_port import is_sealed_store
from lncontextservice.surface.other_project import (
    OtherProject,
    OtherProjectRefused,
    OtherProjectUnreadable,
    open_other_project,
)
logger = logging.getLogger(__name__)

READ_FAILED = "read_failed"
READ_TIMEOUT = "read_timeout"
# 읽는 사이 소유자가 그 저장소에 썼다 — 그 줄은 버렸고, 다시 부르면 새 상태를 읽는다.
READ_CHANGED = "read_changed"
# 진행 처리기를 부르는 간격(sqlite 가상 기계 명령 수).
_PROGRESS_STEPS = 1000


class PartnerSealed(LookupError):
    """상대가 본문을 봉인한 저장소다 — 그 메시지를 읽을 길이 없다."""

    def __init__(self, name: str) -> None:
        super().__init__(f"{name!r} keeps its text sealed; reading its messages is not built")
        self.name = name


class PartnerUnreadable(RuntimeError):
    """상대의 보낸 함을 읽지 못했다 — *reason_tag* 와 사람이 읽을 *detail*."""

    def __init__(self, reason_tag: str, detail: str) -> None:
        super().__init__(f"{reason_tag} — {detail}")
        self.reason_tag = reason_tag
        self.detail = detail


class PartnerChangedWhileRead(PartnerUnreadable):
    """direct 상대를 읽는 사이 그 소유자가 썼다 — 읽은 줄은 버렸다. 기다림은 이것을 «아직 없음»으로
    보고 상한 안에서 다시 읽는다."""

    def __init__(self, name: str, moved: str) -> None:
        super().__init__(READ_CHANGED, f"{name!r} changed while it was read ({moved}); read it again")


class MessagePartner(Protocol):
    """메시지 문이 보는 상대 하나 — 다 쓰면 닫는다."""

    @property
    def name(self) -> str: ...

    @property
    def store_id(self) -> str: ...

    def coordinate(self) -> Dict[str, str]: ...

    def rows_to(self, partner_store_id: str, thread_id: Optional[str] = None) -> Tuple[MessageRow, ...]: ...

    def close(self) -> None: ...

    def __enter__(self) -> "MessagePartner": ...

    def __exit__(self, *_: object) -> None: ...


class _DirectPartner:
    """direct 상대 — 그 보낸 함을 읽을 때마다 :func:`open_other_project` 의 한 규칙으로 새로 열고 닫는다.

    연결을 쥐고 있지 않는다: 소유자가 닫힌 저장소에 쥔 ``mode=ro`` 연결이 그 자리에 -wal·-shm 을 남기고,
    immutable 연결은 쥔 동안 새 줄을 보지 못하기 때문이다. 읽은 뒤 그 자리가 바뀌었으면 줄을 버리고
    :class:`PartnerChangedWhileRead` 로 올린다.
    """

    def __init__(self, name: str, store_id: str, coordinate: Dict[str, str], reopen: Callable[[], OtherProject],
                 read_seconds: Optional[float], monotonic: Callable[[], float]) -> None:
        self._name, self._store_id, self._coordinate = name, store_id, dict(coordinate)
        self._reopen, self._read_seconds, self._monotonic = reopen, read_seconds, monotonic

    @property
    def name(self) -> str:
        return self._name

    @property
    def store_id(self) -> str:
        return self._store_id

    def coordinate(self) -> Dict[str, str]:
        return dict(self._coordinate)

    def rows_to(self, partner_store_id: str, thread_id: Optional[str] = None) -> Tuple[MessageRow, ...]:
        try:
            project = self._reopen()
        except (OtherProjectRefused, OtherProjectUnreadable) as not_opened:
            logger.warning("project messages of %s not read — %s", self._name, not_opened)
            raise PartnerUnreadable(READ_FAILED, f"{self._name!r} could not be opened again: {not_opened.detail}") \
                from not_opened
        with project:
            if is_sealed_store(project.connection):
                raise PartnerSealed(self._name)
            rows = self._read(project, partner_store_id, thread_id)
            moved = project.changed_while_read()
        if moved is not None:
            logger.warning("project messages of %s thrown away — %s why=%s", self._name, moved, READ_CHANGED)
            raise PartnerChangedWhileRead(self._name, moved)
        return rows

    def _read(self, project: OtherProject, partner_store_id: str,
              thread_id: Optional[str]) -> Tuple[MessageRow, ...]:
        connection = project.connection
        deadline = None if self._read_seconds is None else self._monotonic() + self._read_seconds
        if deadline is not None:
            connection.set_progress_handler(lambda: 1 if self._monotonic() > deadline else 0, _PROGRESS_STEPS)
        try:
            return ProjectMessageStore(connection).rows_to(partner_store_id, thread_id)
        except sqlite3.Error as failed:
            timed_out = deadline is not None and self._monotonic() > deadline
            logger.warning("project messages of %s not read — %s", self._name, failed)
            raise PartnerUnreadable(READ_TIMEOUT if timed_out else READ_FAILED,
                                    f"{self._name!r} could not be read: {failed}") from failed
        finally:
            if deadline is not None:
                connection.set_progress_handler(None, 0)

    def close(self) -> None:
        """쥔 연결이 없으므로 닫을 것이 없다."""

    def __enter__(self) -> "_DirectPartner":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def open_message_partner(
    project_text: str,
    registry_directory: Optional[Path],
    own_store_id: str,
    *,
    read_seconds: Optional[float] = None,
    monotonic: Callable[[], float] = time.monotonic,
) -> MessagePartner:
    """The partner *project_text* names, opened for reading its messages — the refusals are the module doc's three."""
    def reopen() -> OtherProject:
        return open_other_project(project_text, registry_directory, own_store_id)

    try:
        project = reopen()
    except OtherProjectUnreadable as denied:
        # The OS judges a direct partner: a store it will not let this account read.
        raise PartnerUnreadable(READ_FAILED, denied.detail) from denied
    # 정체와 봉인만 보고 닫는다 — 줄은 읽을 때마다 새로 연다.
    with project:
        if is_sealed_store(project.connection):
            raise PartnerSealed(project.name)
        name, store_id, coordinate = project.name, project.store_id, project.coordinate()
    return _DirectPartner(name, store_id, coordinate, reopen, read_seconds, monotonic)


# One project's read in :func:`rows_of_every_partner`, in seconds: a slow store does not hold the others up.
PROJECT_READ_SECONDS = 1.0
SEALED = "other_project_sealed"


@dataclass(frozen=True)
class PartnerRows:
    """What one other project wrote to this one (at least one row)."""

    name: str
    store_id: str
    coordinate: Dict[str, str]
    rows: Tuple[MessageRow, ...]


@dataclass(frozen=True)
class UnreadableProject:
    """A registered project whose messages could not be read, and why — told, never left out."""

    project_name: str
    reason_tag: str


def rows_of_every_partner(
    own_store_id: str,
    registry_directory: Optional[Path],
    read_seconds: float = PROJECT_READ_SECONDS,
    monotonic: Callable[[], float] = time.monotonic,
) -> Tuple[List[PartnerRows], List[UnreadableProject]]:
    """The rows every other registered project wrote to *own_store_id*, and the projects that could not be read."""
    if registry_directory is None:
        return [], []
    try:
        entries = ProjectRegistry(registry_directory).entries()
    except RegistryUnreadable as broken:
        logger.warning("project messages — the registry is unreadable: %s", broken)
        return [], [UnreadableProject("(registry)", "registry_unreadable")]
    found: List[PartnerRows] = []
    unreadable: List[UnreadableProject] = []
    for entry in entries:
        if entry.store_id == own_store_id:
            continue
        name = entry.name
        try:
            with open_message_partner(entry.store_id, registry_directory, own_store_id, read_seconds=read_seconds,
                                      monotonic=monotonic) as partner:
                name = partner.name
                rows = partner.rows_to(own_store_id)
                if rows:
                    found.append(PartnerRows(name, partner.store_id, partner.coordinate(), rows))
        except PartnerSealed:
            unreadable.append(UnreadableProject(name, SEALED))
        except (OtherProjectRefused, PartnerUnreadable) as refused:
            unreadable.append(UnreadableProject(name, refused.reason_tag))
    for one in unreadable:
        logger.warning("project messages — %s not read: %s", one.project_name, one.reason_tag)
    return found, unreadable


__all__ = [
    "MessagePartner",
    "PROJECT_READ_SECONDS",
    "PartnerRows",
    "SEALED",
    "UnreadableProject",
    "rows_of_every_partner",
    "PartnerChangedWhileRead",
    "PartnerSealed",
    "PartnerUnreadable",
    "READ_CHANGED",
    "READ_FAILED",
    "READ_TIMEOUT",
    "open_message_partner",
]
