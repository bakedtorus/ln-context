"""project_message_op — 보낸 함에 한 줄을 눕히는 라이터 op과 읽음 표시를 올리는 op.

문(:mod:`~lncontextservice.surface.project_message_doors`)이 요청 스레드에서 상대를 읽어 대화 id와 답 좌표를 정하고, 이
op은 라이터 스레드의 쓰기 트랜잭션 안에서 자기 쪽 차례를 정해 한 줄을 쓴다. 차례(``seq``)는 그 대화에서 이
저장소가 쓴 마지막 차례에 1을 더한 값이고, 같은 트랜잭션 안에서 읽으므로 형제 프로세스의 쓰기와 겹치지 않는다.

★**대화의 상대는 하나다**: 이어 쓰는 대화에 이 저장소가 이미 다른 상대 앞으로 쓴 줄이 있으면 그 대화 id는 이
상대의 것이 아니다 — ``FIX_ARGUMENT thread_id`` (``thread_unknown``)로 거절하고 아무것도 쓰지 않는다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Dict, Mapping, Optional

from lncontext.body.body_context import BodyContext
from lncontext.body.project_message import MessageRow
from lncontext.body.refusal import Refusal
from lncontext.body.request_form import FormRequest
from lncontext.body.write_rejection import WriteRejection
from lncontext.store.durable_context import DurableContext

logger = logging.getLogger(__name__)

THREAD_UNKNOWN = "thread_unknown"


@dataclass(frozen=True)
class MessageDraft:
    """문이 정해 넘기는 한 줄의 재료 — 차례만 op이 정한다."""

    thread_id: str
    partner_store_id: str
    reply_to_seq: Optional[int]
    author_text: Optional[str]
    caller_key: Optional[str]
    sent_at: float
    body_text: str


class SendProjectMessageOp:
    """보낸 함에 한 줄 — 결과는 눕힌 :class:`~lncontext.body.project_message.MessageRow`."""

    def __init__(self, surface: str, draft: MessageDraft, *, receipt: Optional[FormRequest] = None) -> None:
        self._surface = surface
        self._draft = draft
        self._receipt = receipt

    def is_mutation(self) -> bool:
        return True

    def apply(self, ctx: DurableContext) -> MessageRow:
        body_ctx = BodyContext.of(ctx)
        form = body_ctx.request_form(self._receipt, self._surface)
        try:
            row = self._write(body_ctx)
            form.commit(node_nos=())
            return row
        except WriteRejection as error:
            form.refuse(error)
            raise
        except BaseException:
            body_ctx.rollback()
            raise

    def _write(self, body_ctx: BodyContext) -> MessageRow:
        draft = self._draft
        store = body_ctx.project_messages()
        earlier = store.rows_of_thread(draft.thread_id)
        partners = {row.partner_store_id for row in earlier}
        if partners - {draft.partner_store_id}:
            logger.warning("project message refused — thread %s already goes to another store", draft.thread_id)
            raise WriteRejection(self._surface, (Refusal(
                case="thread_goes_elsewhere",
                values={"argument_name": "thread_id", "reason_tag": THREAD_UNKNOWN, "actual": draft.thread_id,
                        "expected": "a thread with this project, or no thread_id to start one",
                        "detail": "this thread already goes to another project"},
            ),))
        seq = 1 + max((row.seq for row in earlier), default=0)
        row = store.append(draft.thread_id, draft.partner_store_id, seq, draft.reply_to_seq, draft.author_text,
                           draft.caller_key, draft.sent_at, draft.body_text)
        logger.info("project message laid — thread %s seq %d to %s reply_to %s (%d chars)", draft.thread_id, seq,
                    draft.partner_store_id[:8], draft.reply_to_seq, len(draft.body_text))
        return row


class MarkProjectMessagesReadOp:
    """읽기 문이 돌려준 상대 차례로 대화마다 ``read_seq`` 를 올린다 — 결과는 (thread_id → 지금의 ``read_seq``)."""

    def __init__(self, surface: str, partner_store_id: str, read_to: Mapping[str, int]) -> None:
        self._surface = surface
        self._partner = partner_store_id
        self._read_to = dict(read_to)

    def is_mutation(self) -> bool:
        return True

    def apply(self, ctx: DurableContext) -> Dict[str, int]:
        body_ctx = BodyContext.of(ctx)
        form = body_ctx.request_form(None, self._surface)
        try:
            store = body_ctx.project_messages()
            marked = {thread: store.mark_read(self._partner, thread, seq)
                      for thread, seq in sorted(self._read_to.items())}
            form.commit(node_nos=())
        except BaseException:
            body_ctx.rollback()
            raise
        logger.info("project messages marked read — partner %s: %s", self._partner[:8], marked)
        return marked


__all__ = ["MarkProjectMessagesReadOp", "MessageDraft", "SendProjectMessageOp", "THREAD_UNKNOWN"]
