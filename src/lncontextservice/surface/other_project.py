"""other_project — 다른 프로젝트 저장소를 읽기 전용으로 여는 한 자리.

읽기 문 열 개의 ``project_text`` 와 프로젝트 사이 메시지 채널이 함께 이 잎으로 대상을 연다. 차례는
이렇다.

1. 등록부(:mod:`~lncontextservice.access.project_registry`)를 읽어 *project_text* 를 줄 하나로 푼다. 등록부를 읽지
   못하면 ``registry_unreadable``, 풀리지 않으면 ``project_ambiguous`` 나 ``project_unregistered`` 다.
2. 줄의 store_id 가 자기 저장소의 것이면 열기 전에 ``project_is_self`` 다.
3. 먼저 중앙 개방 경계(:func:`~lncontext.store.external_store_marker.refuse_external_store`
   )를 지난다 — 그 저장소 옆에 다른 서버의 소유를 적은 파일이 있으면 열지 않고
   ``project_registry_stale`` 이다. 그 뒤 그 자리의 저장소 파일을 :mod:`lnportableio.sqlite_read_only`
   의 한 규칙으로 연다: 소유자가 닫혀 -wal 이 없으면 immutable 로 열어 그 자리에 아무 파일도 만들지
   않고, -wal 이 있으면 ``mode=ro`` 로 연다. 다른 여는 꼴은 없다 — 읽는 쪽은 답하기 전에
   :meth:`OtherProject.changed_while_read` 로 그 사이 바뀌었는지 본다. 파일이 없거나 열린 저장소의
   store_id 가 줄과 다르면 등록부가 낡은 것이니 ``project_registry_stale`` 이고, 그 자리를 다시 등록할 설치기 명령을
   싣는다.
   그 자리를 보거나 열거나 정체를 읽다가 OS 나 sqlite 에 막히면(설계의 direct 판정 = OS 파일 권한)
   :class:`OtherProjectUnreadable` 을 그 자리와 원인과 함께 올린다 — 사고로 넘어지지 않는다.

★**쓰지 않는다**: 연결은 읽기 전용이라 스키마 설치·만료 쓸기·색인 따라잡기가 끼어들 자리가 없다. 대상 파일의
바이트는 이 잎이 바꾸지 않는다.

★**좌표**: 답의 번호는 «이름#store_id 앞 8자:번호» 꼴로 싣는다. 이름은 등록부의 사본이 아니라 열린
저장소의 store_label 이고, 없으면 그 자리의 디렉터리 이름이다.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional

from lninstallbase.installer_names import INSTALLER_MODULE, PROJECT_VERB
from lncontextservice.access.project_registry import (
    STORE_ID_PREFIX_MIN,
    ProjectNotResolved,
    ProjectRegistry,
    RegistryEntry,
    RegistryUnreadable,
    resolve_entry,
)
from lncontext.body.store_identity import StoreIdentity
from lncontext.body.store_label import read_label
from lncontext.store.external_store_marker import ExternalStoreError, refuse_external_store
from lncontext.store.store_qualification import STORE_FILE_NAME
from lnportableio.sqlite_read_only import ReadOnlyOpening, open_read_only

logger = logging.getLogger(__name__)

REGISTRY_ABSENT = "registry_absent"
REGISTRY_UNREADABLE = "registry_unreadable"
PROJECT_IS_SELF = "project_is_self"
PROJECT_REGISTRY_STALE = "project_registry_stale"
# 등록부는 풀렸으나 OS 나 sqlite 가 그 저장소를 이 계정에 읽히지 않는다 — NOT_RECOVERABLE 이다.
OTHER_PROJECT_UNREADABLE = "other_project_unreadable"
# 좌표가 싣는 store_id 앞부분 — 등록부가 프로젝트를 이름하는 앞부분으로 읽는 길이 그대로다.
COORDINATE_ID_CHARS = STORE_ID_PREFIX_MIN
INSTALLER_COMMAND = f"python -m {INSTALLER_MODULE} {PROJECT_VERB}"


class OtherProjectRefused(LookupError):
    """다른 프로젝트를 열지 못했다 — *reason_tag* 와 사람이 읽을 *detail*."""

    def __init__(self, reason_tag: str, detail: str, values: Optional[Dict[str, object]] = None) -> None:
        super().__init__(f"{reason_tag} — {detail}")
        self.reason_tag = reason_tag
        self.detail = detail
        self.values: Dict[str, object] = dict(values or {})


class OtherProjectUnreadable(RuntimeError):
    """등록부가 가리키는 저장소를 이 계정이 읽지 못한다 — *detail* 이 자리와 원인을 말한다."""

    def __init__(self, detail: str) -> None:
        super().__init__(f"{OTHER_PROJECT_UNREADABLE} — {detail}")
        self.reason_tag = OTHER_PROJECT_UNREADABLE
        self.detail = detail


def _unreadable(entry: RegistryEntry, database: Path, failed: BaseException) -> OtherProjectUnreadable:
    logger.error("other project not opened — %s at %s: %s: %s why=%s", entry.name, database, type(failed).__name__,
                 failed, OTHER_PROJECT_UNREADABLE)
    return OtherProjectUnreadable(f"{entry.name!r} at {database} cannot be read by this account — "
                                  f"{type(failed).__name__}: {failed}")


@dataclass
class OtherProject:
    """읽기 전용으로 연 다른 프로젝트 — 다 쓰면 :meth:`close` 한다."""

    connection: sqlite3.Connection
    store_id: str
    name: str
    root: Path
    database_path: Path
    # How the store was opened; None for a connection opened elsewhere.
    opening: Optional[ReadOnlyOpening] = None

    def changed_while_read(self) -> Optional[str]:
        """What moved under an immutable snapshot read; None when the answer stands."""
        return None if self.opening is None else self.opening.changed()

    def coordinate(self) -> Dict[str, str]:
        """답 맨 위에 싣는 프로젝트 좌표 칸."""
        return {"name": self.name, "store_id": self.store_id, "store_id_prefix": self.store_id[:COORDINATE_ID_CHARS]}

    def node_coordinate(self, node_no: int) -> str:
        """«이름#store_id 앞부분:번호»."""
        return f"{self.name}#{self.store_id[:COORDINATE_ID_CHARS]}:{node_no}"

    def close(self) -> None:
        try:
            self.connection.close()
        finally:
            # The Windows shared bytes are held until here, after changed_while_read.
            if self.opening is not None:
                self.opening.release()

    def __enter__(self) -> "OtherProject":
        return self

    def __exit__(self, *_: object) -> None:
        self.close()


