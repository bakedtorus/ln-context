"""project_registry_prune — 설치기가 등록부를 지키는 두 가드.

1. 임시 경로 가드: 등록할 자리나 그 저장소가 OS 임시 디렉터리 아래이고 등록부는 그 밖(실제 runtime home)이면 공용
   등록부에 적지 않는다. 시험 무대가 남긴 줄이 사라진 자리를 가리키며 쌓이는 길을 막는다. 등록부도 임시
   디렉터리 안이면 격리된 시험이므로 막지 않는다.
2. direct 낡은 줄 정리: 등록부 잠금 아래 기존 direct 줄마다 저장소 디렉터리와 저장소 파일이 있는지, 읽기 전용으로 연
   저장소의 store_id 가 줄과 같은지를 잰다. 부재가 확정되었거나 다른 store_id 가 확정된 줄만 걷는다.
   읽기가 잠금 경합·권한 따위로 판정하지 못한 줄은 걷지 않는다.

★**모듈 경계**: 이 모듈은 등록부 파일 꼴과 읽기 계약을 바꾸지 않는다. 저장소의 store_id 를 읽는 일은
부르는 쪽의 *read_store_id* 하나로 받는다.
"""

from __future__ import annotations

import logging
import os
import tempfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path

from lncontext.store.store_discovery import canonical_path
from lncontext.store.store_qualification import STORE_FILE_NAME
from lncontextservice.access.project_registry import MODE_DIRECT, ProjectRegistry, RegistryEntry

logger = logging.getLogger(__name__)

# OS 임시 디렉터리의 이름들 — 고정 자리와, 그 자리를 말하는 환경 변수.
FIXED_TEMP_ROOTS = ("/tmp", "/private/tmp", "/var/folders", "/private/var/folders")
TEMP_ROOT_VARIABLES = ("TMPDIR", "TEMP", "TMP")

ReadStoreId = Callable[[Path], str]


def temp_roots(environment: Mapping[str, str]) -> tuple[Path, ...]:
    """*environment* 와 이 프로세스가 아는 OS 임시 루트들 — 정규화한 경로, 겹침 없이."""
    names: list[str] = [tempfile.gettempdir(), *FIXED_TEMP_ROOTS]
    names.extend(value for value in (environment.get(name) for name in TEMP_ROOT_VARIABLES) if value)
    roots: list[Path] = []
    for name in names:
        root = canonical_path(Path(name))
        if root not in roots:
            roots.append(root)
    return tuple(roots)


def is_under_temp_root(path: Path, roots: Sequence[Path]) -> bool:
    """*path* 가 임시 루트 가운데 하나 아래(또는 그 자리)인가 — 경로 성분으로 가른다, 문자열 접두가 아니다."""
    place = canonical_path(Path(path))
    return any(place.is_relative_to(canonical_path(Path(root))) for root in roots)


def temporary_place_skip(places: Iterable[Path | None], registry_directory: Path,
                         roots: Sequence[Path]) -> str | None:
    """공용 등록부에 적지 말아야 하면 그 사유 — 등록부도 임시 루트 안이면(격리된 시험) None."""
    if is_under_temp_root(registry_directory, roots):
        return None
    for place in places:
        if place is not None and is_under_temp_root(place, roots):
            return (f"skipped temporary path {canonical_path(place)}: it lies under an OS temporary directory and "
                    f"the registry at {canonical_path(registry_directory)} is a real runtime home")
    return None


def _absent(path: Path) -> bool | None:
    """True 면 부재 확정, False 면 있다, None 이면 판정하지 못했다(권한 따위)."""
    try:
        os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError as unknown:
        logger.warning("project registry prune — could not stat %s why=%s", path, type(unknown).__name__)
        return None
    return False


def stale_reason(entry: RegistryEntry, read_store_id: ReadStoreId) -> str | None:
    """direct 줄이 낡았음이 확정되면 그 사유 — 살아 있거나 판정하지 못하면 None."""
    if entry.mode != MODE_DIRECT or not entry.store_directory:
        return None
    directory = Path(entry.store_directory)
    gone = _absent(directory)
    if gone:
        return "store directory is gone"
    if gone is None:
        return None
    database = directory / STORE_FILE_NAME
    gone = _absent(database)
    if gone:
        return "store file is gone"
    if gone is None:
        return None
    try:
        store_id = read_store_id(database)
    except FileNotFoundError:
        return "store file is gone"
    except Exception as unreadable:  # noqa: BLE001 — 잠금 경합·권한·깨진 파일은 판정 불가 — 걷지 않는다.
        logger.warning("project registry prune — kept %s: the store could not be read why=%s: %s",
                       entry.store_id, type(unreadable).__name__, unreadable)
        return None
    if store_id != entry.store_id:
        return f"the store there is now store {store_id[:8]}"
    return None


def prune_stale_direct_locked(registry: ProjectRegistry, read_store_id: ReadStoreId,
                              spared: Callable[[RegistryEntry], bool] = lambda entry: False) -> str:
    """잠금 아래에서 낡은 direct 줄을 걷고 결과에 덧붙일 말을 — 걷은 줄이 없으면 빈 말.

    *spared* 가 참인 줄은 재지 않는다 — 이 걸음이 지금 등록하는 저장소의 줄은 등록 갈래가 다룬다.
    """
    entries = list(registry.entries())
    pruned: list[str] = []
    kept: list[RegistryEntry] = []
    for entry in entries:
        reason = None if spared(entry) else stale_reason(entry, read_store_id)
        if reason is None:
            kept.append(entry)
            continue
        pruned.append(f"{entry.name} at {entry.store_directory} ({reason})")
        logger.warning("project registry prune — removed stale direct row store=%s name=%r at=%s why=%s",
                       entry.store_id, entry.name, entry.store_directory, reason)
    if not pruned:
        return ""
    registry.replace_entries(kept, lock_held=True)
    return f"; pruned {len(pruned)} stale direct rows: {', '.join(pruned)}"


__all__ = [
    "FIXED_TEMP_ROOTS",
    "TEMP_ROOT_VARIABLES",
    "is_under_temp_root",
    "prune_stale_direct_locked",
    "stale_reason",
    "temp_roots",
    "temporary_place_skip",
]
