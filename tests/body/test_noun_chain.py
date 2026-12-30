"""설계 (amending): the noun chain — project → noun → noun | noun_reflection — and its store upgrade.

Each case builds its store inside the test: a fresh product store, an older product store whose
definition predates the noun chain, one that has the noun stage but not its closing, a custom domain, and a store
where the name ``noun`` is already another stage's. The chain rules are not bent: every definition here passes
``chain_faults`` with no fault, and the upgrade appends nothing that would not.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import replace
from pathlib import Path
from typing import Iterator, Tuple

import pytest

from lncontext.body import product_stage_ids as ids
from lncontext.body.definition_templates import template_of
from lncontext.body.noun_stage_upgrade import NOUN_UPGRADE_ACTOR, with_noun_chain
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.schema import install_schema
from lncontext.body.stage_definition import StageDefinition, StageRecord
from lncontext.body.stage_definition_store import StageDefinitionStore
from lncontext.body.stage_work import StageWork

NOUNS = (ids.NOUN_ID, ids.NOUN_REFLECTION_ID)
TEMPLATE = Path(__file__).resolve().parents[2] / "src/lncontext/definition_templates/software_design.json"


def _without(definition: StageDefinition, dropped: Tuple[str, ...]) -> StageDefinition:
    """*definition* as it stood before the stages *dropped* were added — the older product store's definition."""
    return replace(
        definition,
        stages=tuple(one for one in definition.stages if one.stage_id not in dropped),
        transitions={parent: tuple(child for child in children if child not in dropped)
                     for parent, children in definition.transitions.items() if parent not in dropped},
        roles=tuple(replace(role, writes=tuple(one for one in role.writes if one not in dropped),
                            confronts=tuple(one for one in role.confronts if one not in dropped))
                    for role in definition.roles),
    )


OLD_PRODUCT = _without(PRODUCT_DEFINITION, NOUNS)


@pytest.fixture()
def opened() -> Iterator[sqlite3.Connection]:
    connection = sqlite3.connect(":memory:")
    try:
        yield connection
    finally:
        connection.close()


def _revisions(connection: sqlite3.Connection) -> list[tuple[int, str]]:
    return [(int(no), str(by)) for no, by in connection.execute(
        "SELECT revision_no, COALESCE(applied_by, '') FROM stage_definition_revision ORDER BY revision_no")]


def test_the_product_holds_the_noun_chain_under_the_root_and_breaks_no_chain_rule() -> None:
    assert PRODUCT_DEFINITION.chain_faults() == ()
    transitions = PRODUCT_DEFINITION.transitions
    assert transitions[ids.PROJECT_ID][-1] == ids.NOUN_ID
    assert transitions[ids.GENERATION_ID] == (ids.CONCEPT_ID,)
    assert transitions[ids.NOUN_ID] == NOUNS and transitions[ids.NOUN_REFLECTION_ID] == ()
    noun = PRODUCT_DEFINITION.stage(ids.NOUN_ID)
    assert noun == StageRecord(ids.NOUN_ID, "noun", recursive=True)
    assert PRODUCT_DEFINITION.stage(ids.NOUN_REFLECTION_ID) == StageRecord(ids.NOUN_REFLECTION_ID, "noun_reflection")
    assert set(NOUNS) <= set(ids.PRODUCT_STAGE_IDS) and len(set(ids.PRODUCT_STAGE_IDS)) == len(ids.PRODUCT_STAGE_IDS)


def test_the_roles_write_and_confront_the_noun_chain_and_no_todo_names_it() -> None:
    designer, implementer, reviewer = (PRODUCT_DEFINITION.role(one) for one in ids.PRODUCT_ROLE_IDS)
    assert designer is not None and implementer is not None and reviewer is not None
    assert designer.writes[-2:] == NOUNS and designer.confronts[-2:] == NOUNS
    assert not set(NOUNS) & set(implementer.writes) and implementer.confronts[-2:] == NOUNS
    assert reviewer.writes[-1] == ids.NOUN_REFLECTION_ID and ids.NOUN_ID not in reviewer.writes
    assert reviewer.confronts[-2:] == NOUNS
    for role in (designer, implementer, reviewer):
        assert not set(NOUNS) & set(role.todo), role.name


