"""대면 순간 열려 있는 다른 초안을 고지 하나로 싣는다.

대면은 확정된 node만 검색하므로, 같은 쓰는 이가 초안 둘을 겹쳐 열면 뒤의 대면은
앞의 아직 확정되지 않은 초안을 보지 못한다(대면의 14%). 대면의
1목적이 중복 발견이라 그 틈을 이 고지가 메운다.

이 모듈은 잎이다 — 저장소도 BodyContext도 읽지 않고, 열린 예약 번호와 두 조회를
명시 인자로 받는다. 부르는 자리는 :class:`~lncontext.body.reserve_op.ReserveOp`
하나이고, 이 모듈을 빼도 대면은 그대로 돈다.

열린 초안 번호는 아직 node가 아니므로 제시 번호 집합에 넣지 않는다 — 관계 답의
대상이 아니고, 쓰는 이의 응대는 자기 초안을 버리거나 앞 초안의 확정을 기다리는
것이다.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence

from lncontext.body.notice import Notice
from lncontext.body.reserved_drafts import ReservedDraft
from lncontext.interface_text import NOTICE_OPEN_DRAFTS

logger = logging.getLogger(__name__)

# 한 고지에 싣는 열린 초안의 상한 — 열린 초안은 보통 몇 개뿐이고, 넘친 수는
# omitted_count가 말한다.
OPEN_DRAFTS_SHOWN_MAX = 20

PARENT_REF_KEY = "parent_ref"
EXPIRES_AT_KEY = "expires_at"


def open_drafts_notice(
    own_no: int,
    open_nos: Sequence[int],
    opened_payload_of: Callable[[int], Optional[Mapping[str, Any]]],
    draft_of: Callable[[int], Optional[ReservedDraft]],
    now: float,
    shown_max: int = OPEN_DRAFTS_SHOWN_MAX,
) -> Optional[Notice]:
    """자기와 만료분을 뺀 열린 예약을 번호순으로 — 없으면 ``None``."""
    drafts: List[Dict[str, Any]] = []
    elsewhere: List[int] = []
    omitted = 0
    for number in sorted(open_nos):
        if number == own_no:
            continue
        payload = opened_payload_of(number)
        if payload is None or float(payload.get(EXPIRES_AT_KEY, 0.0)) <= now:
            continue
        if len(drafts) + len(elsewhere) >= shown_max:
            omitted += 1
            continue
        draft = draft_of(number)
        if draft is None:
            elsewhere.append(number)
            logger.info(
                "open draft held elsewhere — number %d has no text in this "
                "process (why=open_draft_text_elsewhere)",
                number,
            )
            continue
        drafts.append(
            {
                "draft_no": number,
                "summary_text": draft.gist,
                "stage_tag": draft.stage_tag,
                "parent_no": payload.get(PARENT_REF_KEY),
            }
        )
    if not drafts and not elsewhere:
        return None
    values: Dict[str, Any] = {"drafts": drafts, "elsewhere_draft_nos": elsewhere}
    if omitted:
        values["omitted_count"] = omitted
    logger.debug(
        "open drafts shown to draft %d — %d held · %d elsewhere · %d omitted "
        "(why=open_drafts_shown)",
        own_no,
        len(drafts),
        len(elsewhere),
        omitted,
    )
    return Notice(kind=NOTICE_OPEN_DRAFTS, values=values)
