"""item_coordinates — 번호 묶음의 저장소 좌표를 **한 조회**로 답한다.

창 압축이 묻는 좌표(:class:`~lncontext.window.item_coordinate_port.ItemCoordinate`)
를 저장소에서 뜨는 함수 하나다. 부르는 자리는 hermes 의 좌표 포트
(:mod:`~lnhermes.item_coordinate_store_port`)다. 조회를 두 벌 두면 «같은
번호에 두 좌표»가 생기므로 여기 한 자리에 산다.

★**물러남을 현행보다 먼저 본다**: 대체는 대상의 판 열을 지우지 않으므로 물러난
번호도 ``current`` 는 여전히 답한다(물러남은 저장 칸이 아니라 후계 간선의 계산이다
· :meth:`~lncontext.body.projection.Projection.is_withdrawn`). 순서를 뒤집으면
물러난 번호가 현행으로 서고, 그 사슬은 그 자리를 물려준 뒤의 계층이 아니다.

★**삭제됨과 미상을 판 열이 가른다**: 삭제는 판을 하나 더 눕히므로 head 가 남고,
아무 판도 없는 번호는 이 저장소가 그 번호로 눕힌 것이 없다는 뜻이다.
"""

from __future__ import annotations

import sqlite3
from typing import Any, Dict, Mapping, Optional, Sequence, Set

from lncontext.body.edge_store import EdgeStore
from lncontext.body.item_store import ItemStore
from lncontext.body.projection import Projection
from lncontext.window.item_coordinate_port import (
    ITEM_DELETED,
    ITEM_LIVING,
    ITEM_SUPERSEDED,
    ITEM_UNKNOWN,
    ItemCoordinate,
)


def read_item_coordinates(
    connection: sqlite3.Connection, asked: Sequence[int]
) -> Dict[int, ItemCoordinate]:
    """열린 연결 하나로 번호 전량의 좌표를 뜬다 — 실패는 위로 올린다."""
    items = ItemStore(connection)
    projection = Projection(items, EdgeStore(connection))
    return {
        number: _coordinate_of(items, projection, number) for number in asked
    }


def coordinate_as_dict(coordinate: ItemCoordinate) -> Dict[str, Any]:
    """wire 로 나가는 꼴 — 값객체의 칸 그대로."""
    return {
        "number": coordinate.number,
        "status": coordinate.status,
        "chain": list(coordinate.chain),
        "successor": coordinate.successor,
        "revision_count": coordinate.revision_count,
    }


def coordinate_from_dict(document: Mapping[str, Any]) -> ItemCoordinate:
    """wire 에서 돌아온 꼴 → 값객체. 꼴이 틀리면 올린다(부분 좌표를 안 쓴다)."""
    number = document["number"]
    status = document["status"]
    if not isinstance(number, int) or not isinstance(status, str):
        raise ValueError(f"malformed coordinate document {document!r}")
    chain = document.get("chain", ())
    if not isinstance(chain, (list, tuple)) or not all(
        isinstance(one, int) for one in chain
    ):
        raise ValueError(f"malformed chain in {document!r}")
    successor = document.get("successor")
    revision_count = document.get("revision_count")
    if successor is not None and not isinstance(successor, int):
        raise ValueError(f"malformed successor in {document!r}")
    if revision_count is not None and not isinstance(revision_count, int):
        raise ValueError(f"malformed revision_count in {document!r}")
    return ItemCoordinate(
        number, status, chain=tuple(chain), successor=successor,
        revision_count=revision_count,
    )


# ------------------------------------------------------------------ 내부


def _coordinate_of(
    items: ItemStore, projection: Projection, number: int
) -> ItemCoordinate:
    successor = _living_successor(projection, number)
    if successor is not None:
        return ItemCoordinate(
            number,
            ITEM_SUPERSEDED,
            chain=projection.ancestors(successor),
            successor=successor,
        )
    if projection.current_of(number) is not None:
        return ItemCoordinate(
            number,
            ITEM_LIVING,
            chain=projection.ancestors(number),
            revision_count=_revision_count(items, number),
        )
    if items.head(number) is not None:
        return ItemCoordinate(number, ITEM_DELETED)
    return ItemCoordinate(number, ITEM_UNKNOWN)


def _living_successor(projection: Projection, number: int) -> Optional[int]:
    """후계 사슬을 **살아 있는 것까지** 따라간다 — 없으면 ``None``.

    순환은 한 바퀴에서 끊는다 — 저장이 이상한 자리에서 압축이 무한 루프로 멈추지
    않게 하고, 그 이상함은 본체의 조회가 제 자리에서 크게 적는다.
    """
    seen: Set[int] = {number}
    cursor = projection.successor_of(number)
    if cursor is None:
        return None
    while True:
        if cursor in seen:
            return None
        seen.add(cursor)
        following = projection.successor_of(cursor)
        if following is None:
            return cursor
        cursor = following


def _revision_count(items: ItemStore, number: int) -> int:
    """현행 판 수 — **핀포인트가 싣는 그 수**와 같은 조회다."""
    meta = items.revision_meta(number)
    return 1 if meta is None else meta.revision_count


__all__ = [
    "coordinate_as_dict",
    "coordinate_from_dict",
    "read_item_coordinates",
]
