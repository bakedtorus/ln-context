"""project_registry — 실행 환경 하나의 프로젝트 등록부.

다른 프로젝트를 이름이나 store_id 앞부분으로 찾으려면 그 저장소를 아는 등록부가 있어야 한다. 등록부는 runtime
home 뿌리의 ``project_registry.json`` 파일 하나이고, store_id마다 줄 하나가 **저장소의 위치**, 곧 발견 규칙이 고른
저장소 디렉터리(redirect를 따라간 자리)를 든다. 한 저장소를 쓰는 자리(본체와 워크트리)가 여럿이어도 줄은 하나이고,
설치기를 돌린 자리는 ``registered_from`` 으로만 남는다. 여는 쪽은 줄의 위치 칸만으로 연다.

★**파일의 꼴과 읽기는 따로 산다**: :mod:`~lncontextservice.access.project_registry_file` 이 줄과 읽기를 지고, 이 모듈은
쓰기·잠금·해소를 진다.

★**쓰는 것은 설치기뿐이다**: :meth:`ProjectRegistry.replace_entries` 는 옆의
``project_registry.lock`` 을 배타로 잡은 채 임시 파일에 써서 통째로 갈아 끼운다. 저장소를 여는 프로세스는
:meth:`ProjectRegistry.entries` 로 읽기만 한다. 등록부 때문에 프로세스가 멈추는 일은 없다 — 등록부는 남이 찾을 때만
쓰인다. 예외는 줄의 이름 사본 하나다: 저장소의 이름을 바꾼 쪽이 :meth:`ProjectRegistry.sync_name` 으로 이미 있는
줄의 ``name`` 만 저장소의 지금 이름에 맞춘다. 줄을 더하거나 자리를 옮기지 않는다.

★**읽지 못한 등록부를 빈 것으로 접지 않는다**: 파일이 없으면 빈 등록부이지만, 있는데 꼴이 틀리거나
판을 모르면 :class:`RegistryUnreadable` 로 크게 올린다.

★**해소의 차례**: *project_text* 가 8자 이상의 16진이면 store_id 앞부분으로 먼저 찾는다. 하나면 그
줄, 둘 이상이면 모호하다. 그다음 이름 사본과 글자 그대로 맞춘다. 고른 줄의 자리를 열어 store_id를 대조하는 일은
여는 쪽(:mod:`~lncontextservice.surface` 의 다른 프로젝트 읽기)이 진다 — 이 잎은 파일과 줄만 안다.
"""

from __future__ import annotations

import json
import logging
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable, Optional, Sequence, Tuple

from lncontextservice.access.project_registry_file import (
    MODE_DIRECT,
    MODES,
    REGISTRY_FILE_NAME,
    REGISTRY_LOCK_NAME,
    REGISTRY_VERSION,
    STORE_ID_PATTERN,
    RegistryEntry,
    RegistryUnreadable,
    entries_of,
)
from lnportableio.file_lock import exclusive_file_lock
from lnportableio.replacing_file import DURABILITY_FILE, MODE_FROM_UMASK, replace_text
from lnportableio.text_file import read_text

logger = logging.getLogger(__name__)

LOCK_TIMEOUT_SECONDS = 10.0

# store_id 앞부분으로 읽는 최소 길이 — 좌표가 싣는 앞 8자와 같다.
STORE_ID_PREFIX_MIN = 8

# 해소의 거절 사유 — 다른 프로젝트 읽기 문이 그대로 싣는다.
PROJECT_AMBIGUOUS = "project_ambiguous"
PROJECT_UNREGISTERED = "project_unregistered"


class ProjectNotResolved(LookupError):
    """*project_text* 가 줄 하나로 풀리지 않았다 — *reason_tag* 와 후보 줄들을 싣는다."""

    def __init__(self, reason_tag: str, project_text: str, candidates: Sequence["RegistryEntry"] = ()) -> None:
        super().__init__(f"project {project_text!r} not resolved — {reason_tag}")
        self.reason_tag = reason_tag
        self.project_text = project_text
        self.candidates = tuple(candidates)


