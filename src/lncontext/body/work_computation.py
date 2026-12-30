"""일의 계산 — 덮임·대기·끝남·막힘·우선순위·차례.

판단 원장 넷(:mod:`~lncontext.body.work_ledger_store`)은 «무엇을 신고했나»만 싣고, 지금
값은 여기서 요청마다 계산한다. **조회를 하지 않는 순수 함수**다 — 재료(파생 상태 행·
현재 부모·층 태그·원장 넷의 행)는 부르는 쪽이 한 읽기 트랜잭션에서 읽어
:class:`WorkMaterial` 로 넘긴다(:mod:`~lncontext.body.work_material`). 그래서 같은
재료에는 언제나 같은 답이고, 시험은 저장소 없이 재료만 지어 이 규칙을 건다.

규칙:

- **후계 따라가기** — 대체된 node를 가리키는 신고·먼저 할 것은 그 살아 있는 후계에 걸린
  것으로 읽는다. 대체된 자식이 남긴 신고는 그 후계가 남긴 것으로 친다.
- **덮임** — P의 현행 자식이 남긴 신고 가운데 seq가 가장 큰 것이 P의 덮임이다(full ⊥
  partial). 신고가 없으면 덮이지 않았다.
- **대기** — 걷는 세대(기본은 활성 세대, 곧 이어받히지 않은 generation) 아래의 작업 축
  node 가운데 물러나지 않았고, 처분되지 않았고, 처분된 조상이 없고, 덮이지 않은 것이다.
  덮임은 층으로 셋이다: 신고 층(concept·structure·behaviour·implementation)은
  덮임 신고가, 리뷰 층(integration)은 현행 reflection 자식이, 종단 층(reflection)은 트리
  닫힘(verdict·후속 인수)이 덮는다. partial로 덮인 P는 대기가 아니고 남은 형제들은 각자
  같은 판정을 받는다.
- **끝남** — 둘이다. 먼저 할 것을 푸는 끝남(:meth:`WorkState.is_done`)은 B와
  그 후손에 신고 층의 대기가 없다는 것이다 — 리뷰 대기와 재설계 대기는 막힘을 붙잡지
  않는다. 처분된 B는 끝났다. 정리 조건의 «대기 남음»(:meth:`WorkState.has_waiting_under`)
  은 어느 층이든 B와 그 후손에 대기가 있다는 것이다.
- **막힘** — W의 막는 것은 W와 그 조상에 걸린 add 간선 가운데 remove되지 않은 것들의
  first이고, 그 가운데 끝나지 않은 것이 하나라도 있으면 W는 막혔다.
- **우선순위** — W 자신이나 가장 가까운 조상의 마지막 우선순위 사건, 없으면 normal.
- **차례** — 막히지 않은 대기 node를 (우선순위 now·normal·later, 그 node가 막는 것인
  신고 층 대기 node 수의 내림, 번호의 오름)으로 정렬한다. 다음 대상은 우선순위 바로 뒤에 방금
  덮인 node와의 트리 거리(가장 가까운 공통 조상까지의 단계 합)의 오름을 넣는다.

★**신고가 사실과 맞는지는 판정하지 않는다** — 그것은 리뷰어의 몫이다.

모듈 경계: 이 모듈은 원장 창구의 값 꼴만 import 하고 저장소·Projection을 모른다. 재료를
읽는 쪽(:mod:`~lncontext.body.work_material`)과 쓰기 검증(:mod:`~lncontext.body.
work_ledger_validation`)이 이 모듈을 부른다 — 의존은 그 둘 → 이 모듈 한 방향이다.
"""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass, field
from typing import (
    Dict,
    FrozenSet,
    Iterable,
    List,
    Mapping,
    Optional,
    Sequence,
    Set,
    Tuple,
)

