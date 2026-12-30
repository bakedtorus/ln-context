"""StageDefinitionMigration — stage 를 이름 글자로 적던 저장소 하나를 정의의 첫 판과 식별자로 옮긴다.

두 걸음이다. **계획**(:func:`plan_for_names`)은 저장소에 적힌 글자와 그 저장소의 옛 표에서 첫 판과 «글자 → 식별자»를
짓는 순수 계산이고, **옮기기**(:func:`migrate_store`)는 한 쓰기 트랜잭션에서 칸의 이름과 값을 바꾸고 첫 판을 눕힌다.
사본을 남기는 일과 사람에게 묻는 일은 설치기의 걸음이 진다.

계획이 정하는 것:

- 옛 글자가 제품의 첫 이름(또는 그 옛 한국어 이름)이고 관계가 제품의 표와 같은 stage 는 제품의 식별자를 받는다.
- 작업 chain 의 모양이 제품과 같은데 제품이 쓴 적 없는 글자면 사람이 정해야 한다(전에 쓴 한국어 이름은 제품의 것이다)(:class:`NamesNeedAnAnswer`) — 같은 chain 의 다른
  이름인지, 제 chain 인지를 기계가 정하면 식별자는 되돌릴 수 없다.
- 나머지 글자는 새 식별자를 받고 그 글자가 첫 이름이다.
- 표가 없는 저장소가 제품이 전에 쓰던 이름만 쥐었으면 그 이름이 첫 이름이고, 식별자와 나머지는 제품의 것이다.
- 성격은 옛 표의 위치에서 얻고, 닫음이 없던 chain 에는 닫음 stage 를 더한다.
- 저장소에 적힌 글자가 표에 없으면 옮기지 않는다(:class:`UnknownStageWords`).
"""

from __future__ import annotations

import logging
import sqlite3
from dataclasses import dataclass, replace
from typing import Dict, List, Mapping, Optional, Sequence, Tuple

from lncontext.body import product_stage_ids as ids
from lncontext.body.product_stages import CLOSING_NAME_SUFFIX, PRODUCT_DEFINITION
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.schema import TREE_STATE_WATERMARK_TABLE
from lncontext.body.stage_definition import RoleRecord, StageDefinition, StageRecord, own_stage_id
from lncontext.body.stage_definition_store import STAGE_DEFINITION_DDL, STAGE_DEFINITION_TABLE, StageDefinitionStore
from lncontext.body.stage_kinds import kinds_by_position
from lncontext.body.stage_work import StageWork

logger = logging.getLogger(__name__)

OLD_COLUMN = "stage_tag"
NEW_COLUMN = "stage_id"
MIGRATED_BY = "stage name migration"

# 제품의 stage 가 가졌던 이름 — 첫 이름과, 토큰 앞의 한국어 이름.
# 제품의 기본 chain 이 전에 쓰던 이름 — 이 이름의 저장소는 물을 것 없이 제품의 stage 다.
_FORMER_KOREAN: Mapping[str, str] = {
    "프로젝트": ids.PROJECT_ID, "세대": ids.GENERATION_ID, "아이디어": ids.IDEA_ID, "컨셉": ids.CONCEPT_ID,
    "구조설계": ids.STRUCTURE_ID, "동작설계": ids.BEHAVIOUR_ID, "구현": ids.IMPLEMENTATION_ID,
    "통합": ids.INTEGRATION_ID, "반성": ids.REFLECTION_ID,
}
_PRODUCT_WORK: Tuple[str, ...] = (
    ids.GENERATION_ID, ids.CONCEPT_ID, ids.STRUCTURE_ID, ids.BEHAVIOUR_ID, ids.IMPLEMENTATION_ID, ids.INTEGRATION_ID,
    ids.REFLECTION_ID,
)
# 작업 chain 밖의 stage 와 그것을 닫는 stage.
PRODUCT_SIDE_CLOSINGS: Mapping[str, str] = {
    ids.IDEA_ID: ids.IDEA_REFLECTION_ID, ids.PROBE_ID: ids.PROBE_REFLECTION_ID,
    ids.POTENTIAL_PROBLEM_ID: ids.POTENTIAL_PROBLEM_REFLECTION_ID,
}


