"""열린 초안 고지의 잎 판정.

잎 모듈은 명시 인자만 받으므로 저장소 없이 조회 두 개를 사전으로 세워 잰다.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from lncontext.body.product_stage_ids import (
    BEHAVIOUR_ID,
    CONCEPT_ID,
    IDEA_ID,
)
from lncontext.body.open_draft_notice import open_drafts_notice
from lncontext.body.reserved_drafts import ReservedDraft
from lncontext.interface_text import NOTICE_OPEN_DRAFTS

NOW = 1_000.0


def _payloads(**expiry_by_no: float) -> Dict[int, Dict[str, Any]]:
    return {
        int(name[1:]): {"parent_ref": 7, "expires_at": expires}
        for name, expires in expiry_by_no.items()
    }


def _notice(own: int, payloads: Dict[int, Dict[str, Any]], held: Dict[int, ReservedDraft], shown_max: int = 20):
    def payload_of(number: int) -> Optional[Dict[str, Any]]:
        return payloads.get(number)

    return open_drafts_notice(own, tuple(payloads), payload_of, held.get, NOW, shown_max)


def test_held_drafts_carry_their_summary_and_the_rest_carry_only_a_number() -> None:
    payloads = _payloads(n12=NOW + 60, n10=NOW + 60, n11=NOW + 60)
    held = {10: ReservedDraft(gist="앞 초안", body="본문", stage_tag=BEHAVIOUR_ID)}

    notice = _notice(12, payloads, held)

    assert notice is not None
    assert notice.kind == NOTICE_OPEN_DRAFTS
    assert notice.value("drafts") == [
        {"draft_no": 10, "summary_text": "앞 초안", "stage_tag": BEHAVIOUR_ID, "parent_no": 7}
    ]
    assert notice.value("elsewhere_draft_nos") == [11]
    assert notice.value("omitted_count") is None


def test_its_own_number_and_expired_or_unknown_reservations_are_left_out() -> None:
    payloads = _payloads(n5=NOW + 60, n6=NOW, n7=NOW - 1)
    held = {6: ReservedDraft(gist="만료", body="", stage_tag=CONCEPT_ID)}

    assert _notice(5, payloads, held) is None

    def none_payload(number: int) -> Optional[Dict[str, Any]]:
        return None

    assert open_drafts_notice(1, (2, 3), none_payload, held.get, NOW) is None


def test_past_the_cap_the_rest_is_counted_in_order() -> None:
    payloads = _payloads(n9=NOW + 60, n3=NOW + 60, n4=NOW + 60, n8=NOW + 60)
    held = {n: ReservedDraft(gist=f"초안 {n}", body="", stage_tag=IDEA_ID) for n in (3, 4, 8, 9)}

    notice = _notice(99, payloads, held, shown_max=2)

    assert notice is not None
    assert [row["draft_no"] for row in notice.value("drafts")] == [3, 4]
    assert notice.value("omitted_count") == 2
