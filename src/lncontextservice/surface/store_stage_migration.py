"""store_stage_migration — 저장소 디렉터리 하나를 stage 식별자로 옮기는 일 전부.

부르는 쪽은 설치기의 걸음이다 — 옮기기 전의 저장소는 새 코드로 열리지 않는다.

차례가 뜻을 갖는다: 옮길 것이 있는지 묻고 → 계획을 세우고(사람에게 물어야 하면 여기서 멈춘다 — 사본도 남기지 않는다) →
작업 사본에서 먼저 옮겨 node 마다 대조하고(다르면 여기서 멈춘다) → 사본을 남기고 → 한 트랜잭션으로 옮긴다.
남기는 사본은 저장소 옆의 파일 하나이고 지우지 않는다: 옮긴 뒤 무엇이 잘못되면 그 파일이 되돌릴 자리다. 작업 사본은 제
디렉터리에 떠서 어느 끝에서도 지운다.
"""

from __future__ import annotations

import logging
import shutil
import sqlite3
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.schema import install_schema
from lncontext.body.store_identity import StoreIdentity
from lncontext.body.stage_definition_migration import (
    MigrationRefused,
    NameMigration,
    migrate_store,
    needs_migration,
    plan_for_names,
    stored_words,
)
from lncontext.body.stage_migration_comparison import (
    MigrationChangedRecords,
    definition_before,
    difference_after,
    words_by_node,
)
from lncontext.body.stage_names_answer import answer_beside
from lncontext.store.external_store_marker import refuse_external_store
from lncontext.store.sqlite_database import open_database
from lncontext.store.store_ownership import store_ownership
from lncontext.store.store_qualification import DOMAIN_FILE_NAME, STORE_FILE_NAME
from lncontext.body.domain_definition import load_domain_definition
from lnportableio.sqlite_read_only import read_read_only

logger = logging.getLogger(__name__)

COPY_NAME = "store-before-stage-ids-{stamp}.sqlite3"
REHEARSAL_PREFIX = "store-migration-rehearsal-"


@dataclass(frozen=True)
class StageMigrationResult:
    """옮긴 결과 하나 — 옮기지 않았으면 *copy* 가 ``None`` 이다."""

    moved: bool
    stage_names: tuple[str, ...] = ()
    copy: Optional[Path] = None


def store_definition_before(site: Path) -> Optional[ProcessDefinition]:
    """옮기기 전 저장소의 옛 표 — 도메인 파일이 없으면 ``None``(제품의 이름으로 산 저장소)."""
    domain = site / DOMAIN_FILE_NAME
    return load_domain_definition(str(domain)) if domain.is_file() else None


def migrate_site(
    site: Path,
    answer: Optional[bool] = None,
    clock: Callable[[], float] = time.time,
    connection: Optional[sqlite3.Connection] = None,
) -> StageMigrationResult:
    """*site* (``.ln_context``)의 저장소를 옮긴다 — 옮길 것이 없으면 아무것도 하지 않는다.

    *connection* 을 주면 그 연결을 쓰고 닫지 않는다(소유 서비스). 못 옮기는 까닭은 :class:`MigrationRefused` 의 갈래로
    올라가고, 그때 저장소도 디렉터리도 그대로다.
    """
    database = site / STORE_FILE_NAME
    if not database.is_file():
        return StageMigrationResult(False)
    if connection is not None:
        return _migrate_opened(site, database, connection, answer, clock)
    # Only a store that needs moving is written, and only then does this process take its ownership:
    # a store an open session owns and that needs nothing is left alone without a refusal. The look is read-only:
    # a writing connection would turn a DELETE journal into WAL before the ownership refused.
    refuse_external_store(str(database))
    if not read_read_only(database, needs_migration):
        return StageMigrationResult(False)
    with store_ownership(str(database)):
        opened = open_database(str(database))
        try:
            return _migrate_opened(site, database, opened, answer, clock)
        finally:
            opened.close()


def _migrate_opened(
    site: Path,
    database: Path,
    opened: sqlite3.Connection,
    answer: Optional[bool],
    clock: Callable[[], float],
) -> StageMigrationResult:
    """The migration on a connection the caller owns and closes."""
    if not needs_migration(opened):
        return StageMigrationResult(False)
    old = store_definition_before(site)
    plan: NameMigration = plan_for_names(
        old, stored_words(opened), answer_beside(site) if answer is None else answer,
        store_id=StoreIdentity.read(opened).store_id,
    )
    _rehearse(site, opened, plan, old, clock)
    copy = site / COPY_NAME.format(stamp=time.strftime("%Y%m%dT%H%M%SZ", time.gmtime(clock())))
    opened.execute("VACUUM INTO ?", (str(copy),))
    copy.chmod(0o600)
    migrate_store(opened, plan, clock())
    names = tuple(one.name for one in plan.definition.stages)
    logger.warning("store %s now keeps stage ids (%d stages); the store as it was is %s", database, len(names), copy)
    return StageMigrationResult(True, names, copy)


def _sweep_abandoned_rehearsals(site: Path) -> None:
    """앞의 이행이 도중에 죽어 남긴 작업 사본 디렉터리를 지운다 — 지운 이름마다 warning 한 줄.

    이 함수는 이 이행이 제 사본을 뜨기 직전에만 불린다. 그 자리의 작업 사본 디렉터리는 언제나 한 이행의 것이고 그 이행의
    finally 가 지우므로, 이때 남아 있는 것은 끝나지 못한 이행의 것이다.
    """
    for found in sorted(site.glob(REHEARSAL_PREFIX + "*")):
        if not found.is_dir():
            continue
        shutil.rmtree(found)
        logger.warning(
            "removed %s — a working copy left by a store migration that did not finish why=abandoned_rehearsal", found,
        )


def _rehearse(
    site: Path,
    opened: sqlite3.Connection,
    plan: NameMigration,
    old: Optional[ProcessDefinition],
    clock: Callable[[], float],
) -> None:
    """작업 사본에서 옮겨 대조한다 — 다르면 :class:`MigrationChangedRecords` 이고 저장소는 그대로다.

    저장소와 같은 자리의 새 디렉터리(주인만 읽는다)에 뜬다 — 사본의 -wal·-shm 까지 디렉터리 하나로 지운다. 뜨기 전에, 앞의
    이행이 도중에 죽어 남긴 같은 꼴의 디렉터리를 먼저 걷는다.
    """
    _sweep_abandoned_rehearsals(site)
    directory = Path(tempfile.mkdtemp(prefix=REHEARSAL_PREFIX, dir=site))
    try:
        copy = directory / STORE_FILE_NAME
        opened.execute("VACUUM INTO ?", (str(copy),))
        copy.chmod(0o600)
        rehearsed = open_database(str(copy))
        try:
            words = words_by_node(rehearsed)
            migrate_store(rehearsed, plan, clock())
            install_schema(rehearsed)
            found = difference_after(
                rehearsed, words, definition_before(plan, old), plan.definition.process_definition(),
            )
        finally:
            rehearsed.close()
    finally:
        shutil.rmtree(directory)
    if found:
        logger.error(
            "store %s is not moved to stage ids — on a copy the stage names of %s and the states of %s came out "
            "otherwise why=migration_changes_records", site / STORE_FILE_NAME, found.renamed_nos,
            found.otherwise_folded_nos,
        )
        raise MigrationChangedRecords(found)


__all__ = [
    "MigrationChangedRecords",
    "MigrationRefused",
    "StageMigrationResult",
    "migrate_site",
    "store_definition_before",
]