class MigrationRefused(ValueError):
    """옮기지 않는다 — 저장소는 그대로다."""


class UnknownStageWords(MigrationRefused):
    """표에 없는 stage 글자를 쥔 판이 있다."""

    def __init__(self, counts: Mapping[str, int]) -> None:
        self.counts = dict(counts)
        super().__init__(
            "the store holds stage words its definition does not have: "
            + ", ".join(f"{word!r} ({count} revisions)" for word, count in sorted(self.counts.items()))
        )


class NamesNeedAnAnswer(MigrationRefused):
    """작업 chain 의 모양이 제품과 같고 글자가 다르다 — 같은 chain 의 다른 이름인지 사람이 정한다."""

    def __init__(self, correspondence: Sequence[Tuple[str, str]]) -> None:
        self.correspondence = tuple(correspondence)
        super().__init__(
            "the work chain of this store has the shape of the product's chain under other names: "
            + ", ".join(f"{own} = {product}" for own, product in self.correspondence)
        )


class MigratedDefinitionInvalid(MigrationRefused):
    """옮긴 정의가 chain 의 자리 규칙에 어긋난다."""


@dataclass(frozen=True)
class NameMigration:
    """계획 하나 — 첫 판과, 저장소의 글자마다 식별자."""

    definition: StageDefinition
    id_by_word: Mapping[str, str]


def former_product_id(word: str) -> Optional[str]:
    """제품이 전에 쓰던 이름이면 그 stage 의 식별자."""
    return _FORMER_KOREAN.get(word)


# ---------------------------------------------------------------- 계획


def plan_for_names(
    old: Optional[ProcessDefinition],
    stored_words: Mapping[str, int],
    takes_product_chain: Optional[bool] = None,
    *,
    store_id: str,
) -> NameMigration:
    """옛 표(없으면 제품의 표로 산 저장소)와 저장된 글자에서 계획 하나 — 못 정하면 :class:`MigrationRefused`.

    *takes_product_chain* 은 모양이 같은 chain 에 대한 사람의 답이다: 참이면 제품의 식별자를, 거짓이면 새 식별자를
    받는다. ``None`` 이면 물어야 하는 자리에서 멈춘다.

    *store_id* 는 그 저장소의 식별자다 — 제 이름의 stage 의 식별자가 이것과 글자에서 정해져, 한 저장소의 사본들을 따로
    옮겨도 같은 stage 가 같은 식별자를 받는다.
    """
    plan = _product_plan(stored_words) if old is None else _own_plan(old, takes_product_chain, store_id)
    unknown = {word: count for word, count in stored_words.items() if word not in plan.id_by_word}
    if unknown:
        raise UnknownStageWords(unknown)
    faults = plan.definition.chain_faults()
    if faults:
        names = plan.definition.names_by_stage_id()
        raise MigratedDefinitionInvalid(
            "the migrated definition breaks the chain rules: "
            + "; ".join(f"{one.fault_tag} at {[names[tag] for tag in one.stage_tags]}" for one in faults)
        )
    return plan


def _product_plan(stored_words: Mapping[str, int]) -> NameMigration:
    """표가 없는 저장소 — 제품의 정의이고, 전에 쓰던 이름만 쥐었으면 그 이름이 첫 이름이다."""
    words = {one.name: one.stage_id for one in PRODUCT_DEFINITION.stages}
    former = sorted(word for word in stored_words if word in _FORMER_KOREAN)
    current = sorted(word for word in stored_words if word in words)
    if former and current:
        logger.warning(
            "the store holds the product's names of now %s and of before %s — its stages take the names of now, and "
            "the names of before stand in no revision of its definition", current, former,
        )
    definition = _with_former_names() if former and not current else PRODUCT_DEFINITION
    return NameMigration(definition, {**_FORMER_KOREAN, **words})


