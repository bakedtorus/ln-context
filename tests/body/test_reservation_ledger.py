"""ReservationLedger 공개 계약 — 사건 여섯과 계산되는 상태."""

from __future__ import annotations

import pytest

from lncontext.body.product_stage_ids import (
    IMPLEMENTATION_ID,
)
from lncontext.body.reservation_ledger import ReservationLedger


def _open(ledger: ReservationLedger, res_no: int, expires_at: float = 100.0) -> None:
    ledger.append(
        res_no,
        "opened",
        at=1.0,
        payload={"gist": "요지", "stage_tag": IMPLEMENTATION_ID, "expires_at": expires_at},
    )


def test_unknown_number_has_no_state(ledger: ReservationLedger) -> None:
    assert ledger.state(404) == "unknown"
    assert ledger.opened_payload(404) is None


def test_opened_reservation_is_open(ledger: ReservationLedger) -> None:
    _open(ledger, 5)
    assert ledger.state(5) == "open"
    assert ledger.open_reservations() == (5,)
    payload = ledger.opened_payload(5)
    assert payload is not None and payload["stage_tag"] == IMPLEMENTATION_ID


@pytest.mark.parametrize(
    "kind", ["committed", "cancelled", "expired"]
)
def test_terminal_events_close_the_reservation(
    ledger: ReservationLedger, kind: str
) -> None:
    _open(ledger, 5)
    ledger.append(5, kind, at=2.0, payload={})
    assert ledger.state(5) == kind
    assert ledger.open_reservations() == ()


def test_latest_terminal_event_wins_by_queue_order(
    ledger: ReservationLedger,
) -> None:
    """순서는 시각이 아니라 큐다 — 뒤에 눕은 사건이 상태다."""
    _open(ledger, 5)
    ledger.append(5, "expired", at=9.0, payload={})
    ledger.append(5, "committed", at=2.0, payload={})
    assert ledger.state(5) == "committed"


def test_presented_numbers_union_across_confrontations(
    ledger: ReservationLedger,
) -> None:
    _open(ledger, 5)
    ledger.append(
        5, "presented", at=2.0, payload={"numbers": [1, 2], "query": "질의"}
    )
    ledger.append(5, "presented", at=3.0, payload={"numbers": [2, 9]})
    assert ledger.presented_numbers(5) == frozenset({1, 2, 9})


def test_answered_is_a_subset_the_caller_can_diff(
    ledger: ReservationLedger,
) -> None:
    _open(ledger, 5)
    ledger.append(5, "presented", at=2.0, payload={"numbers": [1, 2, 9]})
    ledger.append(
        5,
        "answered",
        at=3.0,
        payload={"numbers": [2], "answers": {"2": "related"}},
    )
    assert ledger.answered_numbers(5) == frozenset({2})
    assert ledger.presented_numbers(5) - ledger.answered_numbers(5) == (
        frozenset({1, 9})
    ), "무응답과 «무관»을 가르는 차집합(§4.2 4항)"


def test_missing_presented_numbers_is_loud(ledger: ReservationLedger) -> None:
    _open(ledger, 5)
    with pytest.raises(ValueError, match="no number set"):
        ledger.append(5, "presented", at=2.0, payload={"query": "질의"})


def test_missing_expiry_is_loud(ledger: ReservationLedger) -> None:
    with pytest.raises(ValueError, match="no expiry time"):
        ledger.append(5, "opened", at=1.0, payload={"gist": "요지"})


def test_unknown_event_kind_is_loud(ledger: ReservationLedger) -> None:
    with pytest.raises(ValueError, match="outside the vocabulary"):
        ledger.append(5, "renewed", at=1.0, payload={})


def test_due_for_expiry_judges_only_open_reservations(
    ledger: ReservationLedger,
) -> None:
    _open(ledger, 5, expires_at=100.0)
    _open(ledger, 6, expires_at=300.0)
    _open(ledger, 7, expires_at=50.0)
    ledger.append(7, "committed", at=40.0, payload={})
    assert ledger.due_for_expiry(now=99.0) == ()
    assert ledger.due_for_expiry(now=100.0) == (5,)
    assert ledger.due_for_expiry(now=400.0) == (5, 6), "확정된 7은 없다"


def test_due_for_expiry_does_not_write_the_event(
    ledger: ReservationLedger,
) -> None:
    """판정만 한다 — 만료 사건 append와 loud 세 표면은 op의 몫."""
    _open(ledger, 5, expires_at=10.0)
    assert ledger.due_for_expiry(now=20.0) == (5,)
    assert ledger.state(5) == "open"
    assert ledger.due_for_expiry(now=20.0) == (5,)
