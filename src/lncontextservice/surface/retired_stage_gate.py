"""RetiredStageGate — 물러난 stage 로 가는 쓰기의 거절.

초안, 확정, 이동의 문이 역할의 판정보다 먼저 이 자리를 지난다: 물러난 stage 에는 어느 역할도 새로 쓰지 못하므로, 역할을
바꾸라는 거절이 나가면 안 된다. 거절의 expected 는 갈 stage 이고 값은 근거 결정의 번호다. 갈 stage 가 없으면 expected 는
비고 문단이 사람에게 물으라고 말한다.

판정은 정의표(:class:`~lncontext.body.process_definition.ProcessDefinition`)가 지고, 이 모듈은 부모의 stage 를 읽어 거절로 옮기는 seam 이다. 쓰기
트랜잭션은 호출의 정의 판을 대조하므로 여기서 판정한 판이 곧 쓰는 판이다.
"""

from __future__ import annotations

import logging
from typing import List, Optional

from lncontext.body.body_context import BodyContext
from lncontext.body.refusal import Refusal
from lncontext.body.stage_id import StageId
from lncontext.body.write_checks import fix_argument
from lncontext.body.tree_status import OPEN
from lncontext.interface_text import TOOL_CREATE_DRAFT
from lncontextservice.surface.surface_rejection import SurfaceRejection

logger = logging.getLogger(__name__)


class RetiredStageGate:
    """물러난 stage 의 새 쓰기를 막는 문."""

    def __init__(self, read_ctx: BodyContext) -> None:
        self._read = read_ctx

    def require_in_use(
        self, surface: str, stage_tag: str, parent_no: Optional[int], argument_name: str = "stage_name",
    ) -> None:
        """새로 쓸 수 없는 stage 면 :class:`SurfaceRejection` — 아무것도 바뀌지 않는다."""
        process = self._read.process_definition()
        parent_stage = None if parent_no is None else self._read.projection().stage_tag_of(parent_no)
        retirement = process.retirement_of(stage_tag)
        if process.takes_new_writes(stage_tag, parent_stage) and (retirement is None or self._is_open(parent_no)):
            return
        assert retirement is not None
        expected: List[StageId] = [] if retirement.goes_to is None else [StageId(retirement.goes_to)]
        logger.info(
            "%s refused — stage %s is retired by decision %s; what it took goes to %s",
            surface, stage_tag, retirement.decision_no, expected or "(nothing)",
        )
        raise SurfaceRejection(surface, fix_argument(
            "stage_retired", argument_name, expected=expected, actual=stage_tag, decision_no=retirement.decision_no,
        ))

    def _is_open(self, parent_no: Optional[int]) -> bool:
        """닫을 것이 남은 부모인가 — 물러난 닫음은 열린 node 를 닫을 때만 새로 선다."""
        row = None if parent_no is None else self._read.tree_state().row_of(parent_no)
        return row is not None and row.state == OPEN

    def refuse_to_rearrange(self, surface: str, node_no: int) -> None:
        """물러난 stage 의 node 를 옮기거나 물리는 문 — 그 stage 를 쓰는 역할이 없으면 비우는 길을 안내한다.

        그 stage 를 되살리라고 하지 않는다: 아직 사는 문제는 갈 stage 에 다시 적고, 그 node 는 제 닫음으로 닫는다.
        """
        process = self._read.process_definition()
        stage = self._read.projection().stage_tag_of(node_no)
        if stage is None or not process.is_known(stage):
            return
        retirement = process.retirement_of(stage)
        closing = process.closing_tag_of(stage)
        if retirement is None or closing is None or process.roles().writers_of(stage):
            return
        logger.info("%s refused — node %d stands on retired stage %s, which no role writes", surface, node_no, stage)
        raise SurfaceRejection(surface, Refusal(case="retired_node_is_closed", values={
            "tool": TOOL_CREATE_DRAFT,
            "arguments": {"stage_name": closing, "parent_no": node_no},
            "expected": [] if retirement.goes_to is None else [StageId(retirement.goes_to)],
        }))


__all__ = ["RetiredStageGate"]