def _with_former_names() -> StageDefinition:
    """제품의 정의를 전에 쓰던 이름으로 — 전에 쓰던 이름이 없는 stage 는 지금 이름이고, 닫음은 앞 stage 의 이름을 잇는다."""
    former = {stage_id: word for word, stage_id in _FORMER_KOREAN.items()}
    closing_of = {closing: stage_id for stage_id, closing in PRODUCT_SIDE_CLOSINGS.items()}
    stages: List[StageRecord] = []
    for one in PRODUCT_DEFINITION.stages:
        name = former.get(one.stage_id)
        before = former.get(closing_of.get(one.stage_id, ""))
        if name is None and before is not None:
            name = before + CLOSING_NAME_SUFFIX
        stages.append(one if name is None else replace(one, name=name))
    return replace(PRODUCT_DEFINITION, stages=tuple(stages))


def _own_plan(old: ProcessDefinition, takes_product_chain: Optional[bool], store_id: str) -> NameMigration:
    """제 표를 쥔 저장소 — stage 마다 제품의 식별자이거나 새 식별자다."""
    order = tuple(str(tag) for tag in old.chain_order())
    product = _product_ids(old, order, takes_product_chain)
    id_of = {word: product.get(word) or own_stage_id(store_id, word) for word in order}
    closings = frozenset(str(tag) for tag in old.disposition_tags())
    table = {word: [str(child) for child in old.allowed_from(word)] for word in order}
    kinds = kinds_by_position(order, table, closings)
    stages: List[StageRecord] = []
    for word in order:
        kind = sorted(kinds[word])[0] if word in kinds else None
        level = old.reliability_level_of(word)
        stages.append(StageRecord(id_of[word], word, kind=kind, recursive=word in table[word], reliability=level))
        closing = _added_closing(word, old, order, id_of[word], store_id)
        if closing is not None:
            stages.append(closing)
            table[word] = [*table[word], closing.name]
            table[closing.name] = []
            id_of[closing.name] = closing.stage_id
    transitions = {id_of[word]: tuple(id_of[child] for child in children) for word, children in table.items()}
    definition = StageDefinition(tuple(stages), transitions, roles=_roles(stages, transitions))
    return NameMigration(definition, {word: id_of[word] for word in order})


def _product_ids(
    old: ProcessDefinition, order: Sequence[str], takes_product_chain: Optional[bool]
) -> Dict[str, str]:
    """제품의 식별자를 받는 글자 — 제품이 지금 쓰거나 전에 쓴 이름이고 작업 chain 의 모양이 같거나, 사람이 같은 chain 이라고 답한 것."""
    known = {**_FORMER_KOREAN, **{one.name: one.stage_id for one in PRODUCT_DEFINITION.stages}}
    own_work = _product_shaped_work(old)
    if own_work is None:
        return {}
    renamed = [(word, stage_id) for word, stage_id in zip(own_work, _PRODUCT_WORK) if known.get(word) != stage_id]
    if renamed and takes_product_chain is None:
        names = PRODUCT_DEFINITION.names_by_stage_id()
        raise NamesNeedAnAnswer([(word, names[stage_id]) for word, stage_id in zip(own_work, _PRODUCT_WORK)])
    if renamed and not takes_product_chain:
        return {}
    found = dict(zip(own_work, _PRODUCT_WORK))
    found[order[0]] = ids.PROJECT_ID
    for word in order:
        if word not in found and known.get(word) in (ids.IDEA_ID, ids.PROBE_ID, ids.POTENTIAL_PROBLEM_ID):
            found[word] = known[word]
    return found


