"""접기 술어 한 벌 — **노드 하나**의 상태를 세우는 규칙.

이 규칙을 부르는 자리가 둘이라 함수가 여기 산다: 후위 훑기(:meth:`~lncontext.
body.projection.Projection.tree_survey`)가 서브트리 전량을 접을 때와, 파생 상태
표(:class:`~lncontext.body.tree_state_table.TreeStateTable`)가 사건 하나 뒤에 한
노드를 되세울 때다. **둘이 같은 술어를 쓰지 않으면 그 갈림이 결함이다**(설계
 마지막 문장) — 규칙을 두 벌로 적으면 전량 재구축과 증분 갱신의 답이 조용히
갈리고, 그 어긋남은 어느 표면에도 안 나타난다.

술어의 차례는 그대로다: 물러남 → 매듭(자기 증거) → 그루핑 열림(증거 하나) →
잘림 → 미상 전파 → 열린 잎 → ``max(closeNo) > no`` 닫힘 → 그 밖 열림. **열림과
닫힘의 비대칭**이 이 차례에 새겨져 있다 — 그루핑 열림이 잘림보다 **먼저** 걸리
므로 «보이는 가지에 열린 것이 있으면 잘림과 무관하게 확정 열림»이다.

★**잘림 술어는 표의 계산에 없다**: 표를 세우는 계산은 언제나
전량을 보고 돌기 때문에 «못 본 가지»가 없다. 그래서 *truncated* 는 훑기 쪽만
참으로 넘기는 인자이고, 표 쪽은 언제나 거짓을 넘긴다 — :data:`~lncontext.body.
tree_status.UNKNOWN` 이 표에 앉는 길이 구조로 닫힌다.

★**자기 닫힘의 근거는 둘이다**: 자기 verdict(매듭)와, verdict
없는 reflection의 결론을 후속이 이어받은 것. 어느 쪽이든 닫힘의 좌표는 **자기 번호**
이고, 근거 종류는 ``close_basis`` 가 따로 나른다(:data:`~lncontext.interface_text.
CLOSE_BASIS_TOKENS`). 후속의 큰 번호를 증거로 옮겨 오지 않는 것이 요점이다 — 옛
reflection을 옮겨 단 새 부모가 그 큰 번호로 거짓 닫힘을 얻는 길이 여기서 닫힌다.
근거를 판정하는 술어는 :func:`~lncontext.body.reflection_closure.
reflection_close_basis` 한 벌이고, 이 함수는 그 답을 인자로 받는다.

★**이 함수는 조회를 하지 않는다.** 재료(유효 가지·자식들의 상태·후계·매듭 여부)는
전부 인자로 온다 — 부르는 두 자리가 재료를 서로 다른 곳에서(순회 중의 사전 ⊥
저장된 표) 읽기 때문이고, 규칙이 재료의 출처를 알면 두 자리 중 하나에서만 도는
규칙이 된다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import AbstractSet, List, Mapping, Optional, Sequence, Tuple

from lncontext.interface_text import CLOSE_BASIS_CHILDREN
from lncontext.body.tree_status import (
    ANOMALY_NEW_DERIVATION_UNDER_SUPERSEDED,
    ANOMALY_SUCCESSORLESS_BRANCHES,
    RESOLVED,
    OPEN,
    UNKNOWN,
    SUPERSEDED,
)

logger = logging.getLogger(__name__)

# 접기 규칙의 판 — 파생 상태 표의 워터마크가 ``fold_rule_version``
# 칸에 싣고, 같지 않으면 표를 믿지 않는다. 규칙이 바뀌면 사건 열은 그대로인데 답이
# 달라지므로, 사건의 끝만 대조하는 워터마크로는 옛 규칙의 표를 못 가려낸다.
#
# - 0 — verdict만 자기 닫힘의 근거였던 규칙(이 칸이 없던 저장소·옛 코드가 쓴 행)
# - 1 — verdict 없는 reflection이 후속의 결론 인수로도 닫히는 규칙
# - 2 — 처분(legacy·takeover)이 작업 축 node를 자기 번호로 닫는 규칙
# - 3 — 설계자가 직접 later 를 건 열린 reflection(물린 가지)이 부모의 닫힘에서 빠지는 규칙
# - 4 — 열린 outside_decision reflection 도 물린 가지인 규칙
FOLD_RULE_VERSION = 4


@dataclass(frozen=True)
class FoldOutcome:
    """한 노드의 접기 결과 — 상태·닫힘 증거·그 자리에서 본 구조 위배.

    이상 표식을 로그와 **함께** 값으로도 나르는 이유는 부르는 두 자리가 그것을
    서로 다른 곳에 싣기 때문이다(순회는 :class:`~lncontext.body.tree_node_state.
    TreeNodeState` 의 칸에, 표는 다음 읽기의 고지에). 로그만 남기면 표면이 못
    본다.
    """

    state: str
    close_no: Optional[int]
    anomalies: Tuple[str, ...] = ()
    # 닫혔을 때만 선다 — verdict ⊥ followup ⊥ children.
    close_basis: Optional[str] = None


def fold_node(
    node: int,
    branches: Sequence[int],
    has_children: bool,
    truncated: bool,
    successor: Optional[int],
    self_close_basis: Optional[str],
    state_of: Mapping[int, str],
    close_no_of: Mapping[int, Optional[int]],
    set_aside: AbstractSet[int] = frozenset(),
) -> FoldOutcome:
    """술어를 **적힌 차례 그대로** 한 노드에 적용한다.

    *branches* = 유효가지(물러난 자식을 뺀 현행 자식) · *has_children* = 물러난
    것까지 포함한 실재 여부. 둘을 나눠 받는 이유는 «유효가지 = ∅»의 두 얼굴을
    구별하기 위해서다 — 진짜 잎이냐, 자식이 전부 물러났느냐.

    *state_of*·*close_no_of* 는 **유효가지의 것만** 있으면 된다(그 밖을 읽지
    않는다). *self_close_basis*·*successor* 는 부르는 쪽이 술어(:meth:`~lncontext.
    body.projection.Projection.close_basis_of` · :meth:`~lncontext.body.
    projection.Projection.successor_of`)로 이미 답한 값이다 — *self_close_basis*
    가 차 있으면 자기 번호를 증거로 닫히고(verdict 또는 후속 인수), 비어 있으면
    자식들의 접기로 간다.

    *set_aside* 는 유효가지 가운데 «물린 가지»다 — 설계자가 직접 later 를 건 열린
    reflection 이나 결정 밖이라고 답한 열린 reflection 이라 부모의 닫힘을 막지 않는다. 그것을 뺀 가지로 접되, 남은 가지가 없으면 닫을 증거가
    없으므로 열림이다: 닫힌 항목(verdict·이어받기)이 하나는 있어야 사슬이 닫힌다.
    """
    anomalies: List[str] = []
    if successor is not None:
        if has_children:
            logger.error(
                "structural violation — superseded node %d "
                "(successor %d) still has current children: a new "
                "derivation hung under it after the migration",
                node,
                successor,
            )
            anomalies.append(ANOMALY_NEW_DERIVATION_UNDER_SUPERSEDED)
        return FoldOutcome(SUPERSEDED, None, tuple(anomalies))
    if self_close_basis is not None:
        # 자기가 증거 — closeNo = no(X). verdict든 후속 인수든 좌표는 자기 번호다.
        return FoldOutcome(RESOLVED, node, close_basis=self_close_basis)
    if set_aside:
        held = tuple(child for child in branches if child not in set_aside)
        if not held:
            logger.debug("node %d holds only set-aside reflections %s — open", node, sorted(set_aside))
            return FoldOutcome(OPEN, None)
        branches = held
    if any(state_of[child] == OPEN for child in branches):
        # 그루핑 — 증거 하나로 확정(잘림에 지지 않는다).
        return FoldOutcome(OPEN, None)
    if truncated:
        return FoldOutcome(UNKNOWN, None)  # 자식을 못 본 것 ≠ 없는 것.
    if any(state_of[child] == UNKNOWN for child in branches):
        return FoldOutcome(UNKNOWN, None)
    if not branches:
        if has_children:
            logger.error(
                "structural violation — every child of node %d is "
                "superseded and no living successor stands as a "
                "sibling (the frontier evaporated)",
                node,
            )
            anomalies.append(ANOMALY_SUCCESSORLESS_BRANCHES)
        # 열린 잎 — 기록·미착수·자식 전부 물러남.
        return FoldOutcome(OPEN, None, tuple(anomalies))
    evidence: List[int] = []
    for child in branches:
        found = close_no_of[child]
        if found is None:
            logger.error(
                "structural violation — node %d has a resolved "
                "child %d with no closing evidence",
                node,
                child,
            )
            continue
        evidence.append(found)
    if len(evidence) == len(branches) and max(evidence) > node:
        return FoldOutcome(
            RESOLVED, max(evidence), close_basis=CLOSE_BASIS_CHILDREN
        )
    # 물려받은 닫힘은 내 닫힘이 아니다 — 나선의 새 전선.
    return FoldOutcome(OPEN, None)


def is_open_leaf(
    state: str, branches: Sequence[int], state_of: Mapping[int, str]
) -> bool:
    """재개 지점인가 — **상태가 열림이고 유효가지에 열린 것이 없다**.

    :func:`fold_node` 와 갈라 두는 이유는 이 값이 접기의 산출이 아니라 그 위의
    한 줄이기 때문이다(같은 재료를 다시 읽는다). 두 자리가 이 한 줄도 함께
    쓰므로 여기 산다 — 계산이 갈리면 지도의 «행이 되는 것»이 표면마다 달라진다.
    """
    return state == OPEN and not any(
        state_of[child] == OPEN for child in branches
    )
