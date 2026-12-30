"""OldStageNames — 정의가 서기 전의 보관물(stage 를 이름으로 적은 것)을 붓는 동안 식별자로 옮긴다.

이행과 같은 계획(:func:`~lncontext.body.stage_definition_migration.plan_for_names`)을 쓴다: 제품의 이름(지금 것과 전에 쓰던
것)이면 물을 것이 없고, 제 이름을 쓰던 저장소는 그 저장소의 옛 ``domain.json`` 을 명시 인자로 받는다. 못 정하면 아무것도
붓지 않고, 갈 길을 문장으로 싣는다.

모듈 경계: 보관물의 자리와 옛 표와 답을 명시 인자로 받는다. 붓는 일은 :class:`~lncontext.archive.store_archive.StoreArchive`
가 진다.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from lncontext.archive.archive_manifest import ArchiveManifest
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.stage_definition_migration import (
    MigrationRefused,
    NameMigration,
    NamesNeedAnAnswer,
    UnknownStageWords,
    plan_for_names,
)
from lncontext.body.stage_definition_store import STAGE_DEFINITION_TABLE
from lncontext.body.stage_names_answer import ANSWER_FILE_NAME, ANSWER_KEY
from lncontext.body.store_identity import IDENTITY_TABLE
from lncontext.store.store_qualification import DOMAIN_FILE_NAME
from lnportableio.text_file import open_text

logger = logging.getLogger(__name__)

REVISIONS, OLD_COLUMN, NEW_COLUMN = "item_revision", "stage_tag", "stage_id"
LINES = ".jsonl"


class OldBackupRefused(RuntimeError):
    """옛 보관물의 stage 를 정하지 못했다 — 아무것도 붓지 않았다."""


def writes_names(manifest: ArchiveManifest) -> bool:
    """stage 를 이름으로 적은 보관물인가."""
    shape = manifest.tables.get(REVISIONS)
    return shape is not None and OLD_COLUMN in shape.columns and STAGE_DEFINITION_TABLE not in manifest.tables


def plan_of(
    directory: Path, old: Optional[ProcessDefinition], takes_product_chain: Optional[bool], *, target_store_id: str,
) -> NameMigration:
    """그 보관물의 이름마다의 식별자와 첫 판 — 못 정하면 갈 길을 실은 :class:`OldBackupRefused`.

    *target_store_id* 는 부어지는 저장소의 식별자다. 저장소의 식별자가 서기 전의 보관물은 그것을 제 식별자로 이어 쓰므로,
    제 이름의 stage 도 거기서 식별자를 받는다 — 빈 값에서 계산하면 남남인 저장소의 같은 글자가 한 식별자가 된다.
    """
    words: Counter[str] = Counter()
    for row in _rows(directory, REVISIONS):
        if row.get(OLD_COLUMN) is not None:
            words[str(row[OLD_COLUMN])] += 1
    identity = next(iter(_rows(directory, IDENTITY_TABLE)), None)
    if identity is None:
        logger.warning("the backup in %s names no store — its own stages take ids of the store it is poured into", directory)
    store_id = target_store_id if identity is None else str(identity["store_id"])
    try:
        return plan_for_names(old, words, takes_product_chain, store_id=store_id)
    except MigrationRefused as refused:
        logger.error("a backup from before the stage definition was not poured — %s", refused)
        raise OldBackupRefused(
            f"this backup was written before stages had a definition, and its stages were not settled: {refused}. "
            f"{_way_of(refused, stands=old is not None)}; or begin a new store, add this backup as a source "
            "(python3 -m lncontext.recovery.cli add-source) and answer its stage names in plan_recovery_merge"
        ) from refused


def _way_of(refused: MigrationRefused, *, stands: bool) -> str:
    """못 정한 까닭 하나를 푸는 길 — *stands* 는 저장소 옆에 ``domain.json`` 이 있는가다."""
    if isinstance(refused, NamesNeedAnAnswer):
        return (
            f"Write {{\"{ANSWER_KEY}\": true}} to {ANSWER_FILE_NAME} beside the store file when these are the product's "
            f"stages under other names, or {{\"{ANSWER_KEY}\": false}} when they are the project's own, and pour again; the "
            "answer cannot be changed afterwards, so it is the person's"
        )
    if isinstance(refused, UnknownStageWords) and not stands:
        return f"Put the {DOMAIN_FILE_NAME} of that project beside the store file and pour again"
    if isinstance(refused, UnknownStageWords):
        return (
            f"The {DOMAIN_FILE_NAME} beside the store file does not have these words: replace it by the one this backup was "
            "written under and pour again"
        )
    return f"Correct what the {DOMAIN_FILE_NAME} beside the store file breaks and pour again"


def adapted(manifest: ArchiveManifest) -> ArchiveManifest:
    """그 보관물의 형태를 지금 형태로 — 판의 칸 이름 하나만 다르다."""
    shape = manifest.tables[REVISIONS]
    columns = tuple(NEW_COLUMN if one == OLD_COLUMN else one for one in shape.columns)
    return replace(manifest, tables={**manifest.tables, REVISIONS: replace(shape, columns=columns)})


def moved_row(row: Mapping[str, Any], plan: NameMigration) -> Dict[str, Any]:
    """판 한 줄을 지금 형태로."""
    word = row.get(OLD_COLUMN)
    kept = {key: value for key, value in row.items() if key != OLD_COLUMN}
    return {**kept, NEW_COLUMN: None if word is None else plan.id_by_word[str(word)]}


def _rows(directory: Path, table: str) -> "list[Dict[str, Any]]":
    path = directory / f"{table}{LINES}"
    if not path.is_file():
        return []
    with open_text(path) as source:
        return [json.loads(line) for line in source if line.strip()]


__all__ = ["OldBackupRefused", "adapted", "moved_row", "plan_of", "writes_names"]