class ProjectRegistry:
    """runtime home 뿌리 *directory* 의 등록부 파일 하나."""

    def __init__(self, directory: Path) -> None:
        self._path = Path(directory) / REGISTRY_FILE_NAME
        self._lock = Path(directory) / REGISTRY_LOCK_NAME

    def path(self) -> Path:
        return self._path

    def entries(self) -> Tuple[RegistryEntry, ...]:
        """지금의 줄들 — 파일이 없으면 빈 튜플, 읽을 수 없으면 :class:`RegistryUnreadable`."""
        if not self._path.exists():
            return ()
        try:
            document = json.loads(read_text(self._path))
        except (OSError, ValueError) as unreadable:
            logger.error("project registry unreadable — %s why=%s", self._path, type(unreadable).__name__)
            raise RegistryUnreadable(f"{self._path} could not be read: {unreadable}") from unreadable
        return entries_of(document, self._path)

    def replace_entries(self, entries: Sequence[RegistryEntry], *, lock_held: bool = False) -> None:
        """줄들을 통째로 갈아 쓴다 — 설치기만 부른다. store_id 가 겹치면 쓰지 않고 올린다.

        *lock_held* 는 부르는 쪽이 이미 :meth:`locked` 안에 있다는 뜻이다 — 잠금은 재진입하지 않으므로 그때는 다시
        잡지 않는다.
        """
        identities = [entry.store_id for entry in entries]
        if len(set(identities)) != len(identities):
            raise ValueError("a project registry holds one entry per store_id")
        body = json.dumps(
            {"version": REGISTRY_VERSION, "entries": [entry.document() for entry in entries]},
            ensure_ascii=False, indent=2, sort_keys=True,
        ) + "\n"
        if lock_held:
            replace_text(self._path, body, durability=DURABILITY_FILE, mode=MODE_FROM_UMASK)
        else:
            with exclusive_file_lock(self._lock, LOCK_TIMEOUT_SECONDS):
                replace_text(self._path, body, durability=DURABILITY_FILE, mode=MODE_FROM_UMASK)
        logger.info("project registry written — %s entries=%d", self._path, len(entries))

    def sync_name(self, store_id: str, read_current_name: Callable[[], Optional[str]]) -> bool:
        """The row of *store_id* takes the name its store holds now; whether the row changed.

        *read_current_name* reads the store inside the lock, so of two changes that overlap the one that comes here last
        writes the name the store ended with, whichever wrote the store first. A store without a name (``None``) leaves
        the row as it is, and one with no row here is left without one, since registering is the installer's."""
        with self.locked():
            entries = self.entries()
            if not any(entry.store_id == store_id for entry in entries):
                return False
            name = read_current_name()
            if name is None:
                return False
            renamed = tuple(replace(entry, name=name) if entry.store_id == store_id else entry for entry in entries)
            if renamed == entries:
                return False
            self.replace_entries(renamed, lock_held=True)
        logger.info("project registry row renamed — store=%s name=%r", store_id[:STORE_ID_PREFIX_MIN], name)
        return True

    def locked(self) -> Any:
        """설치기가 읽고-고르고-쓰는 동안 쥘 잠금 — ``with registry.locked:``."""
        return exclusive_file_lock(self._lock, LOCK_TIMEOUT_SECONDS)


def resolve_entry(entries: Sequence[RegistryEntry], project_text: str) -> RegistryEntry:
    """*project_text* 를 줄 하나로 푼다 — store_id 앞부분이 먼저, 그다음 이름 사본."""
    text = project_text.strip()
    if len(text) >= STORE_ID_PREFIX_MIN and STORE_ID_PATTERN.match(text):
        by_identity = [entry for entry in entries if entry.store_id.startswith(text)]
        if len(by_identity) == 1:
            return by_identity[0]
        if len(by_identity) > 1:
            raise ProjectNotResolved(PROJECT_AMBIGUOUS, project_text, by_identity)
    by_name = [entry for entry in entries if entry.name == text]
    if len(by_name) == 1:
        return by_name[0]
    if len(by_name) > 1:
        raise ProjectNotResolved(PROJECT_AMBIGUOUS, project_text, by_name)
    raise ProjectNotResolved(PROJECT_UNREGISTERED, project_text)


__all__ = [
    "MODE_DIRECT",
    "PROJECT_AMBIGUOUS",
    "PROJECT_UNREGISTERED",
    "ProjectNotResolved",
    "ProjectRegistry",
    "MODES",
    "REGISTRY_VERSION",
    "REGISTRY_FILE_NAME",
    "REGISTRY_LOCK_NAME",
    "RegistryEntry",
    "RegistryUnreadable",
    "STORE_ID_PREFIX_MIN",
    "resolve_entry",
]