from lncontext.body.work_ledger_store import (
    CoverageClaim,
    DeferralEvent,
    WorkLedgerRows,
)
from lncontext.interface_text import (
    DEFERRAL_ADD,
    PRIORITY_NORMAL,
    DECISION_RELEVANCE_OUTSIDE,
    DECISION_RELEVANCE_UNMET,
    DECISION_RELEVANCE_WITHIN,
    PRIORITY_TOKENS,
    STATE_OPEN,
    STATE_SUPERSEDED,
    WORK_DISPOSITION_TAKEOVER,
)

logger = logging.getLogger(__name__)

# 우선순위의 정렬 자리 — 어휘의 순서가 곧 차례다(now → normal → later).
_PRIORITY_RANK: Mapping[str, int] = {
    tag: rank for rank, tag in enumerate(PRIORITY_TOKENS)
}
# 결정 관련도의 정렬 자리 — 우선순위 바로 뒤, 네 자리다: decision_unmet, within_decision, 답이
# 없는 node(옛 reflection·다른 층), outside_decision. 답 없는 옛 문제는 결정 범위 안이라고 답한 문제 뒤, +α 앞에 선다.
_RELEVANCE_ABSENT_RANK = 2
_RELEVANCE_RANK: Mapping[Optional[str], int] = {
    DECISION_RELEVANCE_UNMET: 0, DECISION_RELEVANCE_WITHIN: 1, None: _RELEVANCE_ABSENT_RANK,
    DECISION_RELEVANCE_OUTSIDE: 3,
}


@dataclass(frozen=True)
class WorkNode:
    """재료 한 줄 — 현행 node 하나의 자리(현재 부모·층·파생 상태·살아 있는 후계)."""

    node_no: int
    parent_no: Optional[int]
    stage_tag: Optional[str]
    state: str
    successor_no: Optional[int] = None


@dataclass(frozen=True)
class WorkMaterial:
    """계산의 재료 전량 — 부르는 쪽이 한 읽기 트랜잭션에서 읽는다.

    *nodes* 는 현행 node 전량(파생 상태 표의 행이 있는 것)이다. 층은 넷이다
    — *coverable_stage_tags* 는 덮임 신고가 덮는 층, *review_stage_tags* 는 reflection
    자식이 덮는 층(integration), *terminal_stage_tags* 는 트리 닫힘이 덮는 층(reflection),
    *generation_stage_tags* 는 세대 층이다. 층 어휘의 정본은 프로세스 정의라 낱말을 여기
    박지 않는다.
    """

    nodes: Mapping[int, WorkNode]
    ledgers: WorkLedgerRows
    coverable_stage_tags: Tuple[str, ...]
    generation_stage_tags: Tuple[str, ...]
    review_stage_tags: Tuple[str, ...] = ()
    terminal_stage_tags: Tuple[str, ...] = ()
    # 열린 reflection 마다 리뷰어가 답한 결정 관련도 — 번호 → (값, 결정 번호). 차례에만 든다.
    relevances: Mapping[int, Tuple[str, Optional[int]]] = field(default_factory=dict)


@dataclass(frozen=True)
class Coverage:
    """P 하나의 덮임 — 그 신고를 남긴 살아 있는 자식과 범위·남은 형제."""

    covered_no: int
    claimant_no: int
    scope_tag: str
    remaining_nos: Tuple[int, ...]
    seq: int


