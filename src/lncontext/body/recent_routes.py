"""recent_routes — 기점 없는 TODO 지도의 **고르기와 경로**.

기점 인자가 없을 때 TODO 지도는 «최근에 쓴 열린 node»에서 선다. 이 모듈은 그 판의
계산 전부를 **명시 인자만으로** 한다 — 저장소·표·간선을 직접 읽지 않고, 부르는 쪽
(:class:`~lncontext.body.todo_map.TodoMap`)이 재료 목록과 판정 함수를 넘긴다:

1. :func:`chosen_recent` — 재료를 최근순으로 훑어 조건에 맞는 node 를 개수만큼 고른다.
   재료가 세션의 ``written_nos`` 면 그 목록 하나이고, 비었으면 저장소의 판 기록을
   차례로 넓혀 읽는다(:func:`chosen_from_store`).
2. :func:`without_ancestors` — 고른 node 가 다른 고른 node 의 조상이면 아래 것만 남긴다.
3. :func:`route_of` — 고른 node 에서 현재 부모 축을 따라 올라가, 부모가 세대이거나
   루트인 node 까지가 경로이고, 머리에 그 세대 번호가 붙는다.
4. :func:`packed_routes` — 가장 최근 경로부터 **통째로** 담는다. 경로를 중간에서
   자르지 않고, 다음 경로가 안 들어가면 거기서 멈춰 담지 못한 경로의 수를 센다.
5. :func:`forest_lines` — 여러 경로가 같은 조상을 지나면 그 조상은 한 번만 싣는다.

의존은 한 방향이다: 지도가 이 모듈을 부르고, 이 모듈은 지도·저장소를 모른다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

logger = logging.getLogger(__name__)

# 기점 없는 지도가 고르는 node 수.
MAP_RECENT_WRITE_COUNT = 8
# 저장소 판 기록을 처음 읽는 폭 — 모자라면 두 배씩 넓힌다.
FIRST_STORE_READ = 32
INDENT = "  "


@dataclass(frozen=True)
class Route:
    """경로 하나 — 머리의 세대 번호(루트 바로 아래면 ``None``)와 위→아래 node 들.

    ``nodes`` 의 마지막이 고른 node 이고 첫째는 부모가 세대이거나 루트인 node 다.
    """

    generation_no: Optional[int]
    nodes: Tuple[int, ...]

    def chosen_no(self) -> int:
        return self.nodes[-1]

    def chain(self) -> Tuple[int, ...]:
        """머리의 세대까지 붙인 사슬(위 → 아래)."""
        if self.generation_no is None:
            return self.nodes
        return (self.generation_no, *self.nodes)


def chosen_recent(
    material: Iterable[int], qualifies: Callable[[int], bool], count: int,
) -> Tuple[Tuple[int, ...], int]:
    """최근순 재료에서 조건에 맞는 node 를 중복 없이 *count* 개까지 — (고른 것, 훑은 수)."""
    picked: List[int] = []
    seen: Set[int] = set()
    scanned = 0
    for item_no in material:
        if len(picked) >= count:
            break
        scanned += 1
        if item_no in seen:
            continue
        seen.add(item_no)
        if qualifies(item_no):
            picked.append(item_no)
    return tuple(picked), scanned


def chosen_from_store(
    read_recent: Callable[[int], Sequence[int]],
    qualifies: Callable[[int], bool],
    count: int,
    first_limit: int = FIRST_STORE_READ,
) -> Tuple[Tuple[int, ...], int]:
    """판 기록을 차례로 넓혀 읽어 *count* 개가 차거나 기록이 끝날 때까지 고른다.

    *read_recent(limit)* 는 판의 birth 가 가장 최근인 node 부터 중복 없이 *limit* 개를
    준다(:meth:`~lncontext.body.item_store.ItemStore.recent_birth_nos`). 돌려준 수가
    *limit* 보다 적으면 기록이 끝난 것이다.
    """
    limit = max(1, first_limit)
    while True:
        material = tuple(read_recent(limit))
        picked, scanned = chosen_recent(material, qualifies, count)
        if len(picked) >= count or len(material) < limit:
            logger.debug(
                "recent map material — store writes read %d (limit %d), picked %d",
                len(material), limit, len(picked),
            )
            return picked, scanned
        limit *= 2


def without_ancestors(
    chosen: Sequence[int], ancestors_of: Callable[[int], Sequence[int]],
) -> Tuple[int, ...]:
    """고른 node 가 다른 고른 node 의 조상이면 빼고 아래 것만 남긴다(차례는 그대로)."""
    covered: Set[int] = set()
    picked = set(chosen)
    for item_no in chosen:
        covered.update(one for one in ancestors_of(item_no) if one in picked)
    kept = tuple(one for one in chosen if one not in covered)
    if len(kept) < len(chosen):
        logger.debug(
            "recent map — ancestors of other chosen nodes dropped: %s",
            sorted(covered),
        )
    return kept


def route_of(
    item_no: int,
    ancestors_of: Callable[[int], Sequence[int]],
    is_generation: Callable[[int], bool],
    root_no: int,
) -> Route:
    """현재 부모 축을 따라 올라가 부모가 세대이거나 루트인 node 까지 — 머리에 세대 번호."""
    nodes: List[int] = [item_no]
    for ancestor in ancestors_of(item_no):
        if ancestor == root_no:
            return Route(None, tuple(reversed(nodes)))
        if is_generation(ancestor):
            return Route(ancestor, tuple(reversed(nodes)))
        nodes.append(ancestor)
    # 루트에 닿지 못한 사슬 — 간선이 끊긴 구조 위배다. 경로는 닿은 데까지로 선다.
    logger.error(
        "structural violation — node %d has no path to the root on the current-parent "
        "axis: route kept as %s", item_no, tuple(reversed(nodes)),
    )
    return Route(None, tuple(reversed(nodes)))


def forest_lines(
    routes: Sequence[Route], line_of: Callable[[int], str],
) -> List[str]:
    """경로들을 한 숲으로 — 같은 조상은 한 번만, 들여쓰기가 깊이를 나른다.

    차례는 처음 나타난 차례다: 가장 최근 경로의 머리가 먼저 서고, 뒤 경로가 이미 선
    조상을 지나면 그 조상 아래에 붙는다.
    """
    children: Dict[Optional[int], List[int]] = {None: []}
    for route in routes:
        parent: Optional[int] = None
        for item_no in route.chain():
            siblings = children.setdefault(parent, [])
            if item_no not in siblings:
                siblings.append(item_no)
            children.setdefault(item_no, [])
            parent = item_no
    lines: List[str] = []

    def walk(parent: Optional[int], depth: int) -> None:
        for item_no in children.get(parent, ()):
            lines.append(INDENT * depth + line_of(item_no))
            walk(item_no, depth + 1)

    walk(None, 0)
    return lines


def packed_routes(
    routes: Sequence[Route], line_of: Callable[[int], str], max_chars: int,
) -> Tuple[Tuple[Route, ...], str]:
    """가장 최근 경로부터 통째로 담는다 — (담은 경로, 숲 문면).

    경로를 중간에서 자르지 않는다. 다음 경로를 더한 숲이 예산을 넘으면 거기서 멈춘다
    — 덜 최근 경로가 더 최근 경로를 건너뛰어 실리지 않게.
    """
    shown: List[Route] = []
    text = ""
    for route in routes:
        candidate = "\n".join(forest_lines((*shown, route), line_of))
        if len(candidate) > max_chars:
            break
        shown.append(route)
        text = candidate
    return tuple(shown), text


__all__ = [
    "FIRST_STORE_READ",
    "MAP_RECENT_WRITE_COUNT",
    "Route",
    "chosen_from_store",
    "chosen_recent",
    "forest_lines",
    "packed_routes",
    "route_of",
    "without_ancestors",
]
