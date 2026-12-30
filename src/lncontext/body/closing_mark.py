"""대면이 싣는 node의 닫힘 표시.

supersede로 물러난 node는 대면의 모집단에서 처음부터 빠진다. 그러나 verdict·후속·legacy·
이어받기로 닫혔거나 아래 가지가 다 닫힌 node는 모집단에 남아 대면에 나온다. 그 줄에 닫혔다는
표시가 없으면 이미 끝난 옛 결정이 살아 있는 결정처럼 읽힌다. 그래서 파생 상태 표의 상태를
히트에 붙인다 — 닫힘 근거(``close_basis``)와, 번호만 나가는 자리의 node 인덱스가 읽는 상태
(``node_state``)다. parent_chain 고지의 번호들도 같은 상태로 node 인덱스가 된다.

모듈 경계: 표의 행을 읽는 함수 하나를 명시 인자로 받고, 저장소를 직접 읽지 않는다. 붙이는
자리는 초안 대면의 출구(:class:`~lncontext.body.staged_confrontation.StagedConfrontation`)
하나다 — 유사도 대면은 recall도 함께 쓰므로 그 안에서 붙이면 recall 응답까지 바뀐다.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from functools import partial
from typing import Callable, Optional, Tuple

from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.node_index import node_indexes
from lncontext.body.notice import Notice
from lncontext.body.tree_state_row import TreeStateRow
from lncontext.body.tree_status import OPEN, RESOLVED
from lncontext.interface_text import NOTICE_PARENT_CHAIN

logger = logging.getLogger(__name__)

RowReader = Callable[[int], Optional[TreeStateRow]]


def node_state_of(read_row: RowReader, item_no: int) -> Optional[str]:
    """열렸으면 ``open``, 닫혔으면 그 근거(verdict·followup·children·legacy·takeover).

    표에 행이 없으면 크게 남기고 ``None`` 이다 — 표는 등록·대체와 같은 트랜잭션에서 서므로
    행이 없다는 것은 표가 그 번호를 아직 모른다는 구조 위배다.
    """
    row = read_row(item_no)
    if row is None:
        logger.error(
            "closing mark — the derived state table has no row for node %d; it is "
            "shown without a state",
            item_no,
        )
        return None
    if row.state == RESOLVED:
        return row.close_basis
    return OPEN


def close_basis_of(read_row: RowReader, item_no: int) -> Optional[str]:
    """닫혔으면 그 근거, 열렸거나 행이 없으면 ``None``."""
    state = node_state_of(read_row, item_no)
    return None if state == OPEN else state


def marked(read_row: RowReader, hit: ConfrontationHit) -> ConfrontationHit:
    """같은 히트에 상태와 닫힘 근거를 붙인 사본 — 번호·순위는 그대로다."""
    state = node_state_of(read_row, hit.item_no)
    return replace(
        hit,
        node_state=state,
        close_basis=None if state == OPEN else state,
    )


def indexed_chain(read_row: RowReader, notices: Tuple[Notice, ...]) -> Tuple[Notice, ...]:
    """parent_chain 고지의 번호 열을 node 인덱스 시퀀스로 바꾼 고지들 — 나머지 고지는 그대로."""
    state_of = partial(node_state_of, read_row)
    return tuple(
        Notice(
            kind=one.kind,
            values={
                **one.values,
                "parent_chain": node_indexes(one.values["parent_chain"], state_of),
            },
        )
        if one.kind == NOTICE_PARENT_CHAIN
        else one
        for one in notices
    )


__all__ = ["RowReader", "close_basis_of", "indexed_chain", "marked", "node_state_of"]