@dataclass(frozen=True)
class WorkState:
    """한 재료에서 계산한 일의 상태 — 조회 메서드도 모두 순수하다."""

    material: WorkMaterial
    scope_generation_nos: FrozenSet[int]
    coverage: Mapping[int, Coverage]
    disposed_nos: FrozenSet[int]
    waiting_nos: FrozenSet[int]
    # 대기 node(어느 층이든)를 자기나 후손에 둔 node — 정리 조건의 «대기 남음»이다.
    unfinished_nos: FrozenSet[int]
    deferral_edges: FrozenSet[Tuple[int, int]]
    _children: Mapping[int, Tuple[int, ...]] = field(repr=False)
    # 신고 층의 대기를 자기나 후손에 둔 node — 먼저 할 것의 «끝나지 않음»이다.
    _build_unfinished: FrozenSet[int] = field(repr=False)
    # reflection이 덮은 node → 덮은 node(경로 아래 가장 작은 reflection · 닫힌 reflection 자신).
    review_covers: Mapping[int, int] = field(repr=False)
    # 계산 때 한 번 모은 조회표 — 차례가 node마다 원장을 다시 훑지 않게 한다.
    _firsts_by_waiting: Mapping[int, FrozenSet[int]] = field(repr=False)
    _latest_priority: Mapping[int, str] = field(repr=False)
    _unblocked_counts: Mapping[int, int] = field(repr=False)
    # node 마다 자신과 아래의 현행 열린 outside_decision reflection 의 수 — 0인 node 는 없다.
    _outside_open_counts: Mapping[int, int] = field(repr=False)

    # ------------------------------------------------------------ 판정

    def is_waiting(self, node_no: int) -> bool:
        return node_no in self.waiting_nos

    def is_done(self, node_no: int) -> bool:
        """처분됐거나, 자기와 후손에 신고 층의 대기가 없다 — 먼저 할 것을 푸는 끝남."""
        live = live_no(node_no, self.material.nodes)
        if live in self.disposed_nos:
            return True
        return live not in self._build_unfinished

    def has_waiting_under(self, node_no: int) -> bool:
        """자기나 후손에 어느 층이든 대기가 남았다 — 정리 조건."""
        return live_no(node_no, self.material.nodes) in self.unfinished_nos

    def blockers_of(self, node_no: int) -> Tuple[int, ...]:
        """W와 그 조상에 걸린 add 간선의 first들(번호순·중복 접음)."""
        return _blockers(
            live_no(node_no, self.material.nodes),
            self.material.nodes,
            self._firsts_by_waiting,
        )

    def open_blockers_of(self, node_no: int) -> Tuple[int, ...]:
        """막는 것 가운데 아직 끝나지 않은 것들 — 비면 W는 할 수 있다."""
        return tuple(one for one in self.blockers_of(node_no) if not self.is_done(one))

    def is_blocked(self, node_no: int) -> bool:
        return bool(self.open_blockers_of(node_no))

    def priority_of(self, node_no: int) -> str:
        """W 자신이나 가장 가까운 조상의 마지막 우선순위, 없으면 normal."""
        for one in ancestors_or_self(node_no, self.material.nodes):
            if one in self._latest_priority:
                return self._latest_priority[one]
        return PRIORITY_NORMAL

    def relevance_of(self, node_no: int) -> Optional[Tuple[str, Optional[int]]]:
        """리뷰어가 그 node 에 답한 결정 관련도 — 없으면 ``None``."""
        return self.material.relevances.get(live_no(node_no, self.material.nodes))

    def _relevance_rank(self, node_no: int) -> int:
        found = self.relevance_of(node_no)
        return _RELEVANCE_RANK.get(None if found is None else found[0], _RELEVANCE_ABSENT_RANK)

    def outside_open_count_of(self, node_no: int) -> int:
        """그 node 와 그 아래의 현행 열린 outside_decision reflection 의 수."""
        return self._outside_open_counts.get(live_no(node_no, self.material.nodes), 0)

    def unblocked_count_of(self, node_no: int) -> int:
        """그 node가 막는 것인 대기 node의 수 — 끝나면 풀리는 일의 수."""
        return self._unblocked_counts.get(live_no(node_no, self.material.nodes), 0)

    def waiting_under(self, node_no: int) -> Tuple[int, ...]:
        """그 node와 그 후손 가운데 대기 중인 것(번호순)."""
        found: List[int] = []
        stack = [live_no(node_no, self.material.nodes)]
        while stack:
            one = stack.pop()
            if one in self.waiting_nos:
                found.append(one)
            stack.extend(self._children.get(one, ()))
        return tuple(sorted(found))

    # ------------------------------------------------------------ 차례

    def order(self) -> Tuple[int, ...]:
        """막히지 않은 대기 node의 차례(우선순위·풀어 주는 수의 내림·번호)."""
        return tuple(
            sorted(
                self._ready(),
                key=lambda one: (
                    _PRIORITY_RANK[self.priority_of(one)],
                    self._relevance_rank(one),
                    -self.unblocked_count_of(one),
                    one,
                ),
            )
        )

    def next_targets(self, covered_no: int) -> Tuple[int, ...]:
        """방금 덮인 *covered_no* 뒤의 다음 대상 — 우선순위 바로 뒤에 트리 거리."""
        nodes = self.material.nodes
        origin = live_no(covered_no, nodes)
        return tuple(
            sorted(
                self._ready(),
                key=lambda one: (
                    _PRIORITY_RANK[self.priority_of(one)],
                    self._relevance_rank(one),
                    tree_distance(origin, one, nodes),
                    -self.unblocked_count_of(one),
                    one,
                ),
            )
        )

    def _ready(self) -> Tuple[int, ...]:
        return tuple(one for one in self.waiting_nos if not self.is_blocked(one))


