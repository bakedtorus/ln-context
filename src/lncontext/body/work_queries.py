"""일의 조회 — 계산(:mod:`~lncontext.body.work_computation`)을 표면이 싣는 값으로.

표면 셋이 같은 계산을 다른 꼴로 싣는다. 완료 신고 integration의 응답에 다음 대상 행을
싣고, 밀린 일 조회(``get_waiting_work``)에 concept 묶음과 할 수 있는 일 행을 싣고,
``get_nodes``·``get_subtree`` 의 행에 그 node의 일 상태를 싣는다. 이 모듈이 그 값 꼴과
조립을 한 자리에 둔다. 계산은 순수 모듈이 하고, 여기서는 재료를 한 번 읽어 그 답을 행으로
옮기며 요지를 판 열에서 읽어 붙인다.

★**부르는 쪽이 한 트랜잭션 안에서 부른다** — 쓰기 폼 안이면 그 쓰기 트랜잭션, 읽기 문이면
그 읽기 연결이다. 재료와 요지가 같은 시점의 것이어야 한다.

모듈 경계: 계산 모듈·재료 읽기·원장 창구를 부르고, 표면을 모른다. 의존은 표면 → 이 모듈
→ 계산 한 방향이다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Collection, Dict, Iterable, List, Optional, Sequence, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.stage_work import StageWork
from lncontext.body.tree_state_reading import TreeStateReading
from lncontext.body.work_computation import (
    WorkState,
    ancestors_or_self,
    compute_work_state,
    live_no,
    tree_distance,
)
from lncontext.body.work_material import read_work_material
from lncontext.interface_text import (
    COVERAGE_SCOPE_PARTIAL,
    PRIORITY_NORMAL,
    STATE_SUPERSEDED,
    WORK_STATE_BLOCKED,
    WORK_STATE_COVERED,
    WORK_STATE_DISPOSED,
    WORK_STATE_NOT_WORK,
    WORK_STATE_PARTIALLY_COVERED,
    WORK_STATE_WAITING,
)

logger = logging.getLogger(__name__)

# 완료 신고 integration 응답의 다음 대상 행 수.
NEXT_WORK_ROW_MAX = 3


@dataclass(frozen=True)
class NextWorkRow:
    """다음 대상 한 행 — 방금 덮인 node에서의 거리를 함께 싣는다."""

    node_no: int
    summary_text: str
    stage_tag: Optional[str]
    priority_tag: str
    distance_count: int


@dataclass(frozen=True)
class ReadyRow:
    """할 수 있는 일 한 행 — 차례대로."""

    node_no: int
    summary_text: str
    stage_tag: Optional[str]
    priority_tag: str
    ancestor_concept_no: Optional[int]
    blocking_nos: Tuple[int, ...] = ()


@dataclass(frozen=True)
class WaitingGroup:
    """맨 위 concept(세대 바로 아래 concept) 하나의 밀린 일 수."""

    node_no: int
    summary_text: str
    waiting_count: int
    ready_count: int
    blocked_count: int
    oldest_waiting_no: int


@dataclass(frozen=True)
class NodeWorkState:
    """node 하나의 일 상태 — ``get_nodes``·``get_subtree`` 의 행이 싣는다."""

    work_state_tag: str
    priority_tag: str = PRIORITY_NORMAL
    blocking_nos: Tuple[int, ...] = ()
    claimant_no: Optional[int] = None
    scope_tag: Optional[str] = None
    remaining_nos: Tuple[int, ...] = ()
    disposition_tag: Optional[str] = None
    reason_text: Optional[str] = None
    successor_no: Optional[int] = None
    # 리뷰어가 그 열린 reflection 에 답한 결정 관련도와 그 결정 — 없으면 ``None``.
    relevance_tag: Optional[str] = None
    relevance_decision_no: Optional[int] = None
    # 자신과 아래의 열린 outside_decision reflection 의 수.
    outside_open_count: int = 0


def read_work_state(
    body: BodyContext,
    scope_generation_nos: Optional[Iterable[int]] = None,
    reading: Optional[TreeStateReading] = None,
) -> WorkState:
    """재료를 한 번 읽어 계산한다 — 기점이 없으면 활성 세대를 걷는다.

    *reading* 은 읽기 문이 게이트(:class:`~lncontext.body.tree_state_gate.TreeStateGate`)
    로 대조한 상태 원장이다. 쓰기 폼 안에서는 같은 트랜잭션이 막 되세운 표를 그대로
    읽으므로 주지 않는다.
    """
    material = read_work_material(
        body.process_definition(),
        body.items(),
        body.edges(),
        body.tree_state() if reading is None else reading,
        body.work_ledgers(),
        body.reservations().decision_relevances(),
    )
    return compute_work_state(material, scope_generation_nos)


def read_work_state_of_every_generation(
    body: BodyContext, reading: Optional[TreeStateReading] = None
) -> WorkState:
    """모든 세대(활성·legacy)를 걷는 계산 — node 하나의 일 상태가 그 세대와 상관없이 선다.

    ``get_nodes``·``get_subtree`` 의 행은 legacy 세대의 node도 싣는다. 활성 세대만 걸으면
    그 node는 대기가 아니라 «일 아님»으로 읽혀, 아직 덮이지 않은 옛 일이 숨는다.
    """
    material = read_work_material(
        body.process_definition(),
        body.items(),
        body.edges(),
        body.tree_state() if reading is None else reading,
        body.work_ledgers(),
        body.reservations().decision_relevances(),
    )
    generations = tuple(
        node.node_no
        for node in material.nodes.values()
        if node.stage_tag in material.generation_stage_tags
    )
    return compute_work_state(material, generations)


def next_work_rows(
    body: BodyContext,
    state: WorkState,
    covered_no: int,
    limit: int = NEXT_WORK_ROW_MAX,
    owed_stage_tags: Optional[Collection[str]] = None,
) -> Tuple[NextWorkRow, ...]:
    """방금 덮인 *covered_no* 뒤의 다음 대상 앞 *limit* 행.

    *owed_stage_tags* 가 있으면 그 층의 대기만 고른다 — 부른 쪽 역할의 몫.
    """
    origin = live_no(covered_no, state.material.nodes)
    rows = tuple(
        NextWorkRow(
            node_no=one,
            summary_text=_gist(body, one),
            stage_tag=_stage(state, one),
            priority_tag=state.priority_of(one),
            distance_count=tree_distance(origin, one, state.material.nodes),
        )
        for one in _owed(state, state.next_targets(covered_no), owed_stage_tags)[:limit]
    )
    logger.debug(
        "next work after %d — %s", covered_no, [row.node_no for row in rows]
    )
    return rows


def ready_rows(
    body: BodyContext,
    state: WorkState,
    owed_stage_tags: Optional[Collection[str]] = None,
) -> Tuple[ReadyRow, ...]:
    """할 수 있는 일 전량(차례대로) — 예산에 맞춰 자르는 것은 표면의 몫이다.

    *owed_stage_tags* 가 있으면 그 층의 대기만 싣는다.
    """
    concepts = _top_concepts(body, state)
    return tuple(
        ReadyRow(
            node_no=one,
            summary_text=_gist(body, one),
            stage_tag=_stage(state, one),
            priority_tag=state.priority_of(one),
            ancestor_concept_no=concepts.get(one),
        )
        for one in _owed(state, state.order(), owed_stage_tags)
    )


def waiting_groups(
    body: BodyContext,
    state: WorkState,
    owed_stage_tags: Optional[Collection[str]] = None,
    counted_nos: Optional[Collection[int]] = None,
) -> Tuple[WaitingGroup, ...]:
    """맨 위 concept마다 한 줄 — 가장 오래된 대기 번호의 오름차순.

    *owed_stage_tags* 가 있으면 그 층의 대기만 센다. *counted_nos* 가 있으면 그 번호의
    대기만 센다 — 기점과 그 아래의 것이다. 셀 대기가 없는 concept은 줄이 없다.
    """
    concepts = _top_concepts(body, state)
    gathered: Dict[int, List[int]] = {}
    for one in _owed(state, sorted(state.waiting_nos), owed_stage_tags):
        if counted_nos is not None and one not in counted_nos:
            continue
        top = concepts.get(one)
        if top is None:
            logger.error(
                "waiting node %d has no top concept under its generation — it is "
                "left out of the groups",
                one,
            )
            continue
        gathered.setdefault(top, []).append(one)
    groups = []
    for top, members in gathered.items():
        blocked = sum(1 for one in members if state.is_blocked(one))
        groups.append(
            WaitingGroup(
                node_no=top,
                summary_text=_gist(body, top),
                waiting_count=len(members),
                ready_count=len(members) - blocked,
                blocked_count=blocked,
                oldest_waiting_no=min(members),
            )
        )
    return tuple(sorted(groups, key=lambda group: (group.oldest_waiting_no, group.node_no)))


def node_work_state(state: WorkState, node_no: int) -> NodeWorkState:
    """node 하나의 일 상태 — 처분 ⊥ 대기·막힘 ⊥ 덮임·부분 덮임 ⊥ 일 아님."""
    node = state.material.nodes.get(node_no)
    disposition = next(
        (one for one in state.material.ledgers.dispositions if one.node_no == node_no),
        None,
    )
    coverage = state.coverage.get(node_no)
    reviewed_by = state.review_covers.get(node_no)
    relevance = state.relevance_of(node_no)
    if node_no in state.disposed_nos:
        tag = WORK_STATE_DISPOSED
    elif state.is_waiting(node_no):
        tag = WORK_STATE_BLOCKED if state.is_blocked(node_no) else WORK_STATE_WAITING
    elif coverage is not None and node is not None and node.state != STATE_SUPERSEDED:
        tag = (
            WORK_STATE_PARTIALLY_COVERED
            if coverage.scope_tag == COVERAGE_SCOPE_PARTIAL
            else WORK_STATE_COVERED
        )
    elif reviewed_by is not None and node is not None and node.state != STATE_SUPERSEDED:
        # 리뷰 층·종단 층의 덮임 — 신고 사건이 아니라 reflection이 덮는다.
        tag = WORK_STATE_COVERED
    else:
        tag = WORK_STATE_NOT_WORK
    return NodeWorkState(
        work_state_tag=tag,
        priority_tag=state.priority_of(node_no),
        blocking_nos=state.open_blockers_of(node_no) if tag == WORK_STATE_BLOCKED else (),
        claimant_no=reviewed_by if coverage is None else coverage.claimant_no,
        scope_tag=None if coverage is None else coverage.scope_tag,
        remaining_nos=() if coverage is None else coverage.remaining_nos,
        disposition_tag=None if disposition is None else disposition.disposition_tag,
        reason_text=None if disposition is None else disposition.reason_text,
        successor_no=None if disposition is None else disposition.successor_no,
        relevance_tag=None if relevance is None else relevance[0],
        relevance_decision_no=None if relevance is None else relevance[1],
        outside_open_count=state.outside_open_count_of(node_no),
    )


def is_completion_stage(body: BodyContext, stage_tag: Optional[str]) -> bool:
    """그 stage의 덮임 신고가 스스로 끝냈다는 완료 신고인가 — 종단 바로 앞 stage(integration)."""
    return stage_tag in StageWork(body.process_definition()).before_terminal_stages()


# ================================================================ 내부


def _top_concepts(body: BodyContext, state: WorkState) -> Dict[int, int]:
    """node마다 그 세대 바로 아래의 concept — 대기·할 수 있는 node만 셈한다."""
    generations = set(state.material.generation_stage_tags)
    concept_tags = set(body.process_definition().concept_tags())
    found: Dict[int, int] = {}
    for one in state.waiting_nos:
        chain = ancestors_or_self(one, state.material.nodes)
        for index, ancestor in enumerate(chain):
            node = state.material.nodes.get(ancestor)
            if node is None or node.stage_tag not in generations:
                continue
            if index > 0:
                below = state.material.nodes.get(chain[index - 1])
                if below is not None and below.stage_tag in concept_tags:
                    found[one] = chain[index - 1]
            break
    return found


def _owed(
    state: WorkState, found: Sequence[int], owed_stage_tags: Optional[Collection[str]]
) -> Tuple[int, ...]:
    """*found* 가운데 몫인 층의 node만(순서 그대로) — 몫이 없으면 거르지 않는다."""
    if owed_stage_tags is None:
        return tuple(found)
    return tuple(one for one in found if _stage(state, one) in owed_stage_tags)


def _gist(body: BodyContext, node_no: int) -> str:
    current = body.items().current(node_no)
    return "" if current is None else current.gist


def _stage(state: WorkState, node_no: int) -> Optional[str]:
    node = state.material.nodes.get(node_no)
    return None if node is None else node.stage_tag
