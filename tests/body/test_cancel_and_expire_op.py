"""CancelOp·ExpireSweepOp 공개 계약 — 예약의 두 종결.

과녁 셋: **취소는 열린 예약에만**(등록된 번호의 취소는 삭제의 문이다·우회 금지) ·
**«이미 다룸»은 대상 번호를 동반한다**(중복 집계의 유일한 재료) · **만료는
행위자가 없는 자리라 loud가 여러 표면**(여기서는 error 로그 + 사건 둘).
"""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path
from typing import Any, Dict

import pytest
from write_stage import CONCEPT, STRUCTURE, WriteStage

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
)
from lncontext.body.cancel_op import CancelOp
from lncontext.body.cancel_reason import ALREADY_HANDLED, CancelReason
from lncontext.body.expire_sweep_op import JUDGE, ExpireSweepOp
from lncontext.body.register_request import RegisterRequest
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import (
    DRAFT_STATE_COMMITTED,
    DRAFT_STATE_DISCARDED,
    DRAFT_STATE_EXPIRED,
    DRAFT_STATE_UNKNOWN,
    EXPECTED_REQUIRED,
    REFUSAL_FIX_ARGUMENT,
    REFUSAL_START_OVER,
    REFUSAL_USE_OTHER_TOOL,
)


def _cancel(stage: WriteStage, reservation_no: int, reason: CancelReason) -> int:
    return CancelOp(reservation_no, reason, stage.tick()).apply(stage.ctx)


def _sweep(stage: WriteStage, now: float) -> tuple[int, ...]:
    return ExpireSweepOp(now).apply(stage.ctx)


def _last_event(database: Path, reservation_no: int, kind: str) -> Dict[str, Any]:
    """별도 read 연결로 사건 페이로드를 읽는다 — 공개 관측."""
    connection = sqlite3.connect(str(database))
    try:
        row = connection.execute(
            "SELECT payload FROM reservation_event"
            " WHERE res_no = ? AND kind = ? ORDER BY seq DESC LIMIT 1",
            (reservation_no, kind),
        ).fetchone()
    finally:
        connection.close()
    assert row is not None, f"{kind} 사건이 없다"
    loaded: Dict[str, Any] = json.loads(str(row[0]))
    return loaded


def test_cancelling_an_open_reservation_closes_it_with_one_event() -> None:
    # 보상 트랜잭션 없음 — append 하나가 전부다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept)

    acked = _cancel(stage, reserved.reservation_no, CancelReason("접었다"))

    assert acked == reserved.reservation_no
    assert stage.ctx.reservations().state(reserved.reservation_no) == "cancelled"
    assert stage.ctx.reservations().open_reservations() == ()


def test_already_handled_must_carry_the_number_it_duplicates(
    tmp_path: Path,
) -> None:
    # ★«이미 다룸»의 표현 자리는 취소뿐이고, 그 사유 열이 중복 집계의 재료다.
    database = tmp_path / "vault.db"
    stage = WriteStage(str(database))
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    existing = stage.plant("이미 있는 설계", STRUCTURE, concept)
    reserved = stage.reserve("같은 설계", STRUCTURE, concept)

    with pytest.raises(WriteRejection) as caught:
        _cancel(stage, reserved.reservation_no, CancelReason(ALREADY_HANDLED))
    refusal = caught.value.refusals()[0]
    assert refusal.code == REFUSAL_FIX_ARGUMENT
    assert refusal.values["argument_name"] == "duplicate_of_no"
    assert refusal.values["expected"] == EXPECTED_REQUIRED
    assert stage.ctx.reservations().state(reserved.reservation_no) == "open"

    _cancel(
        stage,
        reserved.reservation_no,
        CancelReason(ALREADY_HANDLED, existing),
    )

    payload = _last_event(database, reserved.reservation_no, "cancelled")
    assert payload["reason"] == ALREADY_HANDLED
    assert payload["target_no"] == existing


def test_already_handled_pointing_at_nothing_is_rejected() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept)

    with pytest.raises(WriteRejection):
        _cancel(
            stage,
            reserved.reservation_no,
            CancelReason(ALREADY_HANDLED, 8_888),
        )


