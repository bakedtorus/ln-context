"""DefinitionBoundWriter — 쓰기마다 호출의 정의 판을 묶어 트랜잭션 안에서 대조하는 얇은 감싸기.

호출은 읽기 연결의 판으로 판정하고 쓰기는 라이터 스레드의 트랜잭션에서 선다. 그 사이에 다른 프로세스가 새 판을
적용했으면 앞의 판정은 옛 표의 것이다. 그래서 쓰기 폼마다 그 호출의 판 번호를 묶어, 쓰기 잠금을 잡은 트랜잭션 안에서
마지막 판을 다시 읽고 다르면 아무것도 쓰지 않고 :class:`DefinitionMoved` 로 멈춘다 — 제출의 한 자리
(:class:`~lncontextservice.surface.writer_submission.WriterSubmission`)가 그것을 RETRY_SAME(``definition_changed``)으로
답하므로, 같은 호출을 다시 부르면 새 판으로 판정된다. 같으면 라이터 연결도 그 판을 쓴다.

``submit`` 하나만 감싼다: 큐도 재시도도 라이터의 것이고, 이 감싸기를 빼면 쓰기는 판을 대조하지 않는다(모듈 경계).
"""

from __future__ import annotations

import logging
from concurrent.futures import Future
from typing import Any, Callable, TypeVar

from lncontext.body.body_context import BodyContext
from lncontext.store.durable_context import DurableContext
from lncontext.store.durable_op import DurableOp
from lncontext.store.durable_writer import DurableWriter

logger = logging.getLogger(__name__)

_T = TypeVar("_T")


class DefinitionMoved(Exception):
    """호출이 판정한 판과 트랜잭션 안의 마지막 판이 다르다 — 아무것도 쓰지 않았다."""

    def __init__(self, call_revision_no: int, standing_revision_no: int) -> None:
        super().__init__(f"judged by stage definition revision {call_revision_no}, standing {standing_revision_no}")


class DefinitionBoundWriter:
    """라이터 하나를, 부르는 순간의 판에 묶어 제출하는 꼴로 감싼 것."""

    def __init__(self, writer: DurableWriter, call_revision_no: Callable[[], int]) -> None:
        self._writer = writer
        self._call_revision_no = call_revision_no

    def __getattr__(self, name: str) -> Any:
        return getattr(self._writer, name)

    def submit(self, op: DurableOp[_T]) -> "Future[_T]":
        return self._writer.submit(_BoundOp(op, self._call_revision_no()))


class _BoundOp:
    """폼 하나와 그 호출의 판 번호."""

    def __init__(self, op: DurableOp[Any], revision_no: int) -> None:
        self._op = op
        self._revision_no = revision_no

    def is_mutation(self) -> bool:
        return self._op.is_mutation()

    def apply(self, ctx: DurableContext) -> Any:
        body = BodyContext.of(ctx)
        standing = body.follow_definition()
        if self._op.is_mutation() and standing != self._revision_no:
            logger.warning(
                "%s not applied — the call was judged by stage definition revision %d and the store now stands at %d",
                type(self._op).__name__, self._revision_no, standing,
            )
            raise DefinitionMoved(self._revision_no, standing)
        return self._op.apply(ctx)


__all__ = ["DefinitionBoundWriter", "DefinitionMoved"]
