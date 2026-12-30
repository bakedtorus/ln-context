"""stage_migration_comparison — 옮긴 저장소가 옮기기 전과 같은 기록인지 node 마다 대조한다.

보는 것은 둘이다. **이름** — node 의 식별자가 지금 정의에서 그 node 에 적혀 있던 글자의 이름인가. **상태** — 옛 정의로 접은
상태·열린 잎·닫힌 번호·닫힌 까닭이 새 정의로 접은 것과 같은가.

상태는 양쪽을 **같은 접기 규칙으로 새로** 계산한다. 저장된 상태 표는 옛 코드의 규칙으로 접힌 것일 수 있어
(:data:`~lncontext.body.tree_fold.FOLD_RULE_VERSION`) 규칙이 바뀐 것과 이행이 바꾼 것을 가르지 못한다. 옛 정의는 옮긴
값을 그대로 읽도록 식별자로 바꿔 쓴다(:func:`definition_before`) — 관계와 닫음은 옛 표의 것이고, 이행이 더한 닫음은 없다.

모듈 경계: 연결, 글자, 정의를 명시 인자로 받고 읽기만 한다. 의존은 이 모듈 → 이행의 계획 한 방향이다.
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass
from typing import Dict, Mapping, Optional, Sequence, Tuple

from lncontext.body import product_stage_ids as ids
from lncontext.body.citation_role_store import CitationRoleStore
from lncontext.body.edge_store import EdgeStore
from lncontext.body.item_store import ItemStore
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.projection import Projection
from lncontext.body.reflection_closure import ReflectionClosure
from lncontext.body.reservation_ledger import ReservationLedger
from lncontext.body.schema import ROOT_ITEM_NO
from lncontext.body.stage_definition_migration import (
    NEW_COLUMN,
    OLD_COLUMN,
    PRODUCT_SIDE_CLOSINGS,
    MigrationRefused,
    NameMigration,
    former_product_id,
)
from lncontext.body.work_ledger_store import WorkLedgerStore

logger = logging.getLogger(__name__)

NODES_SHOWN = 10

Folded = Dict[int, Tuple[str, bool, Optional[int], Optional[str]]]


@dataclass(frozen=True)
class MigrationDifference:
    """다른 node 들 — 이름이 다른 것과 상태가 다른 것."""

    renamed_nos: Tuple[int, ...] = ()
    otherwise_folded_nos: Tuple[int, ...] = ()

    def __bool__(self) -> bool:
        return bool(self.renamed_nos or self.otherwise_folded_nos)


class MigrationChangedRecords(MigrationRefused):
    """옮기면 기록이 달라진다 — 옮기지 않았고 저장소는 그대로다."""

    def __init__(self, difference: MigrationDifference) -> None:
        self.difference = difference
        told = [
            f"{what} would change on {len(nos)} of the nodes ({', '.join(str(no) for no in nos[:NODES_SHOWN])}"
            f"{', …' if len(nos) > NODES_SHOWN else ''})"
            for what, nos in (
                ("the stage name", difference.renamed_nos), ("the state", difference.otherwise_folded_nos),
            )
            if nos
        ]
        super().__init__("moved on a copy, " + "; ".join(told))


def words_by_node(connection: sqlite3.Connection) -> Dict[int, str]:
    """옮기기 전 — node 마다 마지막으로 stage 를 실은 판의 글자."""
    return _last_by_node(connection, OLD_COLUMN)


def definition_before(plan: NameMigration, old: Optional[ProcessDefinition]) -> ProcessDefinition:
    """옛 정의를 식별자로 바꿔 쓴 것 — *old* 가 없으면 제품의 정의에서 이행이 더한 닫음과, 정의가 생긴 뒤 제품이 얻은
    noun chain을 뺀 것이다. 정의 없는 저장소에는 그 chain 의 node 가 없다."""
    if old is None:
        added = frozenset((*PRODUCT_SIDE_CLOSINGS.values(), ids.NOUN_ID, ids.NOUN_REFLECTION_ID))
        standing = PRODUCT_DEFINITION.process_definition()
        order = [str(tag) for tag in standing.chain_order() if tag not in added]
        return ProcessDefinition(
            order,
            {tag: [str(child) for child in standing.allowed_from(tag) if child not in added] for tag in order},
            disposition_tags=[str(tag) for tag in standing.disposition_tags() if tag not in added],
        )
    id_of = plan.id_by_word
    return ProcessDefinition(
        [id_of[str(word)] for word in old.chain_order()],
        {id_of[str(word)]: [id_of[str(child)] for child in old.allowed_from(word)] for word in old.chain_order()},
        disposition_tags=[id_of[str(word)] for word in old.disposition_tags()],
    )


def difference_after(
    connection: sqlite3.Connection,
    words: Mapping[int, str],
    before: ProcessDefinition,
    after: ProcessDefinition,
) -> MigrationDifference:
    """옮긴 연결을 옮기기 전의 글자와 두 정의에 대 본 것 — 같으면 거짓인 값이다."""
    names = after.names()
    moved = _last_by_node(connection, NEW_COLUMN)
    renamed = [no for no, word in words.items() if not _is_name_of(word, moved.get(no), names)]
    renamed += [no for no in moved if no not in words]
    old_fold, new_fold = _folded(connection, before), _folded(connection, after)
    otherwise = [no for no in {**old_fold, **new_fold} if old_fold.get(no) != new_fold.get(no)]
    found = MigrationDifference(tuple(sorted(renamed)), tuple(sorted(otherwise)))
    logger.info(
        "stage migration compared — %d nodes, names differ on %d, states differ on %d",
        len(words), len(found.renamed_nos), len(found.otherwise_folded_nos),
    )
    return found


def _is_name_of(word: str, stage_id: Optional[str], names: Mapping[str, str]) -> bool:
    """*stage_id* 의 이름이 *word* 인가 — 제품이 전에 쓰던 이름은 그 제품 stage 의 이름이다."""
    return stage_id is not None and (names.get(stage_id) == word or former_product_id(word) == stage_id)


def _last_by_node(connection: sqlite3.Connection, column: str) -> Dict[int, str]:
    rows: Sequence[Tuple[int, str]] = connection.execute(
        f"SELECT item_no, {column} FROM item_revision WHERE {column} IS NOT NULL ORDER BY item_no, ordinal"
    ).fetchall()
    return {int(no): str(value) for no, value in rows}


def _folded(connection: sqlite3.Connection, definition: ProcessDefinition) -> Folded:
    items, edges = ItemStore(connection), EdgeStore(connection)
    closure = ReflectionClosure(
        items, edges, CitationRoleStore(connection), definition, WorkLedgerStore(connection),
        ReservationLedger(connection),
    )
    survey = Projection(items, edges, closure).tree_survey(ROOT_ITEM_NO)
    return {
        one.item_no: (one.state, one.is_open_leaf, one.close_no, one.close_basis) for one in survey.each()
    }


__all__ = [
    "NODES_SHOWN",
    "MigrationChangedRecords",
    "MigrationDifference",
    "definition_before",
    "difference_after",
    "words_by_node",
]