# ================================================================ 계산


def compute_work_state(
    material: WorkMaterial,
    scope_generation_nos: Optional[Iterable[int]] = None,
) -> WorkState:
    """재료 하나에서 일의 상태 전량을 계산한다.

    *scope_generation_nos* 가 없으면 활성 세대(이어받히지 않은 generation)를 걷는다.
    legacy 세대를 주면 그 세대를 같은 꼴로 걷는다.
    """
    nodes = material.nodes
    children = _children_of(nodes)
    # generation의 이어받기는 그 세대를 legacy로 만들 뿐 그 아래를 처분하지 않는다
    # 처분된 node는 세대 층이 아닌 node의 처분만이다.
    disposed = frozenset(
        event.node_no
        for event in material.ledgers.dispositions
        if event.node_no in nodes
        and nodes[event.node_no].stage_tag not in material.generation_stage_tags
    )
    scope = (
        frozenset(active_generation_nos(material))
        if scope_generation_nos is None
        else frozenset(scope_generation_nos)
    )
    coverage = coverage_by_node(material)
    covers = review_covers(material)
    waiting: Set[int] = set()
    for node in nodes.values():
        tag = node.stage_tag
        if tag in material.coverable_stage_tags:
            # 신고 층은 덮임 신고나 그 경로 아래 reflection이 덮는다.
            covered = node.node_no in coverage or node.node_no in covers
        elif tag in material.review_stage_tags or tag in material.terminal_stage_tags:
            covered = node.node_no in covers
        else:
            continue
        if node.state == STATE_SUPERSEDED or covered:
            continue
        chain = ancestors_or_self(node.node_no, nodes)
        if any(one in disposed for one in chain):
            continue
        if generation_of(node.node_no, nodes, material.generation_stage_tags) not in scope:
            continue
        waiting.add(node.node_no)
    build_waiting = {
        one for one in waiting if nodes[one].stage_tag in material.coverable_stage_tags
    }
    unfinished = _ancestors_of_all(waiting, nodes)
    build_unfinished = _ancestors_of_all(build_waiting, nodes)
    edges = active_deferral_edges(material.ledgers.deferrals, nodes)
    firsts_by_waiting: Dict[int, Set[int]] = {}
    for waiting_no, first_no in edges:
        firsts_by_waiting.setdefault(waiting_no, set()).add(first_no)
    frozen_firsts = {
        waiting_no: frozenset(found) for waiting_no, found in firsts_by_waiting.items()
    }
    unblocked: Dict[int, int] = {}
    for one in build_waiting:
        for first_no in _blockers(one, nodes, frozen_firsts):
            unblocked[first_no] = unblocked.get(first_no, 0) + 1
    latest_priority: Dict[int, str] = {}
    for event in material.ledgers.priorities:
        latest_priority[event.node_no] = event.priority_tag
    state = WorkState(
        material=material,
        scope_generation_nos=scope,
        coverage=coverage,
        disposed_nos=disposed,
        waiting_nos=frozenset(waiting),
        unfinished_nos=frozenset(unfinished),
        deferral_edges=edges,
        _children=children,
        _build_unfinished=frozenset(build_unfinished),
        review_covers=covers,
        _firsts_by_waiting=frozen_firsts,
        _latest_priority=latest_priority,
        _unblocked_counts=unblocked,
        _outside_open_counts=_outside_open_counts(material),
    )
    logger.debug(
        "work state — scope generations %s · %d waiting · %d covered · "
        "%d disposed · %d deferral edges",
        sorted(scope),
        len(waiting),
        len(coverage),
        len(disposed),
        len(edges),
    )
    return state


