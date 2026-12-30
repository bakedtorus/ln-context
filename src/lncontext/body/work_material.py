"""일의 계산 재료 읽기 — 한 읽기 트랜잭션의 스냅샷.

:mod:`~lncontext.body.work_computation` 은 조회를 하지 않는 순수 함수라, 재료를 이
모듈이 모은다: 파생 상태 표의 행 전량(현행 node와 그 상태·살아 있는 후계), 현재 부모
전량, 층 태그 전량, 원장 넷의 행 전량. **부르는 쪽이 한 읽기 트랜잭션 안에서 부른다** —
그래야 상태 표와 원장이 같은 시점의 것이다. 상태 표가 사건에 뒤졌는지의 대조(워터마크)는
읽기 게이트의 몫이고 이 모듈은 받은 표를 그대로 읽는다.

층 어휘는 프로세스 정의가 정본이다: 덮임 신고가 덮는 층은 작업 축 가운데 다음 층도 작업
축인 층(concept·structure·behaviour·implementation)이고, reflection 자식이 덮는 리뷰 층
(integration)과 트리 닫힘이 덮는 종단 층(reflection)은 :class:`~lncontext.body.stage_work.
StageWork` 가 답하며, 세대 층은 정의가 답한다.
"""

from __future__ import annotations

import logging
from typing import Dict, Mapping, Optional, Tuple

from lncontext.body.edge_store import EdgeStore
from lncontext.body.item_store import ItemStore
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.reflection_closure import work_stage_tags
from lncontext.body.stage_work import StageWork
from lncontext.body.tree_state_reading import TreeStateReading
from lncontext.body.work_computation import WorkMaterial, WorkNode
from lncontext.body.work_ledger_store import WorkLedgerStore

logger = logging.getLogger(__name__)


def coverable_stage_tags(process: ProcessDefinition) -> Tuple[str, ...]:
    """아래 층이 덮을 수 있는 층들(사슬 순서) — 다음 층에 작업 축 층이 있는 작업 축 층."""
    work = work_stage_tags(process)
    return tuple(
        tag
        for tag in work
        if any(after in work for after in process.allowed_from(tag))
    )


def read_work_material(
    process: ProcessDefinition,
    items: ItemStore,
    edges: EdgeStore,
    tree_state: TreeStateReading,
    ledgers: WorkLedgerStore,
    relevances: Optional[Mapping[int, Tuple[str, Optional[int]]]] = None,
) -> WorkMaterial:
    """재료 전량을 읽는다 — 상태 표에 행이 있는 node가 곧 현행 node다.

    *relevances* 는 예약 장부의 결정 관련도 답이다 — 차례와 행이 읽고, 안 주면 비어 있다.
    """
    parents = edges.current_parents()
    stages = items.latest_stage_tags()
    nodes: Dict[int, WorkNode] = {}
    for row in tree_state.each():
        nodes[row.item_no] = WorkNode(
            node_no=row.item_no,
            parent_no=parents.get(row.item_no),
            stage_tag=stages.get(row.item_no),
            state=row.state,
            successor_no=row.successor_no,
        )
    work = StageWork(process)
    material = WorkMaterial(
        nodes=nodes,
        ledgers=ledgers.rows(),
        coverable_stage_tags=coverable_stage_tags(process),
        generation_stage_tags=process.generation_tags(),
        review_stage_tags=work.before_terminal_stages(),
        terminal_stage_tags=work.terminal_stages(),
        relevances=dict(relevances or {}),
    )
    logger.debug(
        "work material — %d nodes · %d coverage claims · %d dispositions · "
        "%d priority events · %d deferral events",
        len(nodes),
        len(material.ledgers.coverage_claims),
        len(material.ledgers.dispositions),
        len(material.ledgers.priorities),
        len(material.ledgers.deferrals),
    )
    return material
