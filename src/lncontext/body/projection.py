"""Projection — 파생 상태 계산, 그중 **쓰기 검증의 조회원** 몫.

§1: Projection은 «읽기 전용이 아니라 쓰기 검증의 조회원 겸임»이고, §0은 그
이유를 못박는다 — «지도의 «닫힘»과 쓰기의 «수정 허용»이 **같은 술어·같은
집합**이다». 술어가 두 벌이 되면 «지도엔 닫혀 보이는데 쓰기는 거부»가 난다.

여기 서는 것은 술어 다섯과 그 재료 조회, 그리고 그 술어 **위에 그대로 얹힌**
트리 상태 계산(후위 1패스)이다. 상태 계산이 조회 표면이 아니라 이
파일에 있는 이유가 §0이다 — 지도의 «닫힘»과 쓰기의 «수정 허용»이 같은 한 벌이라
술어와 그 술어의 접기(fold)가 갈라지면 두 표면의 답이 조용히 달라진다.

★**후위 훑기는 이제 파생 상태 표의 «재구축기»다**: 조회 표면
(계층구조·TODO 지도)이 노드마다 부르는 것은 저장된 표이고, 그 표를 통째로 다시
세우는 자리가 :meth:`Projection.tree_survey` 다. 두 길이 **같은 술어**를 쓰는 것은
접기가 한 함수(:func:`~lncontext.body.tree_fold.fold_node`)로 빠져 있기 때문이고,
둘의 결과가 갈리면 그것이 결함이다(설계 마지막 문장).

연결관계도는 위상만 답하는 다른 계산이라 여기 없다(:mod:`~lncontext.body.
graph_view`) — 트리 상태의 술어를 하나도 쓰지 않는다.

★**번호로 구조를 추론하지 않는다**. 조상·후손은 언제나 간선 조회
(:class:`~lncontext.body.edge_store.EdgeStore` 의 재귀 CTE)이고, 번호 비교는
**딱 한 자리** — 덮음의 시간 조건 ``no(K) > no(X)`` — 에서만 쓴다(이 그
정당성을 든다: 조상 집합에 사후 진입하는 노드는 대체 이행이 설치하는 후계뿐이고
후계는 등록 시점의 번호 최댓값이라, 번호 비교가 이행 이력 재생과 동치다).

★**자기 닫힘의 근거는 한 벌의 술어가 답한다**: 매듭(자기
verdict)과 verdict 없는 reflection의 결론 인수 둘이고, 그 판정은 :mod:`~lncontext.
body.reflection_closure` 의 :class:`~lncontext.body.reflection_closure.
ReflectionClosure` 가 진다. 이 파일은 그 답(:meth:`Projection.close_basis_of`)을 접기
에 넘기는 얇은 자리다. 닫힘 계산이 필요 없는 조회(좌표·후계)만 하는 자리는 그
술어 없이 서고, 그런 Projection에 닫힘을 물으면 loud raise 한다 — 조용히 «verdict
만»으로 접으면 지도가 후속 인수를 모르는 채 답하게 된다.

★**커밋하지 않는다** — 조회만 한다. 트랜잭션 경계는 op의 몫이다.
"""

from __future__ import annotations

import logging
from collections import deque
from typing import (
    TYPE_CHECKING,
    Container,
    Deque,
    Dict,
    FrozenSet,
    List,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)

from lncontext.body.edge_store import EdgeStore
from lncontext.body.item_revision import ItemRevision
from lncontext.body.item_store import ItemStore
from lncontext.body.tree_fold import fold_node, is_open_leaf
from lncontext.body.tree_node_state import TreeNodeState
from lncontext.body.tree_status import (
    ANOMALY_CYCLE,
    OPEN,
    TRUNCATED_BY_BUDGET,
    TRUNCATED_BY_DEPTH,
    SUPERSEDED,
)
from lncontext.body.tree_survey import TreeSurvey
from lncontext.interface_text import CLOSE_BASIS_VERDICT

if TYPE_CHECKING:
    from lncontext.body.reflection_closure import ReflectionClosure

logger = logging.getLogger(__name__)


