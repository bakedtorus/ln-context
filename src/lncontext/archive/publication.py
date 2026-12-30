"""Shared destination lock and recoverable directory publication."""

from contextlib import contextmanager
import logging
from pathlib import Path
import shutil
from typing import AbstractSet, Iterator, Optional

from lnportableio.file_lock import exclusive_file_lock
from lncontext.archive.archive_manifest import MANIFEST_NAME
from lncontext.archive.sealed_record_tables import SEALED_RECORDS_NAME, VERSION_MIX_HINT
from lncontext.body.schema import expected_shape

LINES_SUFFIX = ".jsonl"
# The one file a sealed export publishes in place of the tables and manifest, when an encryption
# policy seals the whole bundle under the project vault's DEK.
SEALED_BUNDLE_NAME = "backup.sealed"
logger = logging.getLogger(__name__)


def plain_file_name(name: str) -> bool:
    """디렉터리를 벗어나지 않는 평이한 파일 이름인가 — 백업 묶음을 내는 쪽과 받는 쪽이 같은 규칙을 읽는다."""
    return bool(name) and name not in (".", "..") and not any(
        mark in name for mark in ("/", "\\", "\0")
    )


def backup_file_names() -> frozenset[str]:
    """Archive schema is the sole source of permitted destination names, with the sealed bundle's one file and the one
    file of the sealed-record tables beside the schema."""
    return frozenset({
        MANIFEST_NAME, SEALED_BUNDLE_NAME, SEALED_RECORDS_NAME,
        *(table + LINES_SUFFIX for table in expected_shape()),
    })

@contextmanager
def publication_lock(target: Path) -> Iterator[None]:
    target = target.resolve()
    with exclusive_file_lock(target.with_name(f".{target.name}.publish.lock"), timeout=30):
        yield


def require_backup_directory(target: Path, allowed_names: AbstractSet[str]) -> None:
    """Never replace a directory containing anything other than backup files."""
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise OSError(f"backup destination is not a plain directory: {target}")
    if not target.exists():
        return
    for entry in target.iterdir():
        if entry.name not in allowed_names or entry.is_symlink() or not entry.is_file():
            logger.warning("backup publication refused: unrelated entry %s", entry)
            # A plain table file this code does not know is what a newer export leaves.
            stray_table = entry.is_file() and not entry.is_symlink() and entry.name.endswith(LINES_SUFFIX)
            raise OSError(f"backup destination contains a non-backup entry: {entry}"
                          + (f". {VERSION_MIX_HINT}" if stray_table else ""))


def recover_previous(
    target: Path, allowed_names: AbstractSet[str], *, stale_before: Optional[float] = None,
) -> None:
    """Validate every candidate before mutations; caller holds publication lock.

    Incoming cleanup additionally requires the retrieval lock and a stale cutoff.
    Partial downloads need only safe names, not a complete archive manifest.
    """
    require_backup_directory(target, allowed_names)
    siblings = list(target.parent.iterdir())
    previous = sorted(
        (path for path in siblings if path.name.startswith(f"{target.name}.previous-")),
        key=lambda path: path.lstat().st_mtime_ns,
    )
    incoming = [path for path in siblings
                if stale_before is not None
                and path.name.startswith(f"{target.name}.incoming-")
                and path.lstat().st_mtime <= stale_before]
    for path in (*previous, *incoming):
        require_backup_directory(path, allowed_names)
    if not target.exists() and previous:
        restored = previous.pop()
        logger.warning("restoring interrupted backup publication %s -> %s", restored, target)
        restored.rename(target)
    for path in (*previous, *incoming):
        logger.debug("removing checked backup remainder %s", path)
        shutil.rmtree(path)


def swap_directories(target: Path, incoming: Path, previous: Path) -> None:
    """Caller holds the publication lock; rollback preserves the last complete backup."""
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise OSError(f"backup destination is not a plain directory: {target}")
    if previous.exists() or previous.is_symlink():
        raise FileExistsError(f"backup previous path already exists: {previous}")
    moved = target.exists()
    if moved:
        target.rename(previous)
    try:
        incoming.rename(target)
    except BaseException:
        if moved:
            previous.rename(target)
        raise
    shutil.rmtree(previous, ignore_errors=True)
