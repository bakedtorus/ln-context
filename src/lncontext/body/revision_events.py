"""revision_events — 판 한 줄을 이력 사건으로 세우는 **한 자리**.

판 열을 시각 축의 사건으로 읽는 창구가 둘이 됐다 — 항목 하나의 전수를 세우는
이력열람 1단계(:class:`~lncontext.body.history_view.HistoryView`)와 저장소 전체의
최근을 세우는 최근활동(:class:`~lncontext.body.recency_view.RecencyView`). 둘이
같은 판을 읽고 **같은 문면**을 내야 하므로 조립을 여기 한 벌만 둔다.

★**결함 관측이 이 한 벌에 있다**: 무근거 개정·사유 없는 재분류의 loud error는 판을
사건으로 읽는 바로 이 자리의 판정이다. 창구마다 따로 두면 같은 판정이 두 자리에
살아 한 벌이 낡고, 뭉쳐 두지 않으면 어느 창구로 읽었느냐에 따라 결함이 보였다
안 보였다 한다.

★**옛 태그는 열의 순서에서만 나온다**: 재분류 판이 스스로 나르는 것은 새
태그뿐이라, «그 판 **이전에** 태그를 말한 마지막 판»을 밖에서 줘야 한다. 전수를
읽는 창구는 열을 앞에서 훑으며 들고 가고(:func:`revision_column_events`), 최근만
읽는 창구는 그 판 하나에 대해 저장소에 되묻는다 — 어느 쪽이든 답은 같은 값이다.
"""

from __future__ import annotations

import logging
from typing import List, Optional, Sequence, Tuple

from lncontext.body.history_event import REVISION, HistoryEvent
from lncontext.body.item_revision import ItemRevision

logger = logging.getLogger(__name__)


def revision_event(
    item_no: int,
    revision: ItemRevision,
    previous_tag: Optional[str] = None,
) -> HistoryEvent:
    """판 한 줄 — 재분류면 옛→새 태그와 사유를 함께 싣는다.

    ★**재분류는 «무근거 개정»이 아니다**: 근거 매듭 검사는 *내용을 고치거나
    지우는* 판의 것이고, 재배치는 근거 매듭을 요구하지 않는다(요구하면
    교착). 여기서 동사만 보고 결함으로 세면 정상 재분류마다 loud error가
    하나씩 쌓여 진짜 흔적이 소음에 묻힌다.

    사유 없는 재분류는 그 자체가 결함이므로(저장 형태가 막지만 옛 저장소·수기
    조작이 있을 수 있다) loud error를 남긴다 — 답은 그대로 준다(«답을 막으면
    그 흔적을 볼 수단까지 막힌다»).
    """
    if revision.is_retag():
        if not (revision.note or "").strip():
            logger.error(
                "retag revision with no reason — node %d · revision %d "
                "(a trace of write validation being bypassed)",
                item_no,
                revision.ordinal,
            )
        return HistoryEvent(
            kind=REVISION,
            at=revision.captured_at,
            ordinal=revision.ordinal,
            verb=revision.verb,
            old_stage_tag=previous_tag,
            new_stage_tag=revision.stage_tag,
            note=revision.note,
        )
    ungrounded = revision.verb != "add" and revision.knot_ref is None
    if ungrounded:
        logger.error(
            "ungrounded revision — node %d · revision %d · verb %s carries "
            "no reason node (a trace of write validation being bypassed)",
            item_no,
            revision.ordinal,
            revision.verb,
        )
    return HistoryEvent(
        kind=REVISION,
        at=revision.captured_at,
        ordinal=revision.ordinal,
        verb=revision.verb,
        knot_ref=revision.knot_ref,
        is_ungrounded=ungrounded,
    )


def revision_column_events(
    item_no: int, versions: Sequence[ItemRevision]
) -> Tuple[HistoryEvent, ...]:
    """판 열 **전량**을 사건으로 — 옛 태그를 앞에서부터 들고 간다.

    *versions* 는 서수 순이어야 한다(:meth:`~lncontext.body.item_store.ItemStore.
    versions` 가 그렇게 준다) — 옛 태그가 열의 순서에서만 나오므로 순서가 곧
    정확성이다.
    """
    events: List[HistoryEvent] = []
    previous_tag: Optional[str] = None
    for revision in versions:
        events.append(revision_event(item_no, revision, previous_tag))
        if revision.stage_tag is not None:
            previous_tag = revision.stage_tag
    return tuple(events)
