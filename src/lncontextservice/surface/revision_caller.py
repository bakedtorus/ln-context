"""판의 호출자 칸 — 판을 쓰는 문이 그 판에 실을 호출자 key 를 정하는 한 자리.

판 행의 ``actor`` 는 쓰는 쪽이 스스로 적는 ``author_text`` 라 작성자 판별의 근거가 될
수 없다. 그래서 판을 쓰는 문(확정 넷과 ``move_leaf_to_other_stage``)은 호출
귀속(:mod:`~lncontextservice.surface.call_attribution`)이 정한 호출자 key 를 판의 ``caller_key``
칸에 따로 남긴다.

★**요청 스레드에서 읽는다**: op 은 :class:`~lncontext.store.durable_writer.DurableWriter`
의 스레드에서 돌고, 그 스레드에서는 호출 동안 세운 ContextVar 가 비어 있다.
그래서 문이 :func:`revision_caller_key` 를 요청 스레드에서 불러 op 에 명시 인자로 넘긴다 —
요청 receipt 를 넘기는 방식과 같다.

★**귀속되지 않은 호출은 비운다**: 연결이 결속한 세션으로 채워 넣지 않는다. 그 판이
«귀속 미상»임을 판 행이 스스로 말해야, 판을 읽는 쪽이 추측한 작성자를 사실로 읽지
않는다.

★**연결 자신이 호출자인 자리도 채운다**: Hermes 는 세션마다 선 문이 호출자다.
그 귀속은 호출자 단위 칸을 연결의 칸으로 두지만(:func:`~lncontextservice.surface.
call_attribution.active_caller` 가 비어 있다) 판에는 그 호출자 key 가 남는다 — 그래서
이 모듈은 :func:`~lncontextservice.surface.call_attribution.attributed_caller_key` 를 읽는다.

모듈 경계: 이 모듈은 :func:`~lncontextservice.surface.call_attribution.attributed_caller_key`
하나만 읽고, 쓰기 표면이 이 함수 하나만 부른다. 이 모듈을 빼면 쓰기 표면은 ``None`` 을 넘기고
판의 칸이 비어 있을 뿐 나머지는 그대로 돈다.
"""

from __future__ import annotations

import logging
from typing import Optional

from lncontextservice.surface.call_attribution import attributed_caller_key

logger = logging.getLogger(__name__)


def revision_caller_key() -> Optional[str]:
    """지금 호출의 귀속된 호출자 key — 귀속되지 않았으면 ``None``(판의 칸을 비운다)."""
    caller = attributed_caller_key()
    if caller:
        logger.debug("revision caller — the revision carries caller %s", caller)
        return caller
    logger.debug(
        "revision caller — the call is not attributed; the revision's caller_key "
        "stays empty (no connection session is filled in)"
    )
    return None


__all__ = ["revision_caller_key"]
