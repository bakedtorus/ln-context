"""NumberIssuer 공개 계약 — 단조증가·재사용 없음."""

from __future__ import annotations

import sqlite3
from typing import Callable

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
    STRUCTURE_ID,
)
from lncontext.body.number_issuer import NumberIssuer
from lncontext.body.reservation_ledger import ReservationLedger


def test_first_number_is_one_because_zero_is_the_root(
    issuer: NumberIssuer, connection: sqlite3.Connection
) -> None:
    assert issuer.next_number(connection) == 1


def test_confirmed_items_raise_the_floor(
    issuer: NumberIssuer,
    connection: sqlite3.Connection,
    plant: Callable[..., int],
) -> None:
    plant(1, CONCEPT_ID, parent=0)
    plant(4, STRUCTURE_ID, parent=1)
    assert issuer.next_number(connection) == 5


def test_open_reservation_holds_its_number(
    issuer: NumberIssuer,
    connection: sqlite3.Connection,
    ledger: ReservationLedger,
) -> None:
    ledger.append(1, "opened", at=1.0, payload={"expires_at": 9.0})
    assert issuer.next_number(connection) == 2


def test_cancelled_and_expired_numbers_are_never_reused(
    issuer: NumberIssuer,
    connection: sqlite3.Connection,
    ledger: ReservationLedger,
    plant: Callable[..., int],
) -> None:
    """«보상 트랜잭션 없음»의 귀결 — 사건이 남아 바닥을 올린다."""
    plant(1, CONCEPT_ID, parent=0)
    ledger.append(2, "opened", at=1.0, payload={"expires_at": 9.0})
    ledger.append(2, "cancelled", at=2.0, payload={"reason": "already_covered"})
    ledger.append(3, "opened", at=3.0, payload={"expires_at": 9.0})
    ledger.append(3, "expired", at=9.1, payload={})
    assert issuer.next_number(connection) == 4
    plant(4, STRUCTURE_ID, parent=1)
    assert issuer.next_number(connection) == 5


def test_issuing_twice_without_a_write_repeats_itself(
    issuer: NumberIssuer, connection: sqlite3.Connection
) -> None:
    """발급의 영속은 예약 사건이 진다 — 열에 안 눕으면 바닥이 안 오른다.

    발급과 ``reservation.opened`` append가 한 op·한 트랜잭션이어야 하는 이유가
    이것이다.
    """
    assert issuer.next_number(connection) == issuer.next_number(connection)