def _product_shaped_work(old: ProcessDefinition) -> Optional[Tuple[str, ...]]:
    """제품의 작업 chain 과 모양이 같은 chain(차례대로) — 갈라짐 없이 일곱이 이어지고 자기 전이는 세대 아래뿐이다."""
    generations = old.generation_tags()
    if len(generations) != 1:
        return None
    chain: List[str] = [str(generations[0])]
    while True:
        following = [str(child) for child in old.allowed_from(chain[-1]) if child != chain[-1]]
        if not following:
            break
        if len(following) != 1 or following[0] in chain:
            return None
        chain.append(following[0])
    if len(chain) != len(_PRODUCT_WORK) or set(chain) != {str(tag) for tag in old.chain_of(chain[0])}:
        return None
    nested = [word for word in chain if old.allows(word, word)]
    return tuple(chain) if nested in ([], [chain[1]]) else None


def _added_closing(
    word: str, old: ProcessDefinition, order: Sequence[str], stage_id: str, store_id: str
) -> Optional[StageRecord]:
    """닫음에 닿지 못하던 stage 에 더하는 닫음 stage — 닿던 stage 와 뿌리에는 더하지 않는다."""
    if word == order[0] or old.can_reach_disposition(word):
        return None
    if [child for child in old.allowed_from(word) if child != word]:
        return None  # 이어지는 stage 가 그 chain 의 끝을 쥔다
    name = word + CLOSING_NAME_SUFFIX
    if name in order:
        raise MigratedDefinitionInvalid(
            f"the chain of {word!r} needs a stage that closes it, and the name {name!r} is taken"
        )
    return StageRecord(PRODUCT_SIDE_CLOSINGS.get(stage_id) or own_stage_id(store_id, name), name)


def _owed(work: StageWork, writing: Sequence[str]) -> Tuple[str, ...]:
    """옛 할 일의 계산 — 쓰는 stage 의 이전 단계이고, 첫 작업 stage 를 쓰면 열린 종단 stage 가 더해진다."""
    wanted = {stage for tag in writing for stage in work.previous_stages(tag)}
    if work.first_work_stage() in writing:
        wanted.update(work.terminal_stages())
    return tuple(tag for tag in work.work_stages() if tag in wanted)


def _roles(stages: Sequence[StageRecord], transitions: Mapping[str, Tuple[str, ...]]) -> Tuple[RoleRecord, ...]:
    """위치로 설계자·구현자·리뷰어를 가르던 옛 판정을 역할의 선언으로 옮긴 것.

    이름과 식별자는 제품의 역할의 것이다 — 같은 역할이 다른 stage 를 쓴다. 대면은 지금처럼 모든 stage 이고, 설계자의
    TODO 는 자식 없는 설계 node 와 열린 reflection 이다.
    """
    process = StageDefinition(tuple(stages), dict(transitions)).process_definition()
    work = StageWork(process)
    design, terminal = work.design_stages(), work.terminal_stages()
    building = tuple(tag for tag in work.work_stages() if tag not in design and tag not in terminal)
    side = work.storehouse_stages()
    side_closings = tuple(tag for tag in side if process.allows_disposition(tag))
    everything = tuple(one.stage_id for one in stages)[1:]
    names = {one.role_id: one.name for one in PRODUCT_DEFINITION.roles}
    return (
        RoleRecord(
            ids.DESIGNER_ID, names[ids.DESIGNER_ID], writes=(*process.generation_tags(), *design, *side),
            confronts=everything, todo=_owed(work, design), orders_work=True,
        ),
        RoleRecord(
            ids.IMPLEMENTER_ID, names[ids.IMPLEMENTER_ID], writes=building, confronts=everything,
            todo=_owed(work, building) if building else (),
        ),
        RoleRecord(
            ids.REVIEWER_ID, names[ids.REVIEWER_ID], writes=(*terminal, *side_closings), confronts=everything,
            todo=_owed(work, terminal) if terminal else (),
        ),
    )


# ---------------------------------------------------------------- 옮기기