def test_cancelling_a_registered_number_points_at_the_deletion_door() -> None:
    # R17 — 등록된 것의 취소를 열면 매듭 강제를 우회하는 뒷문이 된다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept)
    stage.register(
        RegisterRequest(
            reservation_no=reserved.reservation_no,
            gist="설계",
            body="설계의 본문",
            stage_tag=STRUCTURE,
            derivation_ref=concept,
        )
    )

    with pytest.raises(WriteRejection) as caught:
        _cancel(stage, reserved.reservation_no, CancelReason("무르고 싶다"))

    refusal = next(
        one
        for one in caught.value.refusals()
        if one.code == REFUSAL_USE_OTHER_TOOL
    )
    assert refusal.values["tool"] == "supersede_node_by_newer_leaf"
    assert refusal.values["draft_state"] == DRAFT_STATE_COMMITTED


def test_cancelling_an_unknown_reservation_starts_over() -> None:
    stage = WriteStage()

    with pytest.raises(WriteRejection) as caught:
        _cancel(stage, 4_242, CancelReason("없는 걸 접는다"))

    refusal = caught.value.refusals()[0]
    assert refusal.code == REFUSAL_START_OVER
    assert refusal.values["draft_state"] == DRAFT_STATE_UNKNOWN


def test_cancelling_twice_starts_over() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept)
    _cancel(stage, reserved.reservation_no, CancelReason("접었다"))

    with pytest.raises(WriteRejection) as caught:
        _cancel(stage, reserved.reservation_no, CancelReason("또 접는다"))

    refusal = caught.value.refusals()[0]
    assert refusal.code == REFUSAL_START_OVER
    assert refusal.values["draft_state"] == DRAFT_STATE_DISCARDED


# ── 만료 ────────────────────────────────────────────────────────────────────


def test_expiry_sweep_lays_the_event_and_shouts(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # ★만료 순간 행위자는 그 자리에 없다 — error 로그 + 사건.
    database = tmp_path / "vault.db"
    stage = WriteStage(str(database))
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("방치된 설계", STRUCTURE, concept, window=10.0)

    with caplog.at_level(logging.ERROR):
        expired = _sweep(stage, reserved.expires_at + 5.0)

    assert expired == (reserved.reservation_no,)
    assert stage.ctx.reservations().state(reserved.reservation_no) == "expired"
    payload = _last_event(database, reserved.reservation_no, "expired")
    assert payload["judge"] == JUDGE
    assert payload["overdue_seconds"] == pytest.approx(5.0)
    assert any(
        "draft expired" in record.message for record in caplog.records
    )


def test_a_live_reservation_is_untouched_by_the_sweep() -> None:
    # 오강등 금지 — 창 안의 예약은 건드리지 않는다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("살아 있는 설계", STRUCTURE, concept, window=100.0)

    assert _sweep(stage, reserved.expires_at - 1.0) == ()
    assert stage.ctx.reservations().state(reserved.reservation_no) == "open"


def test_registering_on_an_expired_reservation_starts_over() -> None:
    # 등록 op은 자기 시계로 다시 계산하지 않고 사건의 유무만 본다.
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("방치된 설계", STRUCTURE, concept, window=1.0)
    _sweep(stage, reserved.expires_at + 1.0)

    with pytest.raises(WriteRejection) as caught:
        stage.register(
            RegisterRequest(
                reservation_no=reserved.reservation_no,
                gist="방치된 설계",
                body="방치된 설계의 본문",
                stage_tag=STRUCTURE,
                derivation_ref=concept,
            )
        )

    refusal = next(
        one
        for one in caught.value.refusals()
        if one.code == REFUSAL_START_OVER
    )
    assert refusal.values["draft_state"] == DRAFT_STATE_EXPIRED


def test_cancelling_an_expired_reservation_starts_over() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("방치된 설계", STRUCTURE, concept, window=1.0)
    _sweep(stage, reserved.expires_at + 1.0)

    with pytest.raises(WriteRejection) as caught:
        _cancel(stage, reserved.reservation_no, CancelReason("이제 접는다"))

    refusal = caught.value.refusals()[0]
    assert refusal.code == REFUSAL_START_OVER
    assert refusal.values["draft_state"] == DRAFT_STATE_EXPIRED


def test_expired_numbers_are_never_reissued() -> None:
    # 취소·만료도 예약 열에 남아 발급 바닥을 민다(«재사용 없음»).
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    first = stage.reserve("설계 하나", STRUCTURE, concept)
    _sweep(stage, first.expires_at + 1.0)
    _cancel_target = stage.reserve("설계 둘", STRUCTURE, concept)
    _cancel(stage, _cancel_target.reservation_no, CancelReason("접었다"))

    third = stage.reserve("설계 셋", STRUCTURE, concept)

    assert third.reservation_no > _cancel_target.reservation_no
    assert _cancel_target.reservation_no > first.reservation_no
