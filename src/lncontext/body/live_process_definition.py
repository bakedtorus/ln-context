"""LiveProcessDefinition — 연결 하나가 쥔 정의표의 손잡이.

한 연결(:class:`~lncontext.body.body_context.BodyContext`)의 부품은 정의표를 값으로 잡지 않고 이 손잡이 하나를 본다.
손잡이가 다른 판으로 옮겨 앉는 것은 호출의 첫머리(읽기 연결)와 쓰기 폼의 첫머리(라이터 연결)뿐이라, 한 호출은 한
판으로 판정하고 답한다. 조회는 :class:`~lncontext.body.process_definition.ProcessDefinition` 그대로이고 저장소를
모른다 — 어느 판으로 옮길지는 그것을 쥔 쪽이 정한다.
"""

from __future__ import annotations

import logging

from lncontext.body.process_definition import ProcessDefinition

logger = logging.getLogger(__name__)


class LiveProcessDefinition(ProcessDefinition):
    """지금 판의 표로 옮겨 앉는 정의표."""

    def __init__(self, standing: ProcessDefinition, revision_no: int) -> None:
        self._revision_no = 0
        self.adopt(standing, revision_no)

    def adopt(self, standing: ProcessDefinition, revision_no: int) -> None:
        """*standing* 의 표로 옮겨 앉는다 — 표는 만들어진 뒤 바뀌지 않으므로 나눠 쥐어도 된다."""
        previous = self._revision_no
        self.__dict__.update(standing.__dict__)
        self._revision_no = revision_no
        if previous and previous != revision_no:
            logger.info("stage definition — this connection moved from revision %d to %d", previous, revision_no)

    def revision_no(self) -> int:
        """지금 옮겨 앉은 판의 번호."""
        return self._revision_no


__all__ = ["LiveProcessDefinition"]
