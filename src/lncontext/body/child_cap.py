"""같은 stage 자식 수의 상한 판정.

잘 만들어진 node라면 같은 stage의 자식이 많을 리가 없다. 그래서 작업 축 node 아래
같은 stage 자식은 여덟까지이고, 상한에 닿은 부모 아래에는 새 자식이 서지 못한다.
상한에 닿은 부모의 자식 하나를 제자리에서 고쳐 쓰는 길은 밝힌 대체(replaces_no)이고,
자식들이 부모를 덮지 못해 더 써야 한다면 부모가 과다한 것이라 부모를 먼저 둘로 가른다
(split_node_by_chunks) — 거절이 그 문을 next_tool로 가리킨다. 차이를
다루는 형제를 옆에 세우는 옛 안내는 부모의 문면을 그대로 두므로 이 길이 그것을
대신한다. 세대는 형제로 나눌 수 없으므로, 세대 아래 concept은 이미 선 concept 아래로 묶는다.

예외 stage(결론 stage·창고 stage·세대 stage)의 자식은 판정하지 않는다 — 리뷰의 발견을
막으면 문제가 기록되지 못하고, 창고는 본디 평평하게 쌓는 자리다.

모듈 경계: 판정 함수 하나와 예외 stage 를 정의에서 고르는 함수 하나가 명시 인자만 받고 저장소를
읽지 않는다. 재료를 읽어 넘기는 일은 :meth:`~lncontext.body.write_checks.WriteChecks.child_cap_refusal`
이 지고, 초안·확정·이동의 검증과 복구 병합의 적용이 그 한 자리를 부른다. 병합 검토의 미리 보기는
대상 스냅숏의 수로 같은 두 함수를 부른다. 이 모듈은 카탈로그, 거절 값객체, 정의의
stage 계산만 import 한다(write_checks가 이 모듈을 부르므로 그쪽을 import하지 않는다).
"""

from __future__ import annotations

import logging
from typing import Collection, FrozenSet, Optional, Sequence

from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.refusal import Refusal
from lncontext.body.stage_work import StageWork
from lncontext.interface_text import (
    REASON_CHILDREN_AT_CAP,
    TOOL_SPLIT_NODE_BY_CHUNKS,
)

logger = logging.getLogger(__name__)

# 같은 stage 자식의 상한 — 대면 적정량에서 여유를 두고 추산한 값.
SAME_STAGE_CHILDREN_MAX = 8


def cap_exempt_stages(process: ProcessDefinition) -> FrozenSet[str]:
    """상한을 보지 않는 stage — 결론 stage, 창고 stage, 세대 stage (모듈 도크)."""
    work = StageWork(process)
    return frozenset({
        *work.conclusion_stages(),
        *(tag for tag in process.chain_order() if work.is_storehouse_stage(tag)),
        *process.generation_tags(),
    })


def child_cap_refusal(
    *,
    stage_tag: str,
    parent_no: int,
    parent_stage_tag: str,
    grandparent_no: Optional[int],
    same_stage_child_nos: Sequence[int],
    generation_concept_nos: Sequence[int],
    exempt_stage_tags: Collection[str],
    generation_stage_tags: Collection[str],
    argument_name: str,
) -> Optional[Refusal]:
    """상한에 닿았으면 거절 하나, 아니면 ``None``.

    *same_stage_child_nos* 는 부모 아래 검색 가능 현행 자식 가운데 *stage_tag* 인 것들이다
    (옮기는 node 자신은 부르는 쪽이 이미 뺐다). *generation_concept_nos* 는 부모가 세대일
    때 그 아래 현행 concept 번호들이다.
    """
    if stage_tag in exempt_stage_tags:
        return None
    if len(same_stage_child_nos) < SAME_STAGE_CHILDREN_MAX:
        return None
    count = len(same_stage_child_nos)
    if parent_stage_tag in generation_stage_tags or grandparent_no is None:
        logger.info(
            "child cap — generation %d already holds %d %r children; the new one "
            "goes under one of its concepts",
            parent_no,
            count,
            stage_tag,
        )
        return Refusal(
            case="children_at_cap_generation",
            values={
                "argument_name": argument_name,
                "reason_tag": REASON_CHILDREN_AT_CAP,
                "node_no": parent_no,
                "actual": count,
                "expected": {
                    "max": SAME_STAGE_CHILDREN_MAX,
                    "parent_nos": list(generation_concept_nos),
                },
            },
        )
    logger.info(
        "child cap — node %d already holds %d %r children; rewrite one in place "
        "(replaces_no) or split node %d first (%s)",
        parent_no,
        count,
        stage_tag,
        parent_no,
        TOOL_SPLIT_NODE_BY_CHUNKS,
    )
    # 형제 자리(requirements)는 싣지 않는다 — 과다한 부모는 옆에 형제를
    # 세우는 것이 아니라 가르는 것이고, 그 문이 next_tool이다.
    return Refusal(
        case="children_at_cap",
        values={
            "argument_name": argument_name,
            "reason_tag": REASON_CHILDREN_AT_CAP,
            "node_no": parent_no,
            "child_nos": list(same_stage_child_nos),
            "next_tool": TOOL_SPLIT_NODE_BY_CHUNKS,
        },
    )


__all__ = ["SAME_STAGE_CHILDREN_MAX", "cap_exempt_stages", "child_cap_refusal"]
