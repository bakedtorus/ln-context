"""세션 공급의 «답하지 않은 대화» 절.

쉬던 세션은 도착 신호를 받지 못하므로, 세션을 시작하거나 compaction 뒤에 다시 공급받을 때 이 절이
읽지 않은 대화를 알린다. 등록부의 다른 프로젝트마다 그 저장소를
읽기 전용으로 열어 이 프로젝트 앞으로 온 줄을 읽고, 이 저장소의 같은 상대 줄과 맞대어 답하지 않은 대화를
고른다(계산은 :func:`~lncontext.body.project_message.thread_states`).

★**본문은 싣지 않는다**: 절에는 프로젝트 좌표, thread_id, 상대의 마지막 차례만 선다 — 글은 ``get_project_messages``
로 읽는다.

★**프로젝트마다 읽기 시간에 상한을 둔다**: 연결에 진행 처리기를 걸어 상한을 넘긴 질의를 끊는다. 읽지 못한
프로젝트(풀리지 않음·낡은 줄·봉인·시간 초과·읽기 실패)는 그 이름과 사유를 절에 싣고 warning을 남긴다 —
조용히 빼지 않는다.

모듈 경계: 공급 조립(:mod:`~lncontextservice.hooks.warm_supply`)이 :func:`unanswered_messages_section` 하나만 부른다. 이
모듈은 등록부·다른 프로젝트 열기·보낸 함 창구만 읽고, 공급 재료의 꼴을 모른다.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from lncontext.body.project_message import ProjectMessageStore, thread_states
from lncontext.interface_text import text
from lncontextservice.surface.message_partner import (
    PROJECT_READ_SECONDS,
    UnreadableProject,
    rows_of_every_partner,
)

logger = logging.getLogger(__name__)

@dataclass(frozen=True)
class UnansweredRow:
    project_name: str
    store_id_prefix: str
    thread_id: str
    partner_last_seq: int


def unanswered_messages_section(
    own_store_id: str,
    own_messages: ProjectMessageStore,
    registry_directory: Optional[Path],
    read_seconds: float = PROJECT_READ_SECONDS,
    monotonic: Callable[[], float] = time.monotonic,
) -> str:
    """절 한 벌 — 답하지 않은 대화도 읽지 못한 프로젝트도 없으면 빈 문자열."""
    rows, unreadable = unanswered_threads(own_store_id, own_messages, registry_directory, read_seconds, monotonic)
    if not rows and not unreadable:
        return ""
    lines = [text("hook.supply.unanswered_header")]
    lines.extend(text("hook.supply.unanswered_row", project=f"{one.project_name}#{one.store_id_prefix}",
                      thread_id=one.thread_id, partner_last_seq=one.partner_last_seq) for one in rows)
    lines.extend(text("hook.supply.unanswered_unreadable", project=one.project_name, reason=one.reason_tag)
                 for one in unreadable)
    return "\n".join(lines)


def unanswered_threads(
    own_store_id: str,
    own_messages: ProjectMessageStore,
    registry_directory: Optional[Path],
    read_seconds: float = PROJECT_READ_SECONDS,
    monotonic: Callable[[], float] = time.monotonic,
) -> Tuple[List[UnansweredRow], List[UnreadableProject]]:
    """등록부의 다른 프로젝트마다 답하지 않은 대화와, 읽지 못한 프로젝트."""
    partners, unreadable = rows_of_every_partner(own_store_id, registry_directory, read_seconds, monotonic)
    rows = [
        UnansweredRow(partner.name, partner.store_id[:8], thread, state.partner_last_seq)
        for partner in partners
        for thread, state in sorted(thread_states(own_messages.rows_to(partner.store_id), partner.rows).items())
        if state.unanswered
    ]
    return rows, unreadable


__all__ = [
    "PROJECT_READ_SECONDS",
    "UnansweredRow",
    "UnreadableProject",
    "unanswered_messages_section",
    "unanswered_threads",
]