def coverage_by_node(material: WorkMaterial) -> Dict[int, Coverage]:
    """P마다의 덮임 — 현행 자식이 남긴 신고 가운데 seq가 가장 큰 것(후계를 따라간다)."""
    nodes = material.nodes
    found: Dict[int, Coverage] = {}
    for claim in material.ledgers.coverage_claims:
        resolved = _resolved_claim(claim, nodes)
        if resolved is None:
            continue
        held = found.get(resolved.covered_no)
        if held is None or held.seq < resolved.seq:
            found[resolved.covered_no] = resolved
    return found


def review_covers(material: WorkMaterial) -> Dict[int, int]:
    """reflection이 덮는 node — node → 그것을 덮은 node.

    reflection은 verdict가 있든 없든 그것이 선 사슬을 덮는다. 리뷰 층
    (integration)은 현행 종단 층(reflection) 자식이 하나라도 있으면 덮였고, 그 integration의
    부모 축을 따라 세대 바로 아래까지 올라가는 신고 층 node도 함께 덮였다 — 덮은 것은 그
    경로를 덮는 가장 작은 번호의 reflection이다. 종단 층은 트리에서 닫혔으면(verdict·후속
    인수) 덮였고 덮은 것은 그 자신이다. 열린 reflection은 위를 덮되 자신은 대기다.
    """
    nodes = material.nodes
    found: Dict[int, int] = {}

    def cover(node_no: int, by_no: int) -> None:
        held = found.get(node_no)
        if held is None or by_no < held:
            found[node_no] = by_no

    for node in nodes.values():
        if node.state == STATE_SUPERSEDED:
            continue
        if node.stage_tag in material.terminal_stage_tags:
            if node.state != STATE_OPEN:
                found[node.node_no] = node.node_no
            parent = nodes.get(node.parent_no) if node.parent_no is not None else None
            if parent is not None and parent.stage_tag in material.review_stage_tags:
                cover(parent.node_no, node.node_no)
                upper = nodes.get(parent.parent_no) if parent.parent_no is not None else None
                while upper is not None and upper.stage_tag in material.coverable_stage_tags:
                    cover(upper.node_no, node.node_no)
                    upper = nodes.get(upper.parent_no) if upper.parent_no is not None else None
    return found


def active_generation_nos(material: WorkMaterial) -> Tuple[int, ...]:
    """이어받히지 않은 generation들(번호순) — takeover 처분이 선 generation은 legacy다."""
    taken_over = {
        event.node_no
        for event in material.ledgers.dispositions
        if event.disposition_tag == WORK_DISPOSITION_TAKEOVER
    }
    return tuple(
        sorted(
            node.node_no
            for node in material.nodes.values()
            if node.stage_tag in material.generation_stage_tags
            and node.state != STATE_SUPERSEDED
            and node.node_no not in taken_over
        )
    )


def active_deferral_edges(
    events: Sequence[DeferralEvent], nodes: Mapping[int, WorkNode]
) -> FrozenSet[Tuple[int, int]]:
    """걸려 있는 (waiting, first) 쌍 — 쌍마다 마지막 사건이 add인 것(후계를 따라간다)."""
    last: Dict[Tuple[int, int], str] = {}
    for event in events:
        pair = (live_no(event.waiting_no, nodes), live_no(event.first_no, nodes))
        last[pair] = event.action_tag
    return frozenset(pair for pair, action in last.items() if action == DEFERRAL_ADD)


