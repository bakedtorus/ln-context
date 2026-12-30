"""정의의 판 열 — 덧붙이기, 마지막 판, 옛 이름."""

from __future__ import annotations

import sqlite3
from dataclasses import replace
from typing import Iterator

import pytest

from lncontext.body import product_stage_ids as ids
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.stage_definition import StageDefinition, StageDefinitionError
from lncontext.body.stage_definition_store import STAGE_DEFINITION_DDL, STAGE_DEFINITION_TABLE, StageDefinitionStore


@pytest.fixture
def store() -> Iterator[StageDefinitionStore]:
    connection = sqlite3.connect(":memory:")
    connection.executescript(STAGE_DEFINITION_DDL)
    yield StageDefinitionStore(connection)
    connection.close()


def renamed(definition: StageDefinition, stage_id: str, name: str) -> StageDefinition:
    return replace(definition, stages=tuple(
        replace(one, name=name) if one.stage_id == stage_id else one for one in definition.stages
    ))


def test_a_store_without_a_revision_has_none(store: StageDefinitionStore) -> None:
    assert store.latest_no() == 0 and store.latest() is None and store.former_names() == {}
    with pytest.raises(LookupError, match="revision 1"):
        store.revision(1)


def test_revisions_are_appended_in_order_and_read_back(store: StageDefinitionStore) -> None:
    assert store.append(PRODUCT_DEFINITION, 10.0, "작성자") == 1
    second = renamed(PRODUCT_DEFINITION, ids.CONCEPT_ID, "컨셉")
    assert store.append(second, 20.0, None) == 2
    latest = store.latest()
    assert latest is not None
    assert (latest.revision_no, latest.definition, latest.applied_at, latest.applied_by) == (2, second, 20.0, None)
    assert store.revision(1).definition == PRODUCT_DEFINITION and store.revision(1).applied_by == "작성자"


def test_the_former_names_point_at_their_stage_and_leave_out_the_names_now(store: StageDefinitionStore) -> None:
    store.append(PRODUCT_DEFINITION, 1.0, None)
    store.append(renamed(PRODUCT_DEFINITION, ids.CONCEPT_ID, "컨셉"), 2.0, None)
    store.append(renamed(PRODUCT_DEFINITION, ids.CONCEPT_ID, "방향"), 3.0, None)
    assert store.former_names() == {"concept": ids.CONCEPT_ID, "컨셉": ids.CONCEPT_ID}
    store.append(PRODUCT_DEFINITION, 4.0, None)  # the first name again: the stage it names is the same one
    assert store.former_names() == {"컨셉": ids.CONCEPT_ID, "방향": ids.CONCEPT_ID}


def test_a_broken_line_is_loud(store: StageDefinitionStore) -> None:
    store._connection.execute(  # noqa: SLF001 — a line no door of this module can lay
        f"INSERT INTO {STAGE_DEFINITION_TABLE} VALUES (1, '{{}}', 0, NULL)"
    )
    with pytest.raises(StageDefinitionError, match="missing keys"):
        store.latest()
