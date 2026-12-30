"""닫힘 표시의 판정 — 표의 행 조회 하나를 명시 인자로 민다."""

from __future__ import annotations

import logging
from typing import Dict, Optional

import pytest

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
)
from lncontext.body.closing_mark import close_basis_of, indexed_chain, marked
from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.notice import Notice
from lncontext.body.tree_state_row import TreeStateRow
from lncontext.body.tree_status import OPEN, RESOLVED
from lncontext.interface_text import (
    CLOSE_BASIS_TOKENS,
    NOTICE_OPEN_DRAFTS,
    NOTICE_PARENT_CHAIN,
)


def _reader(rows: Dict[int, TreeStateRow]):  # type: ignore[no-untyped-def]
    def read(item_no: int) -> Optional[TreeStateRow]:
        return rows.get(item_no)

    return read


@pytest.mark.parametrize("basis", CLOSE_BASIS_TOKENS)
def test_every_close_basis_comes_out_as_it_is(basis: str) -> None:
    row = TreeStateRow(item_no=5, state=RESOLVED, close_no=5, close_basis=basis)
    assert close_basis_of(_reader({5: row}), 5) == basis


def test_an_open_node_has_no_mark() -> None:
    row = TreeStateRow(item_no=5, state=OPEN, is_open_leaf=True)
    assert close_basis_of(_reader({5: row}), 5) is None


def test_a_missing_row_is_loud_and_unmarked(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.ERROR):
        assert close_basis_of(_reader({}), 9) is None
    assert any("no row for node 9" in record.getMessage() for record in caplog.records)


def test_marking_keeps_the_hit_and_adds_the_basis() -> None:
    hit = ConfrontationHit(
        item_no=5, gist="요지", excerpt="", stage_tag=CONCEPT_ID, current_parent=1,
        similarity_ground="vector",
    )
    row = TreeStateRow(item_no=5, state=RESOLVED, close_no=7, close_basis="children")

    out = marked(_reader({5: row}), hit)

    assert out.close_basis == "children"
    assert (out.item_no, out.gist, out.similarity_ground) == (5, "요지", "vector")


def test_marking_also_records_the_node_state() -> None:
    """출구는 node 인덱스가 읽을 상태를 함께 붙인다: 열림은 open, 닫힘은 근거, 행 없음은 None."""
    hit = ConfrontationHit(
        item_no=5, gist="요지", excerpt="", stage_tag=CONCEPT_ID, current_parent=1,
        similarity_ground="vector",
    )
    opened = {5: TreeStateRow(item_no=5, state=OPEN, is_open_leaf=True)}
    closed = {5: TreeStateRow(item_no=5, state=RESOLVED, close_no=7, close_basis="legacy")}

    assert marked(_reader(opened), hit).node_state == OPEN
    assert marked(_reader(opened), hit).close_basis is None
    assert marked(_reader(closed), hit).node_state == "legacy"
    assert marked(_reader({}), hit).node_state is None


def test_the_chain_notice_becomes_an_index_sequence() -> None:
    """parent_chain은 차례 그대로 node 인덱스가 되고, 다른 고지는 그대로다."""
    rows = {
        0: TreeStateRow(item_no=0, state=OPEN),
        4: TreeStateRow(item_no=4, state=RESOLVED, close_no=9, close_basis="children"),
    }
    chain = Notice(kind=NOTICE_PARENT_CHAIN, values={"parent_chain": [0, 4, 6]})
    other = Notice(kind=NOTICE_OPEN_DRAFTS, values={"drafts": [], "elsewhere_draft_nos": [3]})

    out = indexed_chain(_reader(rows), (chain, other))

    assert out[0].values["parent_chain"] == ["0o", "4c", "6"]
    assert out[1] is other
