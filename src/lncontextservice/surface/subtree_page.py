"""SubtreePage — get_subtree 한 페이지를 글자 예산 안에 담는다.

열거(:class:`~lncontext.body.hierarchy_traversal.HierarchyTraversal`)를 위치
*start* 부터 당기며 행을 하나씩 얹고, **직렬화한 답**이 ``char_max`` 를 넘기 직전의
행 경계에서 페이지를 닫는다. 행을 쪼개지 않는다. 페이지마다 적어도 한 행은 싣는다
— 큰 행은 생략 사실과 재조회 경로를 남겨 축약한다.

★**재는 대상은 이 문의 결과(result) 한 벌**이다 — 봉투(ok·notices)는 문마다 같은
몫이라 예산 밖이다. 얹는 동안은 행·잘림 번호·층 절·이상 표식의 증분을 보수적으로
더하고(좌표 자리에는 가장 긴 좌표의 길이를 미리 잡는다), 닫은 뒤 실제 직렬화로
한 번 더 재서 넘치면 뒤의 행을 덜어 낸다 — 추정이 틀려도 예산이 거짓말을 하지 않는다.

답의 끝:

- 열거를 다 걸었고 노드 상한이 자르지 않았다 → ``complete_flag`` 참.
- 글자 예산이 페이지를 닫았다 → 거짓 · ``stop_reason_tag`` ``char_max_reached`` ·
  ``next_cursor_text``(다음 위치의 봉인 좌표).
- 열거를 다 걸었으나 노드 상한이 잘랐다 → 거짓 · ``node_max_reached`` · **좌표
  없음**: 노드 상한은 열거 전체의 상한이라 이을 곳이 없다(``truncated_nos`` 가 못 본
  가지를 가리킨다 · 더 보려면 그 번호를 기점으로 새로 부른다).

이 모듈은 봉인을 모른다 — 위치를 좌표 문자열로 바꾸는 함수(*seal*)를 받는다.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Dict, List, Optional, Set

from lncontext.body.hierarchy_traversal import HierarchyStep, HierarchyTraversal
from lncontext.body.reliability_levels import ReliabilityLevels
from lncontext.interface_text import (
    STOP_CHAR_MAX_REACHED,
    STOP_NODE_MAX_REACHED,
)
from lncontextservice.surface.response_wire import hierarchy_dict, hierarchy_row_dict
from lncontextservice.surface.subtree_page_budget import fit_page

logger = logging.getLogger(__name__)

# 봉투 추정의 여유 — 행 수·훑은 수의 자릿수가 페이지 안에서 느는 몫.
_ENVELOPE_SLACK = 64
# 가장 긴 좌표를 재기 위한 위치 — 실제 위치가 이 자릿수를 넘을 일이 없다.
_WIDEST_POSITION = 10**15


def _size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def subtree_page(
    traversal: HierarchyTraversal,
    start: int,
    char_max: int,
    seal: Callable[[int], str],
    levels: ReliabilityLevels,
    work: Optional[Callable[[int], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """위치 *start* 부터 한 페이지 — 결과 dict(wire 꼴) 하나.

    *levels* 는 행마다 싣는 신뢰 값의 조회다 — 행 크기 추정도 같은
    직렬화를 재므로 그 칸까지 예산에 든다.
    """
    widest = hierarchy_dict(traversal.report(()), levels, work)
    widest.update(
        complete_flag=False,
        next_cursor_text=seal(_WIDEST_POSITION),
        stop_reason_tag=STOP_CHAR_MAX_REACHED,
    )
    used = _size(widest) + _ENVELOPE_SLACK
    taken: List[HierarchyStep] = []
    rows_taken = 0
    stop_position = None
    seen_tags: Set[str] = set()
    for step in traversal.steps(start):
        extra = sum(
            _size({"node_no": step.item_no, "anomaly_tag": mark}) + 1
            for mark in step.anomalies
        )
        if step.row is not None:
            extra += _size(hierarchy_row_dict(step.row, levels, work)) + 1
            if step.row.truncated_by is not None:
                extra += len(str(step.row.item_no)) + 1
            if step.row.stage_tag not in seen_tags:
                extra += _size(step.row.stage_tag) + 1
        if rows_taken and used + extra > char_max:
            stop_position = step.position
            break
        taken.append(step)
        used += extra
        if step.row is not None:
            rows_taken += 1
            seen_tags.add(step.row.stage_tag)

    payload = _payload(traversal, taken, stop_position, seal, levels, work)
    while _size(payload) > char_max and rows_taken > 1:
        last_row = max(
            index for index, step in enumerate(taken) if step.row is not None
        )
        stop_position = taken[last_row].position
        taken = taken[:last_row]
        rows_taken -= 1
        logger.debug(
            "subtree page — estimate overshot, row at position %d moves to "
            "the next page",
            stop_position,
        )
        payload = _payload(traversal, taken, stop_position, seal, levels, work)
    fit_page(payload, char_max)
    size = _size(payload)
    logger.debug(
        "subtree page — origin %d, positions %d..%d, rows %d, %d chars of "
        "%d, complete %s, stop %r",
        traversal.origin(),
        start,
        start + len(taken),
        rows_taken,
        size,
        char_max,
        payload["complete_flag"],
        payload.get("stop_reason_tag"),
    )
    return payload


def _payload(
    traversal: HierarchyTraversal,
    taken: List[HierarchyStep],
    stop_position: Any,
    seal: Callable[[int], str],
    levels: ReliabilityLevels,
    work: Optional[Callable[[int], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    payload = hierarchy_dict(traversal.report(taken), levels, work)
    if stop_position is not None:
        payload["complete_flag"] = False
        payload["stop_reason_tag"] = STOP_CHAR_MAX_REACHED
        payload["next_cursor_text"] = seal(stop_position)
    elif traversal.budget_cut():
        payload["complete_flag"] = False
        payload["stop_reason_tag"] = STOP_NODE_MAX_REACHED
    else:
        payload["complete_flag"] = True
    return payload
