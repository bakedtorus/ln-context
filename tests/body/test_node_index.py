"""node 인덱스 — «번호+상태 글자» 하나와 그 배열."""

from __future__ import annotations

from typing import Dict, Optional

import pytest

from lncontext.body.node_index import (
    NODE_INDEX_MARKS,
    node_index,
    node_index_legend,
    node_indexes,
)
from lncontext.body.tree_status import OPEN
from lncontext.interface_text import CLOSE_BASIS_TOKENS


@pytest.mark.parametrize(
    ("state", "expected"),
    [
        (OPEN, "8168o"),
        ("verdict", "8168v"),
        ("followup", "8168f"),
        ("children", "8168c"),
        ("legacy", "8168l"),
        ("takeover", "8168t"),
    ],
)
def test_every_state_has_its_letter(state: str, expected: str) -> None:
    assert node_index(8168, state) == expected


def test_the_table_covers_open_and_every_close_basis() -> None:
    assert set(NODE_INDEX_MARKS) == {OPEN, *CLOSE_BASIS_TOKENS}
    assert len(set(NODE_INDEX_MARKS.values())) == len(NODE_INDEX_MARKS)


def test_an_unknown_state_is_the_bare_number() -> None:
    assert node_index(0, None) == "0"


def test_a_state_outside_the_table_dies_loudly() -> None:
    with pytest.raises(ValueError):
        node_index(5, "withdrawn")


def test_the_array_keeps_the_given_order_and_one_of_each_number() -> None:
    states: Dict[int, Optional[str]] = {9: OPEN, 3: "verdict", 7: None}

    assert node_indexes([9, 3, 9, 7], states.__getitem__) == ["9o", "3v", "7"]


def test_the_legend_is_built_from_the_table() -> None:
    legend = node_index_legend()

    assert legend.startswith("o open, v verdict")
    assert all(f"{mark} {state}" in legend for state, mark in NODE_INDEX_MARKS.items())
