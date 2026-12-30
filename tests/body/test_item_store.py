"""ItemStore 공개 계약 — 판 열의 append와 두 창구."""

from __future__ import annotations

from typing import Callable

import pytest

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
)
from lncontext.body.item_store import ItemStore
from lncontext.store.birth import Birth


def _add(
    item_store: ItemStore, births: Callable[[], Birth], body: str = "첫 본문"
) -> None:
    item_store.append_revision(
        birth=births(),
        item_no=1,
        verb="add",
        gist="요지",
        body=body,
        body_digest=ItemStore.digest_of(body),
        captured_at=10.0,
        actor="린",
        stage_tag=CONCEPT_ID,
    )


def _modify(
    item_store: ItemStore,
    births: Callable[[], Birth],
    body: str,
    knot_ref: int,
    captured_at: float = 20.0,
) -> None:
    item_store.append_revision(
        birth=births(),
        item_no=1,
        verb="modify",
        gist="요지",
        body=body,
        body_digest=ItemStore.digest_of(body),
        captured_at=captured_at,
        actor="린",
        knot_ref=knot_ref,
    )


def test_ordinal_starts_at_one_and_counts_up(
    item_store: ItemStore, births: Callable[[], Birth]
) -> None:
    _add(item_store, births)
    _modify(item_store, births, "둘째 본문", knot_ref=4)
    assert [row.ordinal for row in item_store.versions(1)] == [1, 2]


def test_head_is_the_latest_revision(
    item_store: ItemStore, births: Callable[[], Birth]
) -> None:
    _add(item_store, births)
    _modify(item_store, births, "둘째 본문", knot_ref=4)
    head = item_store.head(1)
    assert head is not None
    assert head.body == "둘째 본문"
    assert head.verb == "modify"


def test_current_folds_away_a_deleted_item(
    item_store: ItemStore, births: Callable[[], Birth]
) -> None:
    """head가 삭제 판이면 현행 창구에서 사라진다 — 규칙이 아니라 구조."""
    _add(item_store, births)
    first = item_store.head(1)
    assert first is not None
    item_store.append_revision(
        birth=births(),
        item_no=1,
        verb="delete",
        gist="",
        body="",
        body_digest=first.body_digest,  # 삭제 직전 현행의 digest 승계
        captured_at=30.0,
        knot_ref=9,
    )
    assert item_store.current(1) is None
    head = item_store.head(1)
    assert head is not None and head.is_deletion()
    assert head.body_digest == first.body_digest
    assert len(item_store.versions(1)) == 2, "이력에는 남는다(§6)"


def test_absent_item_reads_as_none_everywhere(item_store: ItemStore) -> None:
    assert item_store.head(404) is None
    assert item_store.current(404) is None
    assert item_store.versions(404) == ()
    assert item_store.revision_at(404, 1) is None
    assert item_store.revision_meta(404) is None


def test_revision_at_out_of_range_does_not_substitute_a_near_revision(
    item_store: ItemStore, births: Callable[[], Birth]
) -> None:
    _add(item_store, births)
    assert item_store.revision_at(1, 1) is not None
    assert item_store.revision_at(1, 2) is None


def test_digest_has_no_normalisation(
    item_store: ItemStore, births: Callable[[], Birth]
) -> None:
    assert ItemStore.digest_of("본문 ") != ItemStore.digest_of("본문")
    assert len(ItemStore.digest_of("본문")) == 32


def test_revision_by_digest_diagnoses_which_revision_was_read(
    item_store: ItemStore, births: Callable[[], Birth]
) -> None:
    _add(item_store, births, body="첫 본문")
    _modify(item_store, births, "둘째 본문", knot_ref=4)
    read = item_store.revision_by_digest(1, ItemStore.digest_of("첫 본문"))
    assert read is not None and read.ordinal == 1
    assert (
        item_store.revision_by_digest(1, ItemStore.digest_of("지어낸 본문"))
        is None
    ), "어느 판과도 불일치 = 다른 병(§5)"


def test_revisions_grounded_on_reads_the_knot_backreference(
    item_store: ItemStore, births: Callable[[], Birth]
) -> None:
    _add(item_store, births)
    _modify(item_store, births, "둘째", knot_ref=4)
    _modify(item_store, births, "셋째", knot_ref=7, captured_at=25.0)
    grounded = item_store.revisions_grounded_on(4)
    assert [row.ordinal for row in grounded] == [2]
    assert item_store.revisions_grounded_on(99) == ()


def test_revision_meta_carries_count_time_and_latest_knot(
    item_store: ItemStore, births: Callable[[], Birth]
) -> None:
    _add(item_store, births)
    _modify(item_store, births, "둘째", knot_ref=4)
    _modify(item_store, births, "셋째", knot_ref=7, captured_at=25.0)
    meta = item_store.revision_meta(1)
    assert meta is not None
    assert meta.revision_count == 3
    assert meta.latest_captured_at == 25.0
    assert meta.latest_knot_ref == 7


def test_revision_meta_of_an_unrevised_item_has_no_knot(
    item_store: ItemStore, births: Callable[[], Birth]
) -> None:
    _add(item_store, births)
    meta = item_store.revision_meta(1)
    assert meta is not None
    assert meta.revision_count == 1
    assert meta.latest_knot_ref is None


def test_unknown_verb_is_loud(
    item_store: ItemStore, births: Callable[[], Birth]
) -> None:
    with pytest.raises(ValueError, match="outside the vocabulary"):
        item_store.append_revision(
            birth=births(),
            item_no=1,
            verb="rename",
            gist="요지",
            body="본문",
            body_digest=ItemStore.digest_of("본문"),
            captured_at=1.0,
        )


def test_truncated_digest_is_loud(
    item_store: ItemStore, births: Callable[[], Birth]
) -> None:
    with pytest.raises(ValueError, match="sha256"):
        item_store.append_revision(
            birth=births(),
            item_no=1,
            verb="add",
            gist="요지",
            body="본문",
            body_digest=b"\x00" * 16,
            captured_at=1.0,
            stage_tag=CONCEPT_ID,
        )