def default_registry_directory() -> Optional[Path]:
    """등록부의 자리 — 이 프로세스 환경의 실행 영역 뿌리. 풀 수 없으면 None 과 error 로그."""
    from lnportableio.local_paths import runtime_area
    from lncontextservice.surface.server_environment import process_environment

    try:
        return runtime_area(process_environment(), Path.home()).root
    except ValueError as refused:
        logger.error("project registry has no place — %s why=registry_place_refused", refused)
        return None


def open_other_project(project_text: str, registry_directory: Optional[Path], own_store_id: str) -> OtherProject:
    """*project_text* 의 다른 프로젝트를 읽기 전용으로 연다 — 열지 못하면 :class:`OtherProjectRefused`.

    *registry_directory* 가 None 이면(이 프로세스가 실행 영역을 풀지 못했다) ``registry_absent`` 다. 연 것은 한 읽기
    동안만 쥐고, 답하기 전에 :meth:`OtherProject.changed_while_read` 로 그 사이 바뀌었는지 본다.
    """
    entry = resolve_other_entry(project_text, registry_directory, own_store_id)
    # 줄이 가리키는 저장소를 연다 — 프로젝트 디렉터리를 다시 거치지 않는다.
    root = Path(entry.registered_from)
    database = Path(entry.store_directory) / STORE_FILE_NAME
    try:
        present = database.exists()
    except OSError as denied:
        raise _unreadable(entry, database, denied) from denied
    if not present:
        raise registry_stale(entry, "no store file stands there")
    try:
        refuse_external_store(str(database))
    except ExternalStoreError as external:
        # 중앙 개방 경계: 다른 서버가 소유한 저장소를 열지 않는다.
        raise registry_stale(entry, f"another server owns that store ({external})") from external
    try:
        connection, opening = open_read_only(database)
    except (sqlite3.Error, OSError) as denied:
        raise _unreadable(entry, database, denied) from denied
    try:
        try:
            identity = StoreIdentity.read(connection)
        except (sqlite3.Error, OSError) as denied:
            raise _unreadable(entry, database, denied) from denied
        if identity.store_id != entry.store_id:
            raise registry_stale(entry, f"the store there carries store_id {identity.store_id[:COORDINATE_ID_CHARS]}")
        if identity.store_id == own_store_id:
            raise OtherProjectRefused(PROJECT_IS_SELF, f"{project_text!r} opens this project's own store",
                                      {"store_id": identity.store_id})
        label = read_label(connection) if _has_label_table(connection) else None
    except BaseException:
        # A refused opening lets go of what it holds too — the Windows shared bytes.
        try:
            connection.close()
        finally:
            opening.release()
        raise
    name = label.name if label is not None else root.name
    logger.info("other project opened read-only — %s#%s at %s", name, identity.store_id[:COORDINATE_ID_CHARS], root)
    return OtherProject(connection, identity.store_id, name, root, database, opening)


