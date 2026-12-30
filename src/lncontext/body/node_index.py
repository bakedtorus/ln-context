"""node 인덱스 — node 하나를 가리키는 출력 문자열 «번호+상태 글자».

대면 응답에서 번호만 나가는 자리는 모두 이 모듈이 짓는 인덱스로 나간다. 그래서 내용 줄이
없는 번호(이미 보인 것, 위치 열)도 그 node가 열렸는지, 어떻게 닫혔는지를 스스로 말한다.
글자표는 이 모듈의 한 표에만 있고, 도구 설명의 글자표 문장도 이 표에서 짓는다.

★배열이 집합인지 시퀀스인지는 이 모듈이 모른다 — 그것은 배열을 싣는 필드가 선언하는 상위
성질이다. 그래서 여기서는 받은 차례를 바꾸지도, 범위로 접지도 않는다.

상태는 파생 상태 표의 값이다: 열림(:data:`~lncontext.body.tree_status.OPEN`)이거나 닫힘
근거(CLOSE_BASIS 토큰)이고, 표에 행이 없으면 ``None`` 이다. ``None`` 은 번호만 낸다 — 열림으로
채우면 구조 위배가 조용히 열림으로 보이기 때문이다(행 없음의 error 로그는 상태를 읽는 자리,
:func:`~lncontext.body.closing_mark.node_state_of` 가 남긴다).

모듈 경계: 카탈로그 토큰만 안다. 저장소를 읽지 않고, 본체(거절 값)와 표면(응답)이 함께 부른다.
"""

from __future__ import annotations

from typing import Callable, Iterable, List, Mapping, Optional

from lncontext.body.tree_status import OPEN
from lncontext.interface_text import (
    CLOSE_BASIS_CHILDREN,
    CLOSE_BASIS_FOLLOWUP,
    CLOSE_BASIS_LEGACY,
    CLOSE_BASIS_TAKEOVER,
    CLOSE_BASIS_VERDICT,
)

StateOf = Callable[[int], Optional[str]]

# 상태 → 글자. 열림 하나와 닫힘 근거 다섯이다(설계가 verdict와 legacy를 가려 보이라고 정했다).
NODE_INDEX_MARKS: Mapping[str, str] = {
    OPEN: "o",
    CLOSE_BASIS_VERDICT: "v",
    CLOSE_BASIS_FOLLOWUP: "f",
    CLOSE_BASIS_CHILDREN: "c",
    CLOSE_BASIS_LEGACY: "l",
    CLOSE_BASIS_TAKEOVER: "t",
}


def node_index(item_no: int, state: Optional[str]) -> str:
    """번호 하나 → «21o»·«22v» — 상태를 모르면 «21»."""
    if state is None:
        return str(item_no)
    mark = NODE_INDEX_MARKS.get(state)
    if mark is None:
        raise ValueError(
            f"node {item_no} has state {state!r}, which the node index table does not "
            f"carry ({sorted(NODE_INDEX_MARKS)}) — the state vocabulary grew without the table"
        )
    return f"{item_no}{mark}"


def node_indexes(item_nos: Iterable[int], state_of: StateOf) -> List[str]:
    """번호들 → 인덱스 배열 — 받은 차례 그대로, 같은 번호는 처음 것 하나만."""
    seen: set[int] = set()
    out: List[str] = []
    for item_no in item_nos:
        if item_no in seen:
            continue
        seen.add(item_no)
        out.append(node_index(item_no, state_of(item_no)))
    return out


def node_index_legend() -> str:
    """도구 설명의 글자표 한 줄 — «o open, v verdict, …»(표의 차례)."""
    return ", ".join(f"{mark} {state}" for state, mark in NODE_INDEX_MARKS.items())


__all__ = ["NODE_INDEX_MARKS", "StateOf", "node_index", "node_index_legend", "node_indexes"]