def test_the_noun_chain_is_no_work_axis_and_closes_on_its_own_reflection() -> None:
    process = PRODUCT_DEFINITION.process_definition()
    work = StageWork(process)
    assert not set(NOUNS) & set(work.work_stages())
    assert set(NOUNS) <= set(work.storehouse_stages())
    assert process.closing_tag_of(ids.NOUN_ID) == ids.NOUN_REFLECTION_ID
    assert ids.NOUN_REFLECTION_ID in process.disposition_tags()


def test_the_template_is_the_product_definition_and_passes_the_chain_rules() -> None:
    document = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    assert document["definition"] == PRODUCT_DEFINITION.document()
    assert template_of("software_design").definition.chain_faults() == ()


def test_a_fresh_store_lays_one_revision_with_the_noun_chain_and_reopening_adds_none(
        opened: sqlite3.Connection) -> None:
    install_schema(opened)
    install_schema(opened)
    store = StageDefinitionStore(opened)
    assert store.latest_no() == 1
    latest = store.latest()
    assert latest is not None and set(NOUNS) <= set(latest.definition.stage_ids())


def test_an_older_product_store_is_upgraded_once_to_the_fresh_product_definition(opened: sqlite3.Connection) -> None:
    assert OLD_PRODUCT.chain_faults() == ()
    install_schema(opened, OLD_PRODUCT)
    install_schema(opened)
    install_schema(opened)
    revisions = _revisions(opened)
    assert len(revisions) == 2 and revisions[1][1] == NOUN_UPGRADE_ACTOR
    latest = StageDefinitionStore(opened).latest()
    assert latest is not None
    assert latest.definition.canonical_text() == PRODUCT_DEFINITION.canonical_text()
    assert latest.definition.chain_faults() == ()


def test_a_store_with_the_noun_stage_but_not_its_closing_gets_the_closing(opened: sqlite3.Connection) -> None:
    half = _without(PRODUCT_DEFINITION, (ids.NOUN_REFLECTION_ID,))
    half = replace(half, transitions={**half.transitions, ids.NOUN_ID: ()},
                   stages=tuple(replace(one, recursive=False) if one.stage_id == ids.NOUN_ID else one
                                for one in half.stages))
    assert half.chain_faults() == ()
    upgraded = with_noun_chain(half)
    assert upgraded is not None and upgraded.chain_faults() == ()
    assert upgraded.transitions[ids.NOUN_ID] == NOUNS
    assert upgraded.stage(ids.NOUN_ID) == StageRecord(ids.NOUN_ID, "noun", recursive=True)
    assert upgraded.stage_ids().count(ids.NOUN_ID) == 1 and ids.NOUN_REFLECTION_ID in upgraded.stage_ids()


def test_a_custom_domain_is_left_as_it_is(opened: sqlite3.Connection) -> None:
    research = template_of("research").definition
    assert with_noun_chain(research) is None
    install_schema(opened, research)
    install_schema(opened)
    assert len(_revisions(opened)) == 1


def test_a_store_whose_noun_name_is_taken_is_left_as_it_is_and_says_so(
        opened: sqlite3.Connection, caplog: pytest.LogCaptureFixture) -> None:
    other = "stg_" + "x" * 10
    taken = replace(OLD_PRODUCT, stages=(*OLD_PRODUCT.stages, StageRecord(other, "noun", recursive=True)),
                    transitions={**OLD_PRODUCT.transitions,
                                 ids.PROJECT_ID: (*OLD_PRODUCT.transitions[ids.PROJECT_ID], other),
                                 other: (other, ids.IDEA_REFLECTION_ID)})
    with caplog.at_level(logging.ERROR, logger="lncontext.body.noun_stage_upgrade"):
        assert with_noun_chain(taken) is None
    assert "noun chain not added" in caplog.text
