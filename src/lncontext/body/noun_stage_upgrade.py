"""The noun chain laid into a product store's definition (amending).

A store whose current definition holds the product's project, generation, concept and designer — and lacks the noun
stage or its closing — gets one new definition revision with what is missing: the noun stage (recursive) and
noun_reflection (its closing), the transitions project→noun, noun→noun|noun_reflection and noun_reflection→(end), and
the role grants the product definition ends with (the designer writes and confronts both, the implementer confronts
both, the reviewer writes the closing and confronts both). The tuples grow at their ends, as the product's do, so an
upgraded product store's definition is the fresh product's. The generation's transitions are not touched.

The chain rules are not bent: the new definition must pass :meth:`StageDefinition.chain_faults`
with no fault, or nothing is appended and the reason is said loudly. A custom domain (no product ids) and a store that
already has both stages are left as they are; a name already given to another stage, now or by an earlier revision,
is said loudly and left as it is, since a name is never given to a second stage.

The caller's install transaction holds the write lock; this module only reads the revisions and appends one.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from dataclasses import replace
from typing import Dict, Optional, Tuple

from lncontext.body import product_stage_ids as ids
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.stage_definition import StageDefinition, StageRecord
from lncontext.body.stage_definition_store import StageDefinitionStore

logger = logging.getLogger(__name__)

# Who laid the revision, as the revision row names it.
NOUN_UPGRADE_ACTOR = "schema_upgrade:noun_chain"
_NOUNS: Tuple[str, ...] = (ids.NOUN_ID, ids.NOUN_REFLECTION_ID)
# The product's own records of the two stages — names and declarations come from the product definition only.
_RECORDS: Dict[str, StageRecord] = {one: record for one in _NOUNS
                                    if (record := PRODUCT_DEFINITION.stage(one)) is not None}
_NAMES: Dict[str, str] = {one: record.name for one, record in _RECORDS.items()}


def _with_ends(existing: Tuple[str, ...], added: Tuple[str, ...]) -> Tuple[str, ...]:
    return (*existing, *(one for one in added if one not in existing))


def with_noun_chain(definition: StageDefinition) -> Optional[StageDefinition]:
    """*definition* with the missing part of the noun chain added, or ``None`` when it is no product definition
    lacking it (or when a name it needs is already another stage's)."""
    present = set(definition.stage_ids())
    if {ids.NOUN_ID, ids.NOUN_REFLECTION_ID} <= present:
        return None
    if not {ids.PROJECT_ID, ids.GENERATION_ID, ids.CONCEPT_ID} <= present or definition.role(ids.DESIGNER_ID) is None:
        return None
    missing = tuple(one for one in _NOUNS if one not in present)
    taken = {one.name for one in definition.stages if one.stage_id not in _NOUNS} & {_NAMES[one] for one in missing}
    if taken:
        logger.error("noun chain not added — the store already has stages named %s under other ids", sorted(taken))
        return None
    transitions = dict(definition.transitions)
    transitions[ids.PROJECT_ID] = _with_ends(tuple(transitions.get(ids.PROJECT_ID, ())), (ids.NOUN_ID,))
    transitions[ids.NOUN_ID] = _with_ends(tuple(transitions.get(ids.NOUN_ID, ())), _NOUNS)
    transitions[ids.NOUN_REFLECTION_ID] = tuple(transitions.get(ids.NOUN_REFLECTION_ID, ()))
    grants = {ids.DESIGNER_ID: (_NOUNS, _NOUNS), ids.IMPLEMENTER_ID: ((), _NOUNS),
              ids.REVIEWER_ID: ((ids.NOUN_REFLECTION_ID,), _NOUNS)}
    roles = tuple(
        replace(role, writes=_with_ends(role.writes, grants[role.role_id][0]),
                confronts=_with_ends(role.confronts, grants[role.role_id][1]))
        if role.role_id in grants else role
        for role in definition.roles
    )
    # The noun stage nests under itself; one standing without that declaration takes it with its self-transition.
    standing = tuple(replace(one, recursive=True) if one.stage_id == ids.NOUN_ID else one for one in definition.stages)
    return replace(definition, stages=(*standing, *(_RECORDS[one] for one in missing)),
                   transitions=transitions, roles=roles)


def upgrade_noun_chain(connection: sqlite3.Connection) -> bool:
    """Append the definition revision that completes the noun chain when the current one needs it; whether it did."""
    store = StageDefinitionStore(connection)
    latest = store.latest()
    if latest is None:
        return False
    upgraded = with_noun_chain(latest.definition)
    if upgraded is None:
        return False
    reused = set(store.former_names()) & set(_NAMES.values())
    if reused:
        logger.error("noun chain not added — an earlier definition revision gave the names %s to other stages",
                     sorted(reused))
        return False
    faults = upgraded.chain_faults()
    if faults:
        logger.error("noun chain not added — the definition with it breaks the chain rules: %s", list(faults))
        return False
    number = store.append(upgraded, time.time(), NOUN_UPGRADE_ACTOR)
    logger.info("schema upgrade — definition revision %d completes the noun chain %s", number, list(_NOUNS))
    return True


__all__ = ["NOUN_UPGRADE_ACTOR", "upgrade_noun_chain", "with_noun_chain"]