def deferral_cycle_path(
    edges: Iterable[Tuple[int, int]],
    waiting_no: int,
    first_no: int,
    nodes: Mapping[int, WorkNode],
) -> Optional[Tuple[int, ...]]:
    """waiting → first를 더하면 서는 순환의 길 — 트리 축을 지나는 길까지.

    간선 (w, b) 하나는 w의 subtree가 b의 subtree가 끝나기를 기다린다는 뜻이고, 두
    subtree는 뿌리가 서로 «이어질» 때(조상·같음·후손) 겹친다. 그래서 b가
    waiting과 이어지면 곧 순환이고, 아니면 b에서 너비 우선으로 «지금 first와 이어진
    waiting을 가진 걸린 간선»을 건너가다 그 first가 waiting과 이어지면 순환이다.

    길은 first부터 지나온 차례로 (각 간선의 waiting, first)를 적고 waiting으로 끝내되,
    바로 앞과 같은 번호는 한 번만 적는다 — 간선끼리의 길은 ``(first, …, waiting)`` 이고
    자기 자신이면 ``(waiting,)`` 이다. 길이 없으면 ``None`` 이다.
    """
    waiting = live_no(waiting_no, nodes)
    first = live_no(first_no, nodes)
    if is_joined(first, waiting, nodes):
        return _compact((first, waiting))
    ordered = sorted(set(edges))
    came_from: Dict[int, Tuple[int, int]] = {}
    queue = deque([first])
    seen = {first}
    while queue:
        reached = queue.popleft()
        for edge_waiting, edge_first in ordered:
            if edge_first in seen or not is_joined(reached, edge_waiting, nodes):
                continue
            came_from[edge_first] = (reached, edge_waiting)
            if is_joined(edge_first, waiting, nodes):
                steps: List[Tuple[int, int]] = []
                cursor = edge_first
                while cursor != first:
                    previous, via = came_from[cursor]
                    steps.append((via, cursor))
                    cursor = previous
                path = [first]
                for via, after in reversed(steps):
                    path.extend((via, after))
                path.append(waiting)
                return _compact(path)
            seen.add(edge_first)
            queue.append(edge_first)
    return None


def is_joined(first: int, second: int, nodes: Mapping[int, WorkNode]) -> bool:
    """두 node의 subtree가 겹치는가 — 한쪽이 다른 쪽의 조상이거나 같다."""
    return first in ancestors_or_self(second, nodes) or second in ancestors_or_self(
        first, nodes
    )


# ================================================================ 트리


def live_no(node_no: int, nodes: Mapping[int, WorkNode]) -> int:
    """대체 사슬을 따라 살아 있는 끝으로 — 후계가 재료에 없으면 그 자리에서 멈춘다."""
    seen: Set[int] = set()
    cursor = node_no
    while True:
        node = nodes.get(cursor)
        if node is None or node.successor_no is None or node.successor_no not in nodes:
            return cursor
        if cursor in seen:
            logger.error(
                "structural violation — the successor chain of node %d comes "
                "back to itself; stopping at %d",
                node_no,
                cursor,
            )
            return cursor
        seen.add(cursor)
        cursor = node.successor_no


def ancestors_or_self(node_no: int, nodes: Mapping[int, WorkNode]) -> Tuple[int, ...]:
    """자기부터 루트 쪽으로 현재 부모 축(순환은 끊고 오류 줄)."""
    chain: List[int] = []
    seen: Set[int] = set()
    cursor: Optional[int] = node_no
    while cursor is not None and cursor not in seen:
        seen.add(cursor)
        chain.append(cursor)
        node = nodes.get(cursor)
        cursor = None if node is None else node.parent_no
    if cursor is not None:
        logger.error(
            "structural violation — the ancestor chain of node %d comes back "
            "to itself at %d",
            node_no,
            cursor,
        )
    return tuple(chain)


def generation_of(
    node_no: int,
    nodes: Mapping[int, WorkNode],
    generation_stage_tags: Sequence[str],
) -> Optional[int]:
    """현재 부모 축을 올라 처음 만나는 generation — 없으면 ``None``."""
    for one in ancestors_or_self(node_no, nodes):
        node = nodes.get(one)
        if node is not None and node.stage_tag in generation_stage_tags:
            return one
    return None