def needs_migration(connection: sqlite3.Connection) -> bool:
    """stage 를 글자로 적은 판 열인가 — 빈 저장소와 이미 옮긴 저장소는 거짓이다."""
    return OLD_COLUMN in {str(row[1]) for row in connection.execute("PRAGMA table_info(item_revision)")}


def stored_words(connection: sqlite3.Connection) -> Dict[str, int]:
    """판 열에 적힌 stage 글자와 그 판 수."""
    return {
        str(row[0]): int(row[1])
        for row in connection.execute(
            f"SELECT {OLD_COLUMN}, COUNT(*) FROM item_revision WHERE {OLD_COLUMN} IS NOT NULL GROUP BY {OLD_COLUMN}"
        )
    }


def migrate_store(connection: sqlite3.Connection, plan: NameMigration, now: float) -> None:
    """한 쓰기 트랜잭션으로 칸의 이름과 값을 바꾸고 첫 판을 눕힌다 — 실패하면 아무것도 바뀌지 않는다.

    상태 표는 다음 열기에서 처음부터 다시 접힌다(워터마크를 지운다). 글자를 계획한 뒤 다른 글자가 들어왔으면 그것도
    여기서 멈춘다 — 트랜잭션 안에서 다시 센다.
    """
    if connection.in_transaction:
        raise RuntimeError("a store is migrated on an idle connection")
    connection.execute("BEGIN IMMEDIATE")
    try:
        unknown = {word: count for word, count in stored_words(connection).items() if word not in plan.id_by_word}
        if unknown:
            raise UnknownStageWords(unknown)
        before = int(connection.execute("SELECT COUNT(*) FROM item_revision").fetchone()[0])
        connection.execute(f"ALTER TABLE item_revision RENAME COLUMN {OLD_COLUMN} TO {NEW_COLUMN}")
        for word, stage_id in plan.id_by_word.items():
            connection.execute(
                f"UPDATE item_revision SET {NEW_COLUMN} = ? WHERE {NEW_COLUMN} = ?", (stage_id, word)
            )
        left = connection.execute(
            f"SELECT COUNT(*) FROM item_revision WHERE {NEW_COLUMN} IS NOT NULL"
            f" AND {NEW_COLUMN} NOT IN ({', '.join('?' for _ in plan.definition.stages)})",
            plan.definition.stage_ids(),
        ).fetchone()
        after = int(connection.execute("SELECT COUNT(*) FROM item_revision").fetchone()[0])
        if int(left[0]) or before != after:
            raise RuntimeError(
                f"the migration left {left[0]} revisions without a stage id and moved {before} rows to {after}"
            )
        for statement in _statements(STAGE_DEFINITION_DDL):
            connection.execute(statement)
        if StageDefinitionStore(connection).latest_no() != 0:
            raise RuntimeError(f"{STAGE_DEFINITION_TABLE} already holds a revision; this store was migrated before")
        StageDefinitionStore(connection).append(plan.definition, now, MIGRATED_BY)
        if connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (TREE_STATE_WATERMARK_TABLE,)
        ).fetchone():
            connection.execute(f"DELETE FROM {TREE_STATE_WATERMARK_TABLE}")
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    logger.info(
        "store migrated to stage ids — %d revisions, %d stages, definition revision 1", after,
        len(plan.definition.stages),
    )


def _statements(ddl: str) -> Tuple[str, ...]:
    """DDL 글을 문장 하나씩 — ``executescript`` 는 열린 트랜잭션을 먼저 커밋한다."""
    lines = [line for line in ddl.splitlines() if not line.strip().startswith("--")]
    return tuple(one.strip() for one in "\n".join(lines).split(";") if one.strip())


__all__ = [
    "MigratedDefinitionInvalid",
    "MigrationRefused",
    "NameMigration",
    "NamesNeedAnAnswer",
    "UnknownStageWords",
    "migrate_store",
    "needs_migration",
    "plan_for_names",
    "stored_words",
]
