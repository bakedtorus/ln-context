"""예약 초안 = 프로세스 메모리 — 원장에는 저장 필수분만.

여기서 보는 것 셋:

- **원장이 얇다** — ``opened`` 에 요지·본문·층 태그가 없고 ``presented`` 에 질의
  반향이 없다(사건 열은 append-only라 짧은 수명의 재료를 적으면 영구히 쌓인다).
- **확정 재료의 자리가 메모리다** — as_reserved도 표류의 기준도 초안 장부에서
  오고, 원장에 옛 형태의 본문 사본이 있어도 그쪽을 보지 않는다.
- **경계와 정리** — 초안이 프로세스 경계를 넘지 못한 자리는 loud 거절이고(예약은
  살아 있다), 종결(확정·취소·만료)과 형제 프로세스의 종결 발견이 초안을 놓는다.

프로세스 경계는 **같은 파일에 붙는 둘째 무대**로 재현한다 — 재기동한 서버와 형제
프로세스가 저장소에서 구별되지 않으므로(둘 다 «남이 연 예약»이다) 한 장치가 둘을
다 세운다.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from pathlib import Path
from typing import Any, Dict

import pytest

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
    IMPLEMENTATION_ID,
)
from lncontext.body.cancel_op import CancelOp
from lncontext.body.cancel_reason import CancelReason
from lncontext.body.expire_sweep_op import ExpireSweepOp
from lncontext.body.register_request import RegisterRequest
from lncontext.body.hit_response import UNRELATED
from lncontext.body.reserved_drafts import ReservedDraft, ReservedDrafts
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import (
    DRAFT_STATE_OPEN,
    REFUSAL_RETRY_SAME,
    REFUSAL_START_OVER,
    REFUSAL_USE_OTHER_TOOL,
)

from tests.body.write_stage import CONCEPT, STRUCTURE, WriteStage


def _payload(database: Path, res_no: int, kind: str) -> Dict[str, Any]:
    """별도 read 연결로 사건 페이로드를 읽는다 — 공개 관측."""
    connection = sqlite3.connect(str(database))
    try:
        row = connection.execute(
            "SELECT payload FROM reservation_event"
            " WHERE res_no = ? AND kind = ? ORDER BY seq DESC LIMIT 1",
            (res_no, kind),
        ).fetchone()
    finally:
        connection.close()
    assert row is not None, f"{kind} 사건이 없다"
    loaded: Dict[str, Any] = json.loads(str(row[0]))
    return loaded


def _fatten(database: Path, res_no: int, body: str) -> None:
    """옛 형태(본문 사본을 안은 ``opened``)를 그대로 재현한다.

    상향하지 않는다는 결정의 시험이다 — 이미 누운 행은 그대로 두고, 읽는 코드가
    그 키를 안 보는 것으로 족하다.
    """
    connection = sqlite3.connect(str(database))
    try:
        row = connection.execute(
            "SELECT seq, payload FROM reservation_event"
            " WHERE res_no = ? AND kind = 'opened'",
            (res_no,),
        ).fetchone()
        assert row is not None
        payload = json.loads(str(row[1]))
        payload.update({"gist": "옛 요지", "body": body, "stage_tag": IMPLEMENTATION_ID})
        connection.execute(
            "UPDATE reservation_event SET payload = ? WHERE seq = ?",
            (json.dumps(payload, ensure_ascii=False), int(row[0])),
        )
        connection.commit()
    finally:
        connection.close()


# ── 장부 자체 ────────────────────────────────────────────────────────────────


def test_the_draft_ledger_seats_reads_and_releases() -> None:
    drafts = ReservedDrafts()
    draft = ReservedDraft(gist="요지", body="본문", stage_tag=STRUCTURE)

    assert drafts.of(7) is None and drafts.count() == 0
    drafts.seat(7, draft)
    assert drafts.of(7) == draft and drafts.count() == 1
    assert drafts.release(7) is True
    assert drafts.release(7) is False, "멱등 — 여러 자리에서 불려도 무해하다"
    assert drafts.count() == 0


# ── 원장의 무게 ──────────────────────────────────────────────────────────────


def test_the_ledger_keeps_only_what_the_computation_reads(
    tmp_path: Path,
) -> None:
    """``opened`` = 만료 시각·상위 후보 · ``presented`` = 제시 번호 집합."""
    database = tmp_path / "vault.db"
    stage = WriteStage(str(database))
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve(
        "설계", STRUCTURE, concept, body="예약 때의 긴 본문" * 20
    )

    opened = _payload(database, reserved.reservation_no, "opened")
    presented = _payload(database, reserved.reservation_no, "presented")

    assert set(opened) == {"expires_at", "parent_ref", "actor"}
    assert "numbers" in presented and "query" not in presented
    # 계산이 읽는 둘은 그대로 있다 — 얇아진 것이지 비워진 것이 아니다.
    assert stage.ctx.reservations().due_for_expiry(now=10_000.0) == (
        reserved.reservation_no,
    )


def test_the_draft_holds_what_the_ledger_no_longer_does(
    tmp_path: Path,
) -> None:
    stage = WriteStage(str(tmp_path / "vault.db"))
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept, body="예약 때의 본문")

    draft = stage.ctx.drafts().of(reserved.reservation_no)

    assert draft is not None
    assert (draft.gist, draft.body, draft.stage_tag) == (
        "설계",
        "예약 때의 본문",
        STRUCTURE,
    )


# ── as_reserved ─────────────────────────────────────────────────────────────


def test_as_reserved_confirms_from_process_memory(tmp_path: Path) -> None:
    stage = WriteStage(str(tmp_path / "vault.db"))
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept, body="예약 때의 본문")

    outcome = stage.register(
        RegisterRequest(
            reservation_no=reserved.reservation_no,
            as_reserved=True,
            derivation_ref=concept,
        )
    )

    head = stage.ctx.items().head(outcome.item_no)
    assert head is not None
    assert (head.gist, head.body, head.stage_tag) == (
        "설계",
        "예약 때의 본문",
        STRUCTURE,
    )
    assert stage.ctx.drafts().count() == 0, "확정이 곧 초안의 종결이다"


def test_as_reserved_across_a_process_boundary_is_refused_loudly(
    tmp_path: Path,
) -> None:
    """서버 재기동·형제 프로세스 — 예약은 살아 있고 없는 것은 본문뿐이다."""
    database = tmp_path / "vault.db"
    opener = WriteStage(str(database))
    concept = opener.plant(CONCEPT_ID, CONCEPT)
    reserved = opener.reserve("설계", STRUCTURE, concept, body="예약 때의 본문")

    reborn = WriteStage(str(database))
    with pytest.raises(WriteRejection) as caught:
        reborn.register(
            RegisterRequest(
                reservation_no=reserved.reservation_no,
                as_reserved=True,
                derivation_ref=concept,
            )
        )

    refusals = caught.value.refusals()
    assert [one.code for one in refusals] == [REFUSAL_USE_OTHER_TOOL], (
        "다른 위반을 함께 말하면 재료 부재의 그림자가 loud를 소음으로 만든다"
    )
    refusal = refusals[0]
    assert refusal.values["tool"] == "modify_and_commit_draft"
    assert refusal.values["arguments"] == {
        "draft_no": reserved.reservation_no
    }
    assert refusal.values["draft_state"] == DRAFT_STATE_OPEN
    # 예약은 살아 있고 항목은 서지 않았다.
    assert (
        reborn.ctx.reservations().state(reserved.reservation_no) == "open"
    )
    assert reborn.ctx.items().head(reserved.reservation_no) is None


# ── 표류의 기준 ──────────────────────────────────────────────────────────────


def test_the_drift_baseline_is_the_draft_not_the_ledger(
    tmp_path: Path,
) -> None:
    """원장에 옛 본문 사본이 남아 있어도 기준은 메모리의 초안이다."""
    database = tmp_path / "vault.db"
    stage = WriteStage(str(database))
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept, body="예약 때의 본문")
    _fatten(database, reserved.reservation_no, "완전히 다른 옛 본문")

    # 초안과 **바이트 동일**이므로 계량 없이(``drift=None``) 지난다 — 원장의
    # 사본을 봤다면 «달라졌는데 값이 없다»로 R11이 섰을 것이다.
    outcome = stage.register(
        RegisterRequest(
            reservation_no=reserved.reservation_no,
            gist="설계",
            body="예약 때의 본문",
            stage_tag=STRUCTURE,
            derivation_ref=concept,
        )
    )

    head = stage.ctx.items().head(outcome.item_no)
    assert head is not None and head.body == "예약 때의 본문"


def test_a_body_without_a_baseline_is_refused_then_passes_on_retry(
    tmp_path: Path,
) -> None:
    """기준이 없으면 «잴 수 없다»로 거절하고, 그 재대면이 기준을 세운다."""
    database = tmp_path / "vault.db"
    opener = WriteStage(str(database))
    concept = opener.plant(CONCEPT_ID, CONCEPT)
    sibling = opener.plant("먼저 선 설계", STRUCTURE, concept)
    reserved = opener.reserve("설계", STRUCTURE, concept, body="예약 때의 본문")

    reborn = WriteStage(str(database))
    reborn.will_meet(sibling)
    request = RegisterRequest(
        reservation_no=reserved.reservation_no,
        gist="설계",
        body="다시 띄운 서버에서 적어 보낸 본문",
        stage_tag=STRUCTURE,
        derivation_ref=concept,
    )
    with pytest.raises(WriteRejection) as caught:
        reborn.register(request)

    refusal = next(
        one
        for one in caught.value.refusals()
        if one.code == REFUSAL_RETRY_SAME
    )
    assert refusal.values["draft_no"] == reserved.reservation_no
    assert str(sibling) in refusal.values["similar_nodes"]
    # 재대면이 저장돼야 다음 시도에서 그 번호에 답할 수 있다(합집합).
    assert sibling in reborn.ctx.reservations().presented_numbers(
        reserved.reservation_no
    )

    # 그 재대면이 제출 본문을 기준으로 앉혔으므로 같은 본문은 표류 0으로 선다. 보인 번호는
    # 모두 답해야 확정된다.
    shown = reborn.ctx.reservations().presented_numbers(reserved.reservation_no)
    outcome = reborn.register(
        replace(request, hit_responses={one: UNRELATED for one in shown})
    )
    head = reborn.ctx.items().head(outcome.item_no)
    assert head is not None
    assert head.body == "다시 띄운 서버에서 적어 보낸 본문"
    assert reborn.ctx.drafts().count() == 0


def test_a_reconfrontation_reseats_the_baseline_so_the_same_call_passes(
) -> None:
    """재대면은 제출 본문을 **무조건** 기준으로 앉힌다(버그 고침).

    앞 판은 초안이 살아 있으면 안 앉혔고, 그러면 표면의 계량이 늘 옛 초안과 재서
    같은 호출이 영원히 같은 표류로 거절됐다 — 거절이 가리킨 «그대로 다시»가
    성립하지 않는 자리였다.
    """
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept, body="예약 때의 본문")

    drifted = RegisterRequest(
        reservation_no=reserved.reservation_no,
        gist="설계",
        body="완전히 다른 글이 됐다",
        stage_tag=STRUCTURE,
        derivation_ref=concept,
        drift=0.51,
    )
    with pytest.raises(WriteRejection):
        stage.register(drifted)

    draft = stage.ctx.drafts().of(reserved.reservation_no)
    assert draft is not None and draft.body == "완전히 다른 글이 됐다"


# ── 종결마다 놓는다 ──────────────────────────────────────────────────────────


def test_cancelling_releases_the_draft() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept)

    CancelOp(reserved.reservation_no, CancelReason("접었다"), stage.tick()).apply(
        stage.ctx
    )

    assert stage.ctx.drafts().count() == 0


def test_expiry_releases_the_draft() -> None:
    stage = WriteStage()
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept, window=1.0)

    expired = ExpireSweepOp(stage.now() + 10_000.0).apply(stage.ctx)

    assert expired == (reserved.reservation_no,)
    assert stage.ctx.drafts().count() == 0


def test_registration_releases_a_draft_closed_by_a_sibling_process(
    tmp_path: Path,
) -> None:
    """형제가 닫은 예약을 **내가 발견한 자리**에서 놓는다(누수 방지)."""
    database = tmp_path / "vault.db"
    stage = WriteStage(str(database))
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept)

    sibling = WriteStage(str(database))
    CancelOp(
        reserved.reservation_no, CancelReason("남이 접었다"), sibling.tick()
    ).apply(sibling.ctx)
    assert stage.ctx.drafts().count() == 1, "그 사건은 내 메모리에 안 온다"

    with pytest.raises(WriteRejection) as caught:
        stage.register(
            RegisterRequest(
                reservation_no=reserved.reservation_no,
                gist="설계",
                body="설계의 본문",
                stage_tag=STRUCTURE,
                derivation_ref=concept,
            )
        )

    assert caught.value.has(REFUSAL_START_OVER), "취소된 예약 — 새로 연다"
    assert stage.ctx.drafts().count() == 0


def test_cancelling_releases_a_draft_closed_by_a_sibling_process(
    tmp_path: Path,
) -> None:
    database = tmp_path / "vault.db"
    stage = WriteStage(str(database))
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept)

    sibling = WriteStage(str(database))
    ExpireSweepOp(sibling.now() + 10_000.0).apply(sibling.ctx)

    with pytest.raises(WriteRejection):
        CancelOp(
            reserved.reservation_no, CancelReason("접었다"), stage.tick()
        ).apply(stage.ctx)

    assert stage.ctx.drafts().count() == 0


# ── 옛 저장소 ────────────────────────────────────────────────────────────────


def test_a_store_with_fat_old_payloads_still_opens_and_expires(
    tmp_path: Path,
) -> None:
    """상향하지 않는다 — 되읽는 코드가 그 키를 안 보므로 그대로 열린다."""
    database = tmp_path / "vault.db"
    stage = WriteStage(str(database))
    concept = stage.plant(CONCEPT_ID, CONCEPT)
    reserved = stage.reserve("설계", STRUCTURE, concept, window=1.0)
    _fatten(database, reserved.reservation_no, "옛 본문")

    reborn = WriteStage(str(database))
    assert reborn.ctx.reservations().state(reserved.reservation_no) == "open"

    expired = ExpireSweepOp(reborn.now() + 10_000.0).apply(reborn.ctx)

    assert expired == (reserved.reservation_no,)
    assert (
        reborn.ctx.reservations().state(reserved.reservation_no) == "expired"
    )