def resolve_other_entry(project_text: str, registry_directory: Optional[Path], own_store_id: str) -> RegistryEntry:
    """*project_text* 를 등록부의 다른 프로젝트 줄 하나로 푼다 — 열지는 않는다(1·2 걸음).

    *registry_directory* 가 None 이면 ``registry_absent``, 자기 저장소면 ``project_is_self`` 다.
    """
    if registry_directory is None:
        logger.error("other project not opened — %r: no runtime home holds the registry", project_text)
        raise OtherProjectRefused(REGISTRY_ABSENT, "this server has no runtime home that holds the registry")
    entry = _entry_of(project_text, registry_directory)
    if entry.store_id == own_store_id:
        raise OtherProjectRefused(PROJECT_IS_SELF, f"{project_text!r} names this project's own store",
                                  {"store_id": entry.store_id})
    return entry


def _entry_of(project_text: str, registry_directory: Path) -> RegistryEntry:
    try:
        entries = ProjectRegistry(registry_directory).entries()
    except RegistryUnreadable as unreadable:
        raise OtherProjectRefused(REGISTRY_UNREADABLE, str(unreadable)) from unreadable
    try:
        return resolve_entry(entries, project_text)
    except ProjectNotResolved as unresolved:
        candidates = [
            {"name": entry.name, "store_id": entry.store_id[:COORDINATE_ID_CHARS]} for entry in unresolved.candidates
        ]
        detail = (f"{project_text!r} matches {len(candidates)} projects" if candidates
                  else f"{project_text!r} is not in the registry; run {INSTALLER_COMMAND} in that project")
        raise OtherProjectRefused(unresolved.reason_tag, detail, {"candidates": candidates}) from unresolved


def registry_stale(entry: RegistryEntry, why: str) -> OtherProjectRefused:
    """줄이 가리키는 위치가 그 store_id 의 저장소를 들지 않는다 — ``project_registry_stale``."""
    logger.error("project registry stale — store=%s at=%s why=%s", entry.store_id, entry.location(), why)
    return OtherProjectRefused(
        PROJECT_REGISTRY_STALE,
        f"the registry places {entry.name!r} at {entry.location()}, but {why}; run {INSTALLER_COMMAND} where the "
        f"project now is (it was registered from {entry.registered_from})",
        {"root": entry.registered_from, "store_id": entry.store_id},
    )


def _has_label_table(connection: sqlite3.Connection) -> bool:
    row = connection.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'store_label'").fetchone()
    return row is not None


__all__ = [
    "INSTALLER_COMMAND",
    "OtherProject",
    "OTHER_PROJECT_UNREADABLE",
    "OtherProjectRefused",
    "OtherProjectUnreadable",
    "PROJECT_IS_SELF",
    "PROJECT_REGISTRY_STALE",
    "REGISTRY_ABSENT",
    "REGISTRY_UNREADABLE",
    "default_registry_directory",
    "open_other_project",
    "registry_stale",
    "resolve_other_entry",
]
