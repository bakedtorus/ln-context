"""EdgeStore 공개 계약 — 간선 셋·이행·재귀 조회."""

from __future__ import annotations

import sqlite3
from typing import Callable

import pytest

from lncontext.body.product_stage_ids import (
    BEHAVIOUR_ID,
    CONCEPT_ID,
    STRUCTURE_ID,
)
from lncontext.body.edge_store import EdgeStore


def test_derivation_starts_with_born_equal_to_current(
    edge_store: EdgeStore, plant: Callable[..., int]
) -> None:
    plant(1, CONCEPT_ID, parent=0)
    pair = edge_store.derivation_of(1)
    assert pair is not None
    assert pair.born_parent == pair.current_parent == 0
    assert not pair.has_migrated()


def test_root_has_no_derivation_row(edge_store: EdgeStore) -> None:
    assert edge_store.derivation_of(0) is None, "무부모는 루트뿐(§2.3)"


def test_derivation_is_at_most_one_per_item(
    edge_store: EdgeStore, plant: Callable[..., int]
) -> None:
    plant(1, CONCEPT_ID, parent=0)
    with pytest.raises(sqlite3.IntegrityError):
        edge_store.add_derivation(child=1, parent=0)


def test_children_current_reads_the_current_axis(
    edge_store: EdgeStore, plant: Callable[..., int]
) -> None:
    plant(1, CONCEPT_ID, parent=0)
    plant(2, STRUCTURE_ID, parent=1)
    plant(3, STRUCTURE_ID, parent=1)
    assert edge_store.children_current(1) == (2, 3)
    assert edge_store.children_current(3) == ()


def test_descendants_and_ancestors_walk_the_edges(
    edge_store: EdgeStore, plant: Callable[..., int]
) -> None:
    plant(1, CONCEPT_ID, parent=0)
    plant(2, STRUCTURE_ID, parent=1)
    plant(3, BEHAVIOUR_ID, parent=2)
    assert edge_store.descendants_current(1) == (2, 3)
    assert edge_store.ancestors_current(3) == (2, 1, 0), "가까운 순"
    assert edge_store.ancestors_current(0) == ()


def test_citation_stamps_the_revision_of_the_moment(
    edge_store: EdgeStore, plant: Callable[..., int]
) -> None:
    plant(1, CONCEPT_ID, parent=0)
    plant(2, CONCEPT_ID, parent=0)
    edge_store.add_citation(from_no=2, to_no=1, target_ordinal=3, at=5.0)
    outgoing = edge_store.citations_from(2)
    assert len(outgoing) == 1
    assert outgoing[0].target_ordinal == 3
    assert edge_store.citations_to(1)[0].from_no == 2
    assert edge_store.citations_from(1) == ()


def test_supersede_requires_a_ground_knot(edge_store: EdgeStore) -> None:
    with pytest.raises(ValueError, match="only written with a reason node"):
        edge_store.add_parallel(
            from_no=7, to_no=2, attr="supersedes", ground_knot=None, at=1.0
        )


def test_unknown_parallel_attribute_is_loud(edge_store: EdgeStore) -> None:
    with pytest.raises(ValueError, match="outside the vocabulary"):
        edge_store.add_parallel(
            from_no=7, to_no=2, attr="대체", ground_knot=4, at=1.0
        )


def test_superseded_by_gives_the_successor_and_its_ground(
    edge_store: EdgeStore, plant: Callable[..., int]
) -> None:
    plant(2, STRUCTURE_ID, parent=0)
    plant(7, STRUCTURE_ID, parent=0)
    edge_store.add_parallel(
        from_no=7, to_no=2, attr="supersedes", ground_knot=4, at=9.0
    )
    edge = edge_store.superseded_by(2)
    assert edge is not None
    assert edge.from_no == 7 and edge.ground_knot == 4
    assert edge.is_supersession()
    assert edge_store.superseded_by(7) is None, "후계에겐 후계가 없다"