class Projection:
    """술어의 한 벌 — 쓰기 검증과 전선 계산이 함께 쓴다."""

    def __init__(
        self,
        item_store: ItemStore,
        edge_store: EdgeStore,
        closure: "Optional[ReflectionClosure]" = None,
    ) -> None:
        self._items = item_store
        self._edges = edge_store
        # 자기 닫힘의 술어 — 트리 상태를 세우는 자리는 반드시 준다.
        self._closure = closure

    # ------------------------------------------------------- 술어

    def is_knot(self, item_no: int) -> bool:
        """매듭(X) ≡ 현행(X) ∧ head 판의 **처분 칸이 차 있다**.

        처분은 매듭 항목의 ``add`` 판에만 실리고 매듭은 구조적으로
        수정·삭제될 수 없으므로, 매듭의 head는 언제나 그 ``add`` 판이다
        — 그래서 문면을 그대로 계산해도 새는 자리가 없다.
        """
        current = self._items.current(item_no)
        return current is not None and current.disposition is not None

    def close_basis_of(self, item_no: int) -> Optional[str]:
        """자기 닫힘의 근거 — verdict ⊥ followup ⊥ ``None``.

        접기와 쓰기 검증이 같은 이 한 자리를 부른다. 판정은
        :meth:`~lncontext.body.reflection_closure.ReflectionClosure.close_basis_of`
        가 하고, 여기는 넘길 뿐이다.
        """
        return self._require_closure().close_basis_of(item_no)

    def is_set_aside(self, item_no: int) -> bool:
        """부모의 닫힘에서 빠지는 물린 가지인가 — 미룬 것과 결정 밖."""
        return self._require_closure().is_set_aside(item_no)

    def set_aside_reason(self, item_no: int) -> Optional[str]:
        """물린 가지의 까닭(outside ⊥ deferred) — 물린 가지가 아니면 ``None``."""
        return self._require_closure().set_aside_reason(item_no)

    def set_aside_among(self, branches: Sequence[int], state_of: Mapping[int, str]) -> FrozenSet[int]:
        """*branches* 가운데 열려 있고 물린 가지인 것 — 두 접기 자리(순회·표)가 같은 이 한 자리를 부른다."""
        return frozenset(child for child in branches if state_of.get(child) == OPEN and self.is_set_aside(child))

    def is_self_closed(self, item_no: int) -> bool:
        """자기 자신으로 닫혔나 — 매듭이거나 결론이 이어받힌 reflection이다."""
        return self.close_basis_of(item_no) is not None

    def followup_nos_of(self, reflection_no: int) -> Tuple[int, ...]:
        """그 reflection의 결론을 지금 유효하게 이어받은 후속 번호들(번호순)."""
        return self._require_closure().followup_nos_of(reflection_no)

    def reflections_followed_up_by(self, followup_no: int) -> Tuple[int, ...]:
        """그 번호가 결론 인수로 가리키는 reflection들 — 유효성과 무관하게."""
        return self._require_closure().reflections_followed_up_by(followup_no)

    def is_withdrawn(self, item_no: int) -> bool:
        """물러남(X) ≡ ∃Y. 현행(Y) ∧ 병립(Y −대체→ X) — **후계가 실재하는가**.

        저장 칸이 아니라 계산이다 — 표식을 저장하면 재판단을 막는다.
        후계 간선이 있어도 후계 자신이 삭제됐으면 물러남이 아니다(현행(Y) 조건)
        — 그 자리는 다시 비어 있다.
        """
        return self.successor_of(item_no) is not None

    def kept_children_of(self, item_no: int) -> Tuple[int, ...]:
        """물러난 node 아래 남은 **근거 가지**의 뿌리들.

        대체 간선의 ground_knot이 그 node의 자손이면, 자식 가운데 그 근거의 조상이거나
        근거 자신인 것은 이행되지 않고 남아 이행의 기록이 된다. 접기는 그 자식을
        «이행 뒤에 매달린 새 파생»(구조 위반)으로 세지 않는다. 물러나지 않은 node는 빈
        값이다. 근거 사슬은 현재 축으로 읽으므로 한 자식만 잡히는 것이 정상이다.
        """
        edge = self._edges.superseded_by(item_no)
        if edge is None or edge.ground_knot is None:
            return ()
        lineage = {edge.ground_knot, *self._edges.ancestors_current(edge.ground_knot)}
        return tuple(
            child
            for child in self._edges.children_current(item_no)
            if child in lineage
        )

    def has_children_beyond_kept(
        self,
        item_no: int,
        children: Sequence[int],
        successor: Optional[int],
    ) -> bool:
        """접기에 넘길 «실재 자식 여부» — 물러난 node면 근거 가지를 빼고 센다.

        :func:`~lncontext.body.tree_fold.fold_node` 는 물러난 node에 자식이 남아
        있으면 위반을 적는다. 남은 것이 근거 가지뿐이면 위반이 아니다.
        두 접기 자리(후위 훑기와 파생 상태 표)가 이 한 판정을 함께 쓴다.
        """
        if successor is None or not children:
            return bool(children)
        kept = set(self.kept_children_of(item_no))
        return any(child not in kept for child in children)

    def successor_of(self, item_no: int) -> Optional[int]:
        """살아 있는 후계의 번호 — 없으면 ``None`` (물러남 술어의 실물).

        :meth:`is_withdrawn` 이 이 한 자리를 부른다 — «물러났나»와 «누가 그
        자리에 섰나»가 같은 계산에서 나와야 표면이 후계를 빠뜨릴 수 없다.
        **검색에서 빠진 몸체의 도달 문**이라 핀포인트·계층구조·연결관계도가
        전부 이 번호를 싣는다.
        """
        edge = self._edges.superseded_by(item_no)
        if edge is None:
            return None
        if self._items.current(edge.from_no) is None:
            logger.debug(
                "node %d is not superseded — its successor %d is "
                "not current",
                item_no,
                edge.from_no,
            )
            return None
        return edge.from_no

    def covers(self, knot_no: int, target_no: int) -> bool:
        """덮음(K,X) ≡ 자기닫힘(K) ∧ ¬삭제됨(K) ∧ K ∈ 후손*(X)[현재 축] ∧ no(K)>no(X).

        자기닫힘은 매듭이거나 결론이 이어받힌 reflection이다(지도의
        닫힘과 쓰기의 닫힘은 한 술어다). 후자도 좌표는 자기 번호라, 옛 reflection을
        옮겨 단 새 부모는 시간 조건에서 덮이지 않는다.

        **덮음은 상향이다** — 매듭은 반성이 일어난 하위에 매달려 자기
        조상 사슬을 덮는다. 수정·삭제의 근거 매듭 검사와 전선 계산이 이 한
        벌을 쓴다.

        ★정리가 **여기서 자동으로** 성립한다: 매듭은 종단 태그라 파생
        부모가 될 수 없어 후손*(매듭) = ∅ 이고, 따라서 어떤 K도 매듭을 덮지
        못한다 — 매듭의 수정·삭제를 막는 별도 규칙을 두지 않는다(전용으로 두는
        것은 거절 *문면*뿐).

        시간 조건은 **번호 비교**다 — §3.3이 근거를 든다. 대체 이행으로 갓
        태어난 후계가 옛 매듭에 즉시 덮여 전선에서 사라지는 것을 막는 자리이고,
        전제는 §2.2의 «병립 간선은 등록 시점에만 눕는다»이다.
        """
        if not self.is_self_closed(knot_no):
            logger.debug(
                "no coverage — %d is neither a verdict node nor a "
                "reflection whose conclusion was taken over",
                knot_no,
            )
            return False
        head = self._items.head(knot_no)
        if head is None or head.is_deletion():
            logger.debug(
                "no coverage — verdict node %d is deleted", knot_no
            )
            return False
        if knot_no not in self.descendants(target_no):
            logger.debug(
                "no coverage — verdict node %d is not a descendant "
                "of %d on the current-parent axis",
                knot_no,
                target_no,
            )
            return False
        if knot_no <= target_no:
            logger.debug(
                "no coverage — the time condition is broken: "
                "no(%d) <= no(%d)",
                knot_no,
                target_no,
            )
            return False
        return True

    def open_frontier_within(self, item_no: int) -> Tuple[int, ...]:
        """역행 금지(셋째 기둥)의 재료 — 서브트리 안의 **열린 것들**.

        후손 중 삭제된 것·매듭 자신·물러난 것·**어떤 매듭에든 덮인 것**을 뺀
        나머지. «열림»의 뜻이 지도의 닫힘과 **같은 한 벌**(:meth:`covers` —
        덮음)이어야 한다 — 지도가 닫힘이라 말한 사슬을 쓰기가 열림으로
        세면 둘 중 하나는 반드시 거짓을 말한다. 사다리 끝의 매듭은 중간 칸
        전부를 덮으므로 닫힌 사슬의 중간 칸이 여기 남지 않고, 물러난 가지는
        유효한 가지가 아니다.

        가지가 갈린 자리에서 이 목록은 지도의 노드별 상태와 글자대로 같지는
        않다 — 덮인 조상 아래 열린 가지가 따로 있으면 그 가지의 노드들만 여기
        선다. 그러나 «빈 전선 ⇔ 서브트리 전 가지 닫힘»은 성립한다: 매듭 아닌
        현행 잎은 후손이 없어 덮일 수 없으므로, 전선이 비면 모든 경로가 매듭
        으로 끝난 것이다.
        """
        frontier = []
        for candidate in self.descendants(item_no):
            if self._items.current(candidate) is None:
                continue
            if self.is_self_closed(candidate):
                continue
            if self.is_withdrawn(candidate):
                continue
            if self._covered_by_some_knot(candidate):
                continue
            frontier.append(candidate)
        logger.debug(
            "backward-move material — the subtree of %d holds %d "
            "open nodes",
            item_no,
            len(frontier),
        )
        return tuple(frontier)

    def _covered_by_some_knot(self, item_no: int) -> bool:
        """어떤 매듭이든 이 항목을 덮는가 — 지도의 닫힘과 같은 한 벌."""
        return any(
            self.covers(descendant, item_no)
            for descendant in self.descendants(item_no)
        )

    # --------------------------------------------- 트리 상태 계산

    def tree_survey(
        self,
        origin: int,
        max_depth: Optional[int] = None,
        node_budget: Optional[int] = None,
    ) -> TreeSurvey:
        """*origin* 아래 현재-부모 축 서브트리의 상태 전량(후위 1패스).

        술어는 그대로다 — 물러남 → 매듭(자기 증거) → 그루핑 열림(증거
        하나) → **잘림** → 미상 전파 → 열린 잎 → ``max(closeNo) > no`` 닫힘 →
        그 밖 열림. **열림과 닫힘의 비대칭**이 순서에 그대로 새겨져 있다:
        그루핑 열림이 잘림보다 **먼저** 걸리므로 «보이는 가지에 열린 것이 있으면
        잘림과 무관하게 확정 열림»이고, 잘림은 그 뒤 자리에서만 «미상»을 만든다
        (낙관 닫힘도 임의 열림도 금지).

        잘림 규칙 셋의 실물:

        1. 열림은 잘림에 지지 않는다 — 술어 순서가 진다.
        2. 전부 닫힘 + 잘린 가지 = 미상 — 잘린 노드 자신이 «미상»이 되고 그
           미상이 조상으로 전파된다.
        3. 잘림 경계 노드 자신 = 미상 — 단 **자식이 실제로 있을 때만**이다.
           경계에서 자식 목록은 읽으므로(한 조회) «못 본 것»과 «없는 것»을
           구별할 수 있고, 자식이 0이면 그것은 잘림이 아니라 잎이다.

        *max_depth* 는 기점을 0으로 센 깊이이고 *node_budget* 은 훑을 노드 수의
        상한이다. 둘 다 **자리표**(«트리 깊이 상한» — 미측정)라 기본값이
        없다: ``None`` 이면 전수다. 이 층이 값을 지어내면 그 값이 정본의 자리를
        말없이 차지한다(이 배정할 자리다).

        비용은 O(N+E) 두 패스다. 조회 표면은 이 문을 **매 판 부르지 않는다** —
        노드별 상태는 파생 상태 표가 답하고, 이 문은 그 표의
        전량 재구축과 그 표를 믿지 못하는 자리의 대체 계산으로 돈다.

        삭제된 자식은 아예 훑지 않는다 — 계층구조에 묘비를 세우지 않고
        유효가지의 정의도 «현행 자식»이라 두 규율이 한 줄로 만난다.
        """
        self._require_surveyable(origin)
        if max_depth is not None and max_depth < 0:
            raise ValueError(
                f"the depth limit cannot be negative: {max_depth}"
            )
        if node_budget is not None and node_budget < 1:
            raise ValueError(
                f"the node budget has to be 1 or more: {node_budget}"
            )

        order: List[int] = [origin]
        depth_of: Dict[int, int] = {origin: 0}
        children_of: Dict[int, Tuple[int, ...]] = {}
        truncated_by: Dict[int, str] = {}
        dropped_of: Dict[int, int] = {}
        anomalies_of: Dict[int, List[str]] = {}
        queue: Deque[int] = deque([origin])
        admitted = 1

        # ── 1패스: BFS 수집(부모가 자식보다 먼저 실린다 ⇒ 역순이 후위다).
        while queue:
            node = queue.popleft()
            depth = depth_of[node]
            live, cycles = self._live_children(node, depth_of)
            for mark in cycles:
                anomalies_of.setdefault(node, []).append(mark)
            if max_depth is not None and depth >= max_depth:
                if live:
                    truncated_by[node] = TRUNCATED_BY_DEPTH
                    dropped_of[node] = len(live)
                children_of[node] = ()
                continue
            kept: List[int] = []
            dropped = 0
            for child in live:
                if node_budget is not None and admitted >= node_budget:
                    dropped += 1
                    continue
                admitted += 1
                depth_of[child] = depth + 1
                order.append(child)
                queue.append(child)
                kept.append(child)
            children_of[node] = tuple(kept)
            if dropped:
                truncated_by[node] = TRUNCATED_BY_BUDGET
                dropped_of[node] = dropped

        # ── 2패스: 역순 접기(= 후위) — 자식의 상태가 이미 서 있다.
        state_of: Dict[int, str] = {}
        close_no_of: Dict[int, Optional[int]] = {}
        basis_of: Dict[int, Optional[str]] = {}
        states: Dict[int, TreeNodeState] = {}
        for node in reversed(order):
            children = children_of.get(node, ())
            branches = tuple(
                child for child in children if state_of[child] != SUPERSEDED
            )
            successor = self.successor_of(node)
            basis = self.close_basis_of(node)
            basis_of[node] = basis
            outcome = fold_node(
                node=node,
                branches=branches,
                has_children=self.has_children_beyond_kept(
                    node, children, successor
                ),
                truncated=node in truncated_by,
                successor=successor,
                self_close_basis=basis,
                state_of=state_of,
                close_no_of=close_no_of,
                set_aside=self.set_aside_among(branches, state_of),
            )
            state = outcome.state
            close_no = outcome.close_no
            for mark in outcome.anomalies:
                anomalies_of.setdefault(node, []).append(mark)
            state_of[node] = state
            close_no_of[node] = close_no
            pair = self._edges.derivation_of(node)
            states[node] = TreeNodeState(
                item_no=node,
                depth=depth_of[node],
                current_parent=None if pair is None else pair.current_parent,
                born_parent=None if pair is None else pair.born_parent,
                state=state,
                is_open_leaf=is_open_leaf(state, branches, state_of),
                close_no=close_no,
                close_basis=outcome.close_basis,
                successor_no=successor,
                has_migrated=pair is not None and pair.has_migrated(),
                # 자식 매듭 수는 verdict로 닫힌 자식만 센다 — 결론이 이어받힌
                # reflection은 매듭이 아니다.
                child_knot_count=sum(
                    1
                    for child in branches
                    if basis_of.get(child) == CLOSE_BASIS_VERDICT
                ),
                truncated_by=truncated_by.get(node),
                dropped_children=dropped_of.get(node, 0),
                anomalies=tuple(anomalies_of.get(node, ())),
            )
        survey = TreeSurvey(origin, [states[node] for node in order])
        logger.debug(
            "tree state computed — root %d · %d nodes · %d "
            "truncations · %d anomalies",
            origin,
            survey.count(),
            len(truncated_by),
            len(survey.anomalies()),
        )
        return survey

    # ------------------------------------------------------- 재료 조회

    def current_of(self, item_no: int) -> Optional[ItemRevision]:
        """현행 판 — 삭제됐거나 없으면 ``None``."""
        return self._items.current(item_no)

    def ancestors(self, item_no: int) -> Tuple[int, ...]:
        """현재 축의 조상 사슬(가까운 순) — 간선 조회다(번호 비의존)."""
        return self._edges.ancestors_current(item_no)

    def current_children_of(self, item_no: int) -> Tuple[int, ...]:
        """현재-부모 축의 자식 번호들 — 파생 상태 표가 한 노드를 세우는 재료.

        삭제 여부를 여기서 거르지 않는다(:meth:`current_of` 가 그 자리다) —
        «자식이 있었는가»와 «유효 가지인가»는 접기가 나눠 보는 두 사실이라
        한 조회가 둘을 미리 뭉치면 그 구별이 사라진다.
        """
        return self._edges.children_current(item_no)

    def descendants(self, item_no: int) -> Tuple[int, ...]:
        """현재 축의 후손 전량(자기 제외) — 덮음·재배치 비순환의 재료."""
        return self._edges.descendants_current(item_no)

    def current_parent_of(self, item_no: int) -> Optional[int]:
        """현재 부모 — 병립 성립 조건(«같은 현재 부모»)의 재료.

        ``None`` 은 파생 참조가 없는 항목, 곧 프로젝트 루트뿐이다(내부
        구조에 무부모 노드는 루트 하나).
        """
        pair = self._edges.derivation_of(item_no)
        return None if pair is None else pair.current_parent

    def stage_tag_of(self, item_no: int) -> Optional[str]:
        """그 항목의 층 태그 — **태그를 실은 마지막 판의 칸을 읽는다**.

        태그는 «내용의 개정»으로는 바뀌지 않으므로 ``modify``·``delete`` 판에는
        실리지 않는다. 그래서 head를 읽으면 수정된 항목에서 ``None`` 이 나오고,
        **태그를 말한 마지막 판**을 읽는 이 한 자리가 «칸을 읽는다»의
        실물이다.

        ★그 마지막 판은 언제나 출생 판이 아니다 — 재배치가 층 태그를 함께 바꾸면
        재분류 판(``retag`` §6.1)이 그 위에 눕는다. 여기서 판 1로 고정하면 태그가
        저장에는 바뀌었는데 검증·지도·스코프는 옛 태그를 보는 반쪽이 되고, 그
        어긋남은 아무 표면에도 안 나타난다(«지도의 술어와 쓰기의 술어는 한 벌»).

        삭제된 항목도 태그는 남으므로(판 열은 지워지지 않는다) 현행 여부는 부르는
        쪽이 따로 본다.
        """
        tagged = self._items.latest_tagged_revision(item_no)
        if tagged is None:
            return None
        return tagged.stage_tag

    def disposition_of(self, item_no: int) -> Optional[str]:
        """현행 판의 처분 — R22 문구가 «그 번호의 실제 처분»을 실을 재료."""
        current = self._items.current(item_no)
        return None if current is None else current.disposition

    # ------------------------------------------------------------ 내부

    def _require_closure(self) -> "ReflectionClosure":
        """자기 닫힘의 술어 — 배선이 안 줬으면 그 자리에서 loud raise(모듈 도크)."""
        if self._closure is None:
            raise RuntimeError(
                "this Projection was built without the reflection closure "
                "predicate, so it cannot answer whether a node closed "
                "itself; wire a ReflectionClosure where tree state is "
                "computed (BodyContext does)"
            )
        return self._closure

    def _require_surveyable(self, origin: int) -> None:
        """기점이 실재하는 현행인가 — 여기 오면 배선 사고라 loud raise.

        «부재»와 «삭제»를 행위자에게 구별해 말하는 것은 조회 표면의 몫이다
        («거절은 loud + 복구 경로») — 이 층은 조용한 빈 트리를 돌려주지
        않는다는 것만 진다.
        """
        if self._items.head(origin) is None:
            raise ValueError(
                "the root of the tree walk has no revision "
                f"series: {origin}. The surface has to refuse "
                "absence before calling here."
            )
        if self._items.current(origin) is None:
            raise ValueError(
                f"the root of the tree walk is deleted: {origin}. "
                "Deletion leaves no tombstone in the hierarchy."
            )

    def _live_children(
        self, node: int, seen: Container[int]
    ) -> Tuple[Tuple[int, ...], Tuple[str, ...]]:
        """훑을 자식들과 그 자리에서 본 이상 — 삭제된 것은 빼고, 이미 본 것은 순환.

        파생은 항목당 최대 1행이라(PK) 한 노드가 두 번 나타나는 길은
        현재-축 순환뿐이다. 읽기는 쓰기의 성공을 가정하지 않으므로 조용히
        건너뛰지 않고 loud 로그 + 이상 표식을 남긴다.

        판정 축은 **판 열**이다(자식마다 head 한 조회). 계층구조의 너비 우선
        열거는 같은 뜻을 다른 축 — 파생 상태 표에 행이 있는가 — 으로 답하고
        (삭제된 항목은 행을 갖지 않는다), 두 축이 어긋나는
        자리를 그쪽이 loud로 잡는다.
        """
        live: List[int] = []
        anomalies: List[str] = []
        for child in self._edges.children_current(node):
            if child in seen:
                logger.error(
                    "structural violation — node %d has child %d "
                    "that was already walked (cycle)",
                    node,
                    child,
                )
                anomalies.append(ANOMALY_CYCLE)
                continue
            if self._items.current(child) is None:
                continue  # 삭제됨 — 묘비 없음·유효가지는 «현행 자식»
            live.append(child)
        return tuple(live), tuple(anomalies)