def tree_distance(first: int, second: int, nodes: Mapping[int, WorkNode]) -> int:
    """두 node의 가장 가까운 공통 조상까지의 단계 합 — 공통 조상이 없으면 두 사슬 길이의 합."""
    first_chain = ancestors_or_self(first, nodes)
    depth_in_first = {one: depth for depth, one in enumerate(first_chain)}
    second_chain = ancestors_or_self(second, nodes)
    for depth, one in enumerate(second_chain):
        if one in depth_in_first:
            return depth + depth_in_first[one]
    return len(first_chain) + len(second_chain)


# ================================================================ 내부


def _resolved_claim(
    claim: CoverageClaim, nodes: Mapping[int, WorkNode]
) -> Optional[Coverage]:
    """신고 한 줄을 지금의 트리에 놓는다 — 주체가 덮인 쪽의 현행 자식이 아니면 ``None``."""
    covered = live_no(claim.covered_no, nodes)
    claimant = live_no(claim.claimant_no, nodes)
    node = nodes.get(claimant)
    if covered not in nodes or node is None:
        return None
    if node.state == STATE_SUPERSEDED or node.parent_no != covered:
        logger.debug(
            "coverage claim %d — claimant %d is not now a current child of "
            "%d, so it does not count",
            claim.seq,
            claimant,
            covered,
        )
        return None
    return Coverage(
        covered_no=covered,
        claimant_no=claimant,
        scope_tag=claim.scope_tag,
        remaining_nos=tuple(live_no(one, nodes) for one in claim.remaining_nos),
        seq=claim.seq,
    )


def open_outside_nos(material: WorkMaterial) -> Tuple[int, ...]:
    """현행 열린 outside_decision reflection 들(번호순) — 물러난 것과 닫힌 것은 빠진다."""
    return tuple(sorted(
        node_no
        for node_no, (tag, _) in material.relevances.items()
        if tag == DECISION_RELEVANCE_OUTSIDE
        and node_no in material.nodes
        and material.nodes[node_no].state == STATE_OPEN
        and material.nodes[node_no].stage_tag in material.terminal_stage_tags
    ))


def _outside_open_counts(material: WorkMaterial) -> Dict[int, int]:
    counts: Dict[int, int] = {}
    for node_no in open_outside_nos(material):
        for one in ancestors_or_self(node_no, material.nodes):
            counts[one] = counts.get(one, 0) + 1
    return counts


def _blockers(
    node_no: int,
    nodes: Mapping[int, WorkNode],
    firsts_by_waiting: Mapping[int, FrozenSet[int]],
) -> Tuple[int, ...]:
    found: Set[int] = set()
    for one in ancestors_or_self(node_no, nodes):
        found.update(firsts_by_waiting.get(one, ()))
    return tuple(sorted(found))


def _compact(numbers: Iterable[int]) -> Tuple[int, ...]:
    """바로 앞과 같은 번호를 접는다 — 길의 «이어짐»이 «같음»인 자리."""
    folded: List[int] = []
    for one in numbers:
        if not folded or folded[-1] != one:
            folded.append(one)
    return tuple(folded)


def _ancestors_of_all(found: Iterable[int], nodes: Mapping[int, WorkNode]) -> Set[int]:
    """각 node와 그 조상 전부 — 이미 모은 조상에서 오르기를 멈춘다."""
    gathered: Set[int] = set()
    for one in found:
        for ancestor in ancestors_or_self(one, nodes):
            if ancestor in gathered:
                break
            gathered.add(ancestor)
    return gathered


def _children_of(nodes: Mapping[int, WorkNode]) -> Dict[int, Tuple[int, ...]]:
    gathered: Dict[int, List[int]] = {}
    for node in nodes.values():
        if node.parent_no is not None:
            gathered.setdefault(node.parent_no, []).append(node.node_no)
    return {parent: tuple(sorted(found)) for parent, found in gathered.items()}