def test_complements_are_read_from_either_endpoint(
    edge_store: EdgeStore, plant: Callable[..., int]
) -> None:
    plant(2, STRUCTURE_ID, parent=0)
    plant(3, STRUCTURE_ID, parent=0)
    edge_store.add_parallel(
        from_no=3, to_no=2, attr="complements", ground_knot=None, at=9.0
    )
    assert len(edge_store.complements_of(2)) == 1
    assert len(edge_store.complements_of(3)) == 1
    assert edge_store.superseded_by(2) is None, "보완은 물러남이 아니다"


def test_migration_moves_current_children_and_leaves_events(
    edge_store: EdgeStore, plant: Callable[..., int]
) -> None:
    plant(2, STRUCTURE_ID, parent=0)
    plant(3, BEHAVIOUR_ID, parent=2)
    plant(7, STRUCTURE_ID, parent=0)
    moved = edge_store.migrate_children(
        old_parent=2, new_parent=7, ground_from=7, ground_to=2, at=9.0
    )
    assert moved == 1
    pair = edge_store.derivation_of(3)
    assert pair is not None
    assert pair.born_parent == 2, "생성 부모는 불변(§2.2)"
    assert pair.current_parent == 7
    assert pair.has_migrated()
    events = edge_store.migrations_of(3)
    assert len(events) == 1
    assert (events[0].old_parent, events[0].new_parent) == (2, 7)
    assert (events[0].ground_from, events[0].ground_to) == (7, 2)


def test_migration_of_a_childless_parent_moves_nothing(
    edge_store: EdgeStore, plant: Callable[..., int]
) -> None:
    plant(2, STRUCTURE_ID, parent=0)
    plant(7, STRUCTURE_ID, parent=0)
    assert (
        edge_store.migrate_children(
            old_parent=2, new_parent=7, ground_from=7, ground_to=2, at=9.0
        )
        == 0
    )


def test_ever_had_child_survives_the_children_moving_away(
    edge_store: EdgeStore, plant: Callable[..., int]
) -> None:
    """엄격 잎은 «지금 자식 0»이 아니라 «가진 적 없음»이다."""
    plant(2, STRUCTURE_ID, parent=0)
    plant(3, BEHAVIOUR_ID, parent=2)
    plant(7, STRUCTURE_ID, parent=0)
    assert not edge_store.ever_had_child(3)
    edge_store.migrate_children(
        old_parent=2, new_parent=7, ground_from=7, ground_to=2, at=9.0
    )
    assert edge_store.children_current(2) == ()
    assert edge_store.ever_had_child(2), "생성 축이 이행해 나간 자식을 잡는다"


def test_self_referencing_edges_are_loud(edge_store: EdgeStore) -> None:
    with pytest.raises(ValueError, match="its own derivation parent"):
        edge_store.add_derivation(child=1, parent=1)
    with pytest.raises(ValueError, match="cannot be parallel to itself"):
        edge_store.add_parallel(
            from_no=1, to_no=1, attr="complements", ground_knot=None, at=1.0
        )


def test_migration_between_the_same_two_ends_is_loud(
    edge_store: EdgeStore,
) -> None:
    with pytest.raises(ValueError, match="both ends of the migration"):
        edge_store.migrate_children(
            old_parent=2, new_parent=2, ground_from=2, ground_to=2, at=1.0
        )


def test_recursive_reads_terminate_on_a_broken_cycle(
    edge_store: EdgeStore, connection: sqlite3.Connection
) -> None:
    """읽기는 쓰기 검증의 성공을 가정하지 않는다 — 순환에도 멈춘다."""
    connection.execute(
        "INSERT INTO derivation VALUES (1, 0, 2), (2, 0, 1)"
    )
    assert 1 in edge_store.descendants_current(1)
    assert 1 in edge_store.ancestors_current(1)
