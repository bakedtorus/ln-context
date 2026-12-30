"""response_wire — 값객체 → **직렬화 가능한 dict** («표면별 입출력 계약»).

경계 규약(계승 mcp_server의 그 규약 그대로): wire의 dict는 **명시적 serialize
seam**이다 — 코딩표준의 «완전 은닉»에 대한 선언된 예외이고, 그래서 한 자리에
모아 둔다. 로직은 값객체가 쥐고 이 모듈은 **옮기기만** 한다(Tell-Don't-Ask):
여기서 새 판단을 하거나 문장을 지어내면 같은 사실이 두 곳에서 계산된다.

네 규율:

1. **계산하지 않는다.** 술어(``is_withdrawn``·``was_revised``)는 값객체가 답한
   그대로 싣는다.
2. **조용히 빼지 않는다 = 사유를 반드시 싣는다.** 못 실은 자리에는 왜 못 실었는지가
   **값으로** 서고(``body_state``·인용 7상태), 그 칸은 :func:`_dense` 도 못 뺀다 —
   값이 늘 차 있기 때문이다(«조용한 폴백 금지»).

   ★그러나 **«해당 없음»의 기본값은 키째 뺀다**(2026-08-14). 원래 이 자리는 «키의
   부재와 값의 부재가 구별되지 않는다»를 이유로 빈 값도 남겼는데, 히트마다 서는
   그 빈 값이 히트 수만큼 곱해진다는 것이 실측으로 드러났다(히트 22건의 응답에서
   키·구조가 값의 48%). 구별이 필요한 것은 **사유가 있는 부재**이고 그것은 위
   문단이 이미 지므로, 여기서 빠지는 것은 정보가 아니라 자리뿐이다.
3. **시각은 ISO 8601로 나간다**(:func:`~lncontextservice.surface.
   wire_time.time_text`). 저장과 본체는 epoch 초를 쥐고(정렬·비교가 거기서 돈다)
   그 값을 표면의 꼴로 옮기는 **변환은 이 층의 몫**이다. 시각을 받는 인자가 이미
   ISO 문자열이므로, 답이 낸 시각을 그대로 다시 물을 수 있어야 왕복이 성립한다 —
   내는 꼴과 읽는 꼴은 :mod:`~lncontextservice.surface.wire_time` 한 자리에서 나온다.
4. **문장이 없다**. 옛 wire는 값객체가 지은 한 줄들(경계의 진술·사건의
   문면·본문 탑재의 사유)을 그대로 실었는데, 그 줄들이 나르던 사실은 전부 이미 칸
   이거나 칸이 될 값이었다. 실행 시점의 답은 값이고, 그 값의 뜻은 도구 설명이
   수명에 한 번 나른다.
5. **node가 실리는 자리는 신뢰 수준을 함께 싣는다**. stage에
   선언된 수준이 있으면 ``reliability_level_tag`` 를, 그 수준이 unconfirmed이면
   확정판 번호 ``adopted_by_nos`` 를 싣는다. 수준과 번호의 계산은 본체
   (:class:`~lncontext.body.reliability_levels.ReliabilityLevels`)가 하고, 이 모듈은
   그 조회를 명시 인자로 받아 답을 옮긴다. stage를 싣지 않던 자리는 ``stage_tag``
   도 함께 싣는다.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Set, Tuple

from lncontext.archive.archive_manifest import ArchiveManifest, rows_by_table
from lncontext.body.changelog_groups import ChangelogGroup
from lncontext.body.companion_citation import CompanionCitation
from lncontext.body.companion_state import CompanionState
from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.confrontation_plan import SECTION_OPEN_REFLECTION, SECTION_SIBLING, SECTION_UPSTREAM
from lncontext.body.confrontation_result import ConfrontationResult
from lncontext.body.graph_edge_row import GraphEdgeRow
from lncontext.body.graph_result import GraphResult
from lncontext.body.hierarchy_report import HierarchyReport
from lncontext.body.waiting_work_view import READY_ROWS_SHOWN
from lncontext.body.hierarchy_row import HierarchyRow
from lncontext.body.history_event import HistoryEvent
from lncontext.body.node_index import node_index, node_indexes
from lncontext.body.history_track import HistoryTrack
from lncontext.body.item_companion import ItemCompanion
from lncontext.body.map_prose import MapProse
from lncontext.body.node_mark import NodeMark
from lncontext.body.number_ranges import folded
from lncontext.body.overview_card import OverviewCard
from lncontext.body.structured_specs import spec_of
from lncontext.body.pinpoint_entry import (
    ABSENT,
    DELETED,
    PRESENT,
    PinpointEntry,
)
from lncontext.body.pinpoint_report import PinpointReport
from lncontext.body.read_rejection import ReadRejection
from lncontext.body.recall_report import RecallReport
from lncontext.body.recency_report import RecencyReport
from lncontext.body.recency_row import RecencyRow
from lncontext.body.reflection_axis import CarriedAxes
from lncontext.body.refusal import Refusal
from lncontext.body.register_outcome import RegisterOutcome
from lncontext.body.reliability_levels import ReliabilityLevels
from lncontext.body.waiting_work_view import WaitingWorkReport
from lncontext.body.work_queries import NextWorkRow, NodeWorkState, ReadyRow, WaitingGroup
from lncontext.body.reliability_mark import ReliabilityMark
from lncontext.body.reserve_outcome import ReserveOutcome
from lncontext.body.todo_entry import TodoEntry
from lncontext.body.todo_report import TodoReport
from lncontext.body.version_snapshot import VersionSnapshot
from lncontext.body.write_rejection import WriteRejection
from lncontext.interface_text import BODY_WHOLE, PRIORITY_NORMAL, TOOL_GET_UPSTREAM_REPORT, WORK_STATE_NOT_WORK
from lncontext.render.section_quotation import SectionQuotation
from lncontextservice.surface.confrontation_dressing import SectionRow
from lncontextservice.surface.refusal_manual import MANUAL_KEY, case_paragraph
from lncontextservice.surface.surface_rejection import SurfaceRejection
from lncontextservice.surface.wire_time import time_text

_LOG = logging.getLogger(__name__)


def _wire_size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def _share_parent_summaries(
    payload: Dict[str, Any], rows: Sequence[Dict[str, Any]],
) -> None:
    """같은 부모의 동일 요약만 공유한다. 원본 객체는 건드리지 않는다."""
    groups: Dict[int, list[Dict[str, Any]]] = {}
    for row in rows:
        parent = row.get("current_parent_no", row.get("parent_no"))
        if parent is not None:
            groups.setdefault(parent, []).append(row)
    shared: Dict[str, str] = {}
    folded_rows: list[Dict[str, Any]] = []
    for parent, members in groups.items():
        summaries = [row.get("parent_summary_text") for row in members]
        summary = summaries[0]
        # Missing or conflicting text must never inherit another row's value.
        if len(members) >= 2 and summary and all(s == summary for s in summaries):
            shared[str(parent)] = summary
            folded_rows.extend(members)
    if not shared:
        return
    removed = sum(
        _wire_size({"parent_summary_text": row["parent_summary_text"]}) - 1
        for row in folded_rows
    )
    added = _wire_size({"parent_summaries_by_no": shared}) - 1
    if added >= removed:
        return
    payload["parent_summaries_by_no"] = shared
    for row in folded_rows:
        del row["parent_summary_text"]
    _LOG.debug(
        "Shared parent summaries: rows=%d saved_chars=%d",
        len(folded_rows), removed - added,
    )


def _share_ancestors(payload: Dict[str, Any]) -> None:
    """전체 행의 공통 접두부 + 행별 접미부로 원래 순서를 복원한다."""
    rows = payload["entries"]
    if len(rows) < 2:
        return
    common = list(rows[0]["ancestor_summary_texts"])
    for row in rows[1:]:
        length = 0
        for left, right in zip(common, row["ancestor_summary_texts"]):
            if left != right:
                break
            length += 1
        del common[length:]
        if not common:
            return
    suffixes = [row["ancestor_summary_texts"][len(common):] for row in rows]
    removed = sum(_wire_size(row["ancestor_summary_texts"]) for row in rows)
    added = sum(_wire_size(suffix) for suffix in suffixes)
    added += _wire_size({"shared_ancestor_summary_texts": common}) - 1
    if added >= removed:
        return
    payload["shared_ancestor_summary_texts"] = common
    for row, suffix in zip(rows, suffixes):
        row["ancestor_summary_texts"] = suffix
    _LOG.debug("Shared ancestors: rows=%d saved_chars=%d", len(rows), removed - added)

# ---------------------------------------------------------------- 거절 셋


def refusal_dict(refusal: Refusal) -> Dict[str, Any]:
    """거절 하나 — 코드 한 칸과 그 코드의 값들, 그리고 그 경우의 대처법 문단.

    거절을 응답 꼴로 바꾸는 자리는 여기 하나다. 대처법 문단은 잎 :mod:`~lncontextservice.surface.refusal_manual` 이
    경우 이름으로 카탈로그에서 꺼내 준다 — 아래 한 줄을 빼면 거절은 값만 싣는다. 경우 이름은 싣지 않는다.
    """
    return {**refusal.as_dict(), MANUAL_KEY: case_paragraph(refusal.case)}


def _refusals_dict(
    surface: str, refusals: Sequence[Refusal]
) -> Dict[str, Any]:
    """거절 응답의 **한 꼴** — 어느 문인가와 거절들뿐이다.

    ★문장 칸이 없다: 조건의 산문은 도구 설명이 한 번 나르고, 여기 실리는 것은
    이 호출에서 그 조건이 어떤 값으로 나타났는가뿐이다. 코드 목록도 따로 싣지
    않는다 — 거절마다 코드가 이미 서 있어 목록은 그 값의 두 번째 사본이다.
    """
    return {
        "tool": surface,
        "faults": [refusal_dict(one) for one in refusals],
    }


def write_rejection_dict(rejection: WriteRejection) -> Dict[str, Any]:
    """쓰기 거절 — **전수**를 싣는다(검증 실패 보고 = 전수 수집).

    첫 위반만 실으면 부르는 쪽이 왕복을 반복하고, 그 왕복마다 다른 사유가
    나온다 — 무엇이 잘못됐는지의 전체 모양이 영영 안 보인다.
    """
    return _refusals_dict(rejection.surface(), rejection.refusals())


def read_rejection_dict(rejection: ReadRejection) -> Dict[str, Any]:
    """읽기 표면의 거절 — 하나짜리(좌표·어휘는 서로 배타적이다)."""
    return _refusals_dict(rejection.surface(), (rejection.refusal(),))


def surface_rejection_dict(rejection: SurfaceRejection) -> Dict[str, Any]:
    """형식층·wire 층의 거절 — 요청이 계약의 꼴이 아닐 때."""
    return _refusals_dict(rejection.surface(), (rejection.refusal(),))


# ------------------------------------------------------------ 항목 한 벌


def _carriage(quotation: SectionQuotation) -> Dict[str, Any]:
    """본문 탑재의 값들 — 히트 줄과 인용 줄이 **같은 칸 이름**을 쓴다.

    두 자리가 각자 이름을 쥐면 받는 쪽이 «이 글이 얼마나 실렸나»를 자리마다 다른
    파서로 읽는다. 상태가 빈 자리(인용 층이 안 돌았거나, 사유를 인용 줄의 상태
    칸이 이미 말한 자리)는 :func:`_dense` 가 상태를 뺀다.
    전문은 본문이 길이를 이미 나르므로 길이 두 칸만 생략한다.
    다른 탑재 상태의 길이와 판·운반 좌표는 그대로 남긴다.

    ★**미상은 0이 아니다**: ``body_chars_shown`` 은 실제로 실린
    글자 수라 안 실은 자리에서도 0으로 선다. ``body_chars_total`` 은 값객체가
    길이를 알 때만 싣고, 모르면 키째 뺀다 — 0을 세우면 예산·접힘으로 안 실은
    본문이 실제로 빈 본문과 한 값이 된다.
    """
    payload = {
        "body_state": quotation.state(),
        "revision_ordinal": quotation.revision_ordinal(),
        "body_carrier_no": quotation.carrier_no(),
    }
    if quotation.state() != BODY_WHOLE:
        payload["body_chars_shown"] = quotation.chars_shown()
        total = quotation.chars_total()
        if total is not None:
            payload["body_chars_total"] = total
    return payload


def _reliability(mark: Optional[ReliabilityMark]) -> Dict[str, Any]:
    """신뢰 값 두 칸 — 수준이 없으면 둘 다 없고, 확정판 번호가 비면 그 칸만 없다.

    칸이 없으면 «수준이 정해지지 않았다»이지 «가장 낮다»가 아니다.
    """
    if mark is None:
        return {}
    payload: Dict[str, Any] = {"reliability_level_tag": mark.level_tag}
    if mark.adopted_by_nos:
        payload["adopted_by_nos"] = list(mark.adopted_by_nos)
    return payload


def _staged(
    item_no: int, levels: ReliabilityLevels, stage_tag: Optional[str] = None
) -> Dict[str, Any]:
    """stage를 싣지 않던 자리의 두 묶음 — ``stage_tag`` 와 신뢰 값.

    *stage_tag* 를 주지 않으면 번호에서 읽는다(삭제된 node도 마지막 태그가 남는다).
    """
    stage = levels.stage_of(item_no) if stage_tag is None else stage_tag
    payload: Dict[str, Any] = {} if stage is None else {"stage_tag": stage}
    payload.update(_reliability(levels.mark(item_no, stage)))
    return payload


def citation_dict(citation: CompanionCitation) -> Dict[str, Any]:
    """인용 동반 하나 — 7상태 중 무엇인지가 **항상** 실린다(빈 칸 금지).

    상태는 :func:`_dense` 가 빼지 못한다 — 값이 늘 차 있기 때문이고, 그것이
    «조용한 빈 자리 금지»가 요구하는 전부다. 판 서수는 ``cited_revision_ordinal``
    이 이미 답하므로 탑재 값에서는 뺀다(같은 값의 두 번째 사본이다).

    ★**unconfirmed 수준의 인용은 다른 꼴이다**: 본문도 탑재 칸도
    상태도 없이 번호·요지·stage·수준·확정판 번호만 싣는다 — 그 node는 근거도
    결정도 아닌 원천이라, 읽는 쪽은 번호로 하나씩 파 보거나 확정판으로 간다.
    """
    if citation.is_summary_only():
        return _dense(
            {
                "cited_no": citation.target_no,
                "summary_text": citation.gist,
                "stage_tag": citation.stage_tag,
                **_reliability(citation.reliability),
            }
        )
    carriage = _carriage(citation.quotation)
    carriage.pop("revision_ordinal")
    return _dense(
        {
            "cited_no": citation.target_no,
            "cited_revision_ordinal": citation.target_ordinal,
            "stage_tag": citation.stage_tag,
            **_reliability(citation.reliability),
            "state_tag": citation.state,
            "text": citation.text(),
            **carriage,
            "partial_flag": citation.is_partial(),
        }
    )


def state_dict(
    state: CompanionState,
    *,
    include_links: bool = True,
    include_related: bool = False,
) -> Dict[str, Any]:
    """상태의 기본값은 생략하고 실질 값과 번호 0은 남긴다.

    *include_links* 가 참이면 계보·이력 이웃 번호 네 칸(cited·citing·child·predecessor)과 ``grounds_of`` 를
    node index(번호 + 상태 글자)로 그린다. 단순 평가 연결 ``related_nos`` 는
    *include_links* 와 *include_related* 가 모두 참일 때만 싣고, ``get_nodes`` 기본에서는 생략한다.
    상태는 핀포인트가 묶음 한 벌로 읽어 실은 값이고, 모르는 번호는 번호만 낸다.
    """

    def indexed(numbers: Sequence[int]) -> List[str]:
        return node_indexes(numbers, state.neighbour_states.get)

    payload: Dict[str, Any] = {
        "born_parent_no": state.born_parent,
        "current_parent_no": state.current_parent,
        "migrated_flag": state.has_migrated(),
        # 이름표는 ``migration_reason_text`` 였으나 값이 **번호 둘**이라 꼴을
        # 속이지 않는 이름으로 간다(이력 사건의 같은 칸과 한 이름이다).
        "migration_reason_nos": (
            None
            if state.migration_ground is None
            else list(state.migration_ground)
        ),
        "superseded_flag": state.is_withdrawn(),
        "successor_no": state.successor_no,
        "supersession_reason_no": state.supersession_knot,
        "revised_flag": state.was_revised(),
        "revision_count": state.revision_count,
        "latest_captured_time": _time_or_none(state.latest_captured_at),
        "latest_reason_no": state.latest_knot_ref,
        "verdict_tag": state.disposition,
        "complements": list(state.complements),
        "followup_nos": list(state.followup_nos),
    }
    if include_links:
        # 이 node를 근거로 선 대체들 — 리뷰어가 어느 이행을 리뷰하는지 읽는다. 대면 히트는 싣지 않는다.
        payload["grounds_of"] = [
            {"target_no": target, "successor_no": successor}
            for target, successor in state.neighbours.grounds_of
        ] or None
        # 관계 그래프 이웃 번호 — 자르지 않고 본문 없이 번호만.
        payload["cited_nos"] = indexed(state.neighbours.cited_nos)
        payload["citing_nos"] = indexed(state.neighbours.citing_nos)
        if include_related:
            # related 연결 — 방향이 없다. get_nodes 기본에서는 생략한다.
            payload["related_nos"] = indexed(state.neighbours.related_nos)
        payload["child_nos"] = indexed(state.neighbours.child_nos)
        payload["predecessor_nos"] = indexed(state.neighbours.predecessor_nos)
    return _dense(payload)


def _time_or_none(at: Optional[float]) -> Optional[str]:
    """시각이 있으면 ISO 문자열, 없으면 ``None``(:func:`_dense` 가 키째 뺀다)."""
    return None if at is None else time_text(at)


def _dense(payload: Dict[str, Any]) -> Dict[str, Any]:
    """**«없음»을 말하는 데 키 이름이 들 이유가 없다** — 빈 값은 키째 뺀다.

    ★«조용한 빈 문자열 금지»와 어긋나지 않는다: 그 규율이 막는 것은
    **못 실은 사실을 말하지 않는 것**이고, 사유는 사유의 칸이 진다(본문이 비면
    ``body_state`` 가 왜 비었는지 말한다). 여기서 빠지는 것은 사유가 아니라
    «해당 없음»을 뜻하는 기본값뿐이다 — 그것을 키와 함께 실으면 히트마다 정보
    0인 자리가 서고, 그 0이 히트 수만큼 곱해진다(2026-08-14 실측: 히트 22건의
    응답에서 키·구조가 값의 48%).

    ``0`` 은 빼지 않는다 — 루트가 항목 0이라 «없음»이 아니다. ``False`` 는
    뺀다: 서술의 기본 상태라 참일 때만 말하면 족하다.
    """
    return {
        key: value
        for key, value in payload.items()
        if not (value is None or value is False or value == "" or value == [])
    }


def companion_dict(
    companion: ItemCompanion,
    *,
    include_links: bool = True,
    include_related: bool = False,
) -> Dict[str, Any]:
    """항목 한 벌 — 가벼운 꼴이 바닥이고 상태는 **그 위에 얹힌다**.

    ``node_state`` 키는 상태 꼴에서만 채워진다. 두 꼴이 같은 바닥을 쓰므로 받는
    쪽이 꼴마다 다른 파서를 갖지 않는다.

    ★이름표의 ``state → state_tag`` 는 **낱말 하나짜리 상태 칸**의
    것이다(계층 한 줄·인용 상태). 이 자리는 상태 **한 벌**이 통째로 앉는 자리라
    ``_tag`` 접미가 꼴을 속인다 — 그래서 객체임을 말하는 이름으로 간다.
    """
    payload: Dict[str, Any] = {
        "node_no": companion.item_no,
        "summary_text": companion.gist,
        "body_text": companion.text(),
        **_carriage(companion.body),
        "stage_tag": companion.stage_tag,
        **_reliability(companion.reliability),
        "current_parent_no": companion.current_parent,
        "parent_summary_text": companion.parent_gist,
        "parent_state": companion.parent_state,
        "citations": [citation_dict(one) for one in companion.citations],
        "origin_tag": companion.origin,
        "notices": [one.as_dict() for one in companion.notices],
    }
    dense = _dense(payload)
    if companion.state is not None:
        state = state_dict(
            companion.state,
            include_links=include_links,
            include_related=include_related,
        )
        # 같은 부모만 상속으로 표현한다. 다른 부모를 뜻하는
        # null은 명시해야 바깥 번호를 잘못 상속하지 않는다.
        if companion.state.current_parent == companion.current_parent:
            state.pop("current_parent_no", None)
        else:
            state["current_parent_no"] = companion.state.current_parent
        dense["node_state"] = state
    return dense


# ------------------------------------------------------------ 조망 카드


def card_dict(card: OverviewCard, levels: ReliabilityLevels) -> Dict[str, Any]:
    """조망 카드 한 장 — 부모 한 줄 + 구성원들의 (번호·요지).

    ★**카드 0장이면 이 함수가 아예 안 불린다**: 빈 배열은 :func:`_dense` 가
    키째 빼므로 카드 칸의 부재가 곧 «카드 층이 없다»이다.
    """
    return _dense(
        {
            "parent_no": card.parent_no,
            "parent_summary_text": card.parent_gist,
            "members": [
                _dense(
                    {
                        "node_no": member.item_no,
                        "summary_text": member.gist,
                        **_staged(member.item_no, levels),
                        "close_basis": member.close_basis,
                    }
                )
                for member in card.members
            ],
        }
    )


def _carded(cards: Sequence[OverviewCard]) -> frozenset[int]:
    """카드가 데려간 번호들 — 같은 번호를 번호 행으로 또 세우지 않는다."""
    return frozenset(
        item_no for card in cards for item_no in card.numbers()
    )


# ------------------------------------------------------------ 지도 산문


def map_dict(prose: MapProse) -> Dict[str, Any]:
    """지도 한 편 — 덮은 번호들 + 산문 문면.

    ★**접힌 편은 번호만 남는다**: 같은 수명에 이미 실린 산문은 문면이 비고,
    :func:`_dense` 가 빈 문면을 키째 빼므로 그 편은 «번호만 든 편»으로 나간다 —
    그 자리에 무엇이 있었는지를 받는 쪽이 번호로 되짚는다.

    ★**성질 고지는 여기 없다**: «이 편은 안내판이지 내용의 정본이 아니다·과녁은
    원문 번호»는 편마다 글자 하나까지 같아 **도구 설명이 한 번 나른다**.
    """
    return _dense({"node_nos": list(prose.numbers), "text": prose.text})


def _carried_body(
    companion: Optional[ItemCompanion], item_no: int, already: Sequence[int], apart: Set[int]
) -> bool:
    """카드·산문이 덮은 히트라도 본문을 실었으면 줄로 선다 — 조립이 그 본문을 수명 장부에 이미 적었다."""
    return companion is not None and item_no not in already and item_no not in apart and companion.carries_body()


def _mapped(maps: Sequence[MapProse]) -> frozenset[int]:
    """지도 산문이 덮은 번호들 — 카드와 같은 이유로 번호 행을 또 세우지 않는다."""
    return frozenset(
        item_no for prose in maps for item_no in prose.numbers
    )


# ------------------------------------------------------------ 쓰기 셋


def hit_dict(
    hit: ConfrontationHit,
    dressed: Optional[ItemCompanion],
    levels: ReliabilityLevels,
) -> Dict[str, Any]:
    """대면 히트 하나 — 검색이 안 사실 + Companion이 예산 안에서 뜬 본문.

    *dressed* 가 없으면(예산 밖·현행이 아님) 본문 자리는 비고 **왜 비었는지**가
    ``notices`` 로 나간다 — 조용한 빈 문자열이 되지 않는다.
    """
    payload: Dict[str, Any] = {
        "node_no": hit.item_no,
        "summary_text": hit.gist,
        "stage_tag": hit.stage_tag,
        **_reliability(
            levels.mark(hit.item_no, hit.stage_tag)
            if dressed is None
            else dressed.reliability
        ),
        "current_parent_no": hit.current_parent,
        "origin_tag": hit.similarity_ground,
        # 닫혔으면 그 근거 — 초안 대면만 채우고 recall은 비어 키가 없다.
        "close_basis": hit.close_basis,
    }
    if dressed is None:
        return _dense(payload)
    payload["body_text"] = dressed.text()
    payload.update(_carriage(dressed.body))
    payload["parent_summary_text"] = dressed.parent_gist
    payload["parent_state"] = dressed.parent_state
    payload["citations"] = [citation_dict(one) for one in dressed.citations]
    payload["notices"] = [one.as_dict() for one in dressed.notices]
    dense = _dense(payload)
    if dressed.state is not None:
        # 대면 히트는 연결번호 배열을 생략하고 상태 메타만 싣는다.
        state = state_dict(dressed.state, include_links=False)
        if dressed.state.current_parent == hit.current_parent:
            state.pop("current_parent_no", None)
        else:
            state["current_parent_no"] = dressed.state.current_parent
        dense["node_state"] = state
    return dense


def section_row_dict(row: SectionRow, levels: ReliabilityLevels) -> Dict[str, Any]:
    """계층 대면의 내용 줄 하나 — 요지 줄이고, 위 칸의 둘만 본문을 입는다.

    닫혔으면 ``close_basis`` 를 싣는다. 위치는 이 줄이 아니라 번호 열이 나른다.
    """
    hit = row.hit
    payload: Dict[str, Any] = {
        "node_no": hit.item_no,
        "summary_text": hit.gist,
        "stage_tag": hit.stage_tag,
        **_reliability(levels.mark(hit.item_no, hit.stage_tag)),
        "close_basis": hit.close_basis,
    }
    if row.companion is not None:
        payload["body_text"] = row.companion.text()
        payload.update(_carriage(row.companion.body))
    return _dense(payload)


def unconfirmed_hit_dict(
    hit: ConfrontationHit, levels: ReliabilityLevels
) -> Dict[str, Any]:
    """unconfirmed 수준의 히트 하나 — 본문·인용 없이 번호·요지·stage·수준.

    본문은 읽는 쪽이 번호로 하나씩 파 보고, 확정판은 ``adopted_by_nos`` 가 가리킨다.
    """
    return _dense(
        {
            "node_no": hit.item_no,
            "summary_text": hit.gist,
            "stage_tag": hit.stage_tag,
            **_reliability(levels.mark(hit.item_no, hit.stage_tag)),
            "current_parent_no": hit.current_parent,
            "close_basis": hit.close_basis,
        }
    )


# ★ 접힘의 총론과 스코프·질의의 반향은 **응답에서 뺐다**:
#   - 「이번 수명에 이미 제시한 번호다 — 요지·본문·자리 전부 그때 그대로라 다시
#     표기하지 않았다(그 사이 개정됐으면 히트로 다시 선다 · 전문은 핀포인트로)」
#     는 매 응답 글자 하나까지 같아 도구 설명이 한 번 나른다.
#   - ``query`` 반향은 행위자가 방금 보낸 것이다. 예약 대면에서는 그것이 요지와
#     본문 전체(질의 상한까지)라 회당 최대 900자가 되돌아가고 있었다.
#   - ``scope_sentence`` 는 경계의 진술 안에 이미 있고, 스코프가 안 걸렸으면
#     거기서도 빠진다(같은 사실을 두 자리에 두지 않는다).
#   - ``presented_numbers`` 는 **합집합이라 계산된다** — 제시 전량 = 히트의 번호
#     ∪ ``nodes_by_parent`` 의 번호 ∪ tree 칸의 위치(parent_chain의 세대 아래 · sibling_nos ·
#     open_reflection_nos) ∪ ``already_shown_nos``(해상도가 셋이 됐어도 «만난 것»의
#     전량은 여전히 합집합이다). 실린 것만 실으면 나머지는 관계가 답하고, 그
#     관계는 도구 설명이 한 번 말한다. 남기는 쪽을 «접힌 목록»으로 고른 이유는
#     받는 쪽에게 **빼기를 시키지 않기 위해서다** — 합집합은 더하는 판단이지만
#     «제시 전량에서 히트를 뺀 나머지»는 빼는 판단이고, 그쪽이 더 잘 샌다.
#     원장의 제시 집합과 R10 검증은 응답과 무관하게 그대로다.


def confrontation_dict(
    result: ConfrontationResult,
    dressed: Mapping[int, ItemCompanion],
    levels: ReliabilityLevels,
    already: Sequence[int] = (),
    cards: Sequence[OverviewCard] = (),
    maps: Sequence[MapProse] = (),
    unconfirmed: Sequence[ConfrontationHit] = (),
    sections: Optional[Mapping[str, Sequence[SectionRow]]] = None,
    states_of: Optional["NodeStatesReader"] = None,
) -> Dict[str, Any]:
    """대면 결과 — 0건이면 **경계의 진술**이 정상 응답으로 실린다.

    ★*states_of* 는 대면이 만나지 않은 번호의 상태를 한 번에 읽는 문이다 — signposts의
    번호·신뢰 표지·부모 번호가 node 인덱스로 나가려면 그 상태가 있어야 한다. 주지 않으면 그 번호들의
    상태는 결과의 히트에서만 읽고, 히트가 아닌 번호는 번호만 나간다.

    ★*already* 는 **줄을 세우지 않는다**: 그 번호의 내용은 이번 수명에 이미 이
    행위자의 컨텍스트에 있으므로 다시 표기하면 같은 것이 두 번 실린다. 제시
    집합(R10의 재료)은 그와 무관하게 전량이고 — 번호는 여전히 전량 나간다 —
    여기서 빠지는 것은 이미 준 것의 재표기뿐이다. 조용히 빠지는 것이 아니라 이
    봉투가 번호로 말한다.

    ★*cards* 가 데려간 번호도 줄을 세우지 않는다: 그 자리는
    카드가 요지·부모까지 이미 실었으므로 번호 행을 또 세우면 그 줄이 나르는
    정보가 0이다. 어느 해상도로 실렸든 번호는 제시 집합에 그대로 남는다.

    ★*maps* 도 같다: 지도 산문에 오른 번호는 그 편이 «어느 번호에
    무엇이 있는지»를 이미 말했으므로 히트 줄에서 빠진다. 편이 0이면 그 칸 자체가
    없고, 산문이 덮되 이번 검색이 못 만난 번호는 **제시 집합에 안 든다** — 조립이
    만난 것을 늘리지 않는다(제시 집합은 검색이 만난 목록 그대로다).

    ★*unconfirmed* 의 히트는 ``similar_nodes`` 에 서지 않고 ``unconfirmed_nodes``
    에 순위 그대로 선다 — 본문·인용 없이. 그 번호도 제시 집합에 든다.
    """
    apart = {hit.item_no for hit in unconfirmed}
    hidden = set(already) | _carded(cards) | _mapped(maps) | apart
    payload: Dict[str, Any] = {
        **result.boundary,
        "notices": [one.as_dict() for one in result.notices],
        "similar_nodes": [
            hit_dict(hit, dressed.get(hit.item_no), levels)
            for hit in result.hits
            if hit.item_no not in hidden or _carried_body(dressed.get(hit.item_no), hit.item_no, already, apart)
        ],
        "unconfirmed_nodes": [
            unconfirmed_hit_dict(hit, levels) for hit in unconfirmed
        ],
        "nodes_by_parent": [card_dict(card, levels) for card in cards],
        "signposts": [map_dict(prose) for prose in maps],
    }
    # 계층 대면 — 위치와 내용을 나눈다. 위 칸의 위치는 notices의
    # parent_chain이 나르고, 옆·열린 reflection 칸의 위치는 node 인덱스 배열이다. 내용은 tree
    # 칸의 줄을 칸 차례로 이은 listed_nodes 하나다. 빈 배열은 키째 빠진다.
    positions = dict(result.sections)
    if not result.cards_only:
        # 유사도 칸의 위치 열 — 히트 전부를 순위 차례로. 내용이 어느 칸에 실리든
        # (본문·카드·지도·unconfirmed·이미 보인 번호) 이 열에서는 빠지지 않는다. 결론 stage의
        # 트리 대면은 히트가 유사도가 아니라 부모의 자식이라 이 열이 없다.
        payload["similar_nos"] = result.node_indexes(hit.item_no for hit in result.hits)
    payload["sibling_nos"] = result.node_indexes(
        hit.item_no for hit in positions.get(SECTION_SIBLING, ())
    )
    payload["open_reflection_nos"] = result.node_indexes(
        hit.item_no for hit in positions.get(SECTION_OPEN_REFLECTION, ())
    )
    payload["listed_nodes"] = [
        section_row_dict(row, levels)
        for name, rows in (sections or {}).items()
        if name != SECTION_UPSTREAM
        for row in rows
    ]
    # 리뷰어 초안의 한 걸음 상류 — 위치는 축 다음 인용의 node 인덱스 시퀀스, 내용은 줄(축은
    # 본문, 인용은 요지), 답할 concept은 따로. 관계 답의 대상이 아니라서 위의 칸들과 섞지 않는다.
    payload["upstream_nos"] = result.node_indexes(hit.item_no for hit in result.upstream_hits())
    payload["upstream_nodes"] = [
        section_row_dict(row, levels) for row in (sections or {}).get(SECTION_UPSTREAM, ())
    ]
    payload["decision_fit_nos"] = result.node_indexes(
        hit.item_no for hit in result.upstream_hits() if hit.item_no in result.upstream_concepts
    )
    if already:
        # 이미 보인 것은 집합이다 — 번호 차례의 node 인덱스 배열.
        payload["already_shown_nos"] = result.node_indexes(sorted(set(already)))
    _share_parent_summaries(
        payload, payload["similar_nodes"] + payload["nodes_by_parent"],
    )
    # 번호 하나·번호 배열로 node를 가리키는 칸을 node 인덱스로 — 공유 요지가 정수
    # 부모 번호로 묶인 뒤에 바꾼다(그 표의 키는 십진 번호 그대로다).
    _index_pointers(payload, result, states_of)
    # 대면 응답의 debug 한 줄 — 위치 열마다 몇 개가 실렸는지.
    _LOG.debug(
        "confrontation response — similar_nos %d, sibling_nos %d, open_reflection_nos %d, listed_nodes %d, "
        "already_shown_nos %d",
        len(payload.get("similar_nos") or ()), len(payload["sibling_nos"]), len(payload["open_reflection_nos"]),
        len(payload["listed_nodes"]), len(payload.get("already_shown_nos") or ()),
    )
    return _dense(payload)


NodeStatesReader = Callable[[Sequence[int]], Mapping[int, Optional[str]]]


def _index_pointers(
    payload: Dict[str, Any], result: ConfrontationResult, states_of: Optional[NodeStatesReader],
) -> None:
    """대면 응답에서 node를 가리키는 표시 칸을 node 인덱스로 바꾼다.

    줄(similar_nodes·unconfirmed_nodes·listed_nodes·카드 구성원)의 ``current_parent_no`` 는 하나,
    ``adopted_by_nos`` 는 번호 차례의 집합, 카드의 ``parent_no`` 는 하나, signposts 편의 ``node_nos`` 는
    편의 차례 그대로의 시퀀스다. 상태는 결과의 히트가 아는 것을 먼저 쓰고, 나머지는 *states_of* 로 한 번에
    읽는다. ``commit_calls`` 의 인자 사본은 이 응답 밖이라 정수 그대로다.
    """
    rows = [
        *payload["similar_nodes"], *payload["unconfirmed_nodes"], *payload["listed_nodes"],
        *(member for card in payload["nodes_by_parent"] for member in card.get("members", [])),
    ]
    wanted: set[int] = set()
    for row in rows:
        wanted.update(row.get("adopted_by_nos", ()))
        if isinstance(row.get("current_parent_no"), int):
            wanted.add(row["current_parent_no"])
    wanted.update(card["parent_no"] for card in payload["nodes_by_parent"] if isinstance(card.get("parent_no"), int))
    wanted.update(number for post in payload["signposts"] for number in post.get("node_nos", ()))
    known: Dict[int, Optional[str]] = {hit.item_no: hit.node_state for hit in result.all_hits()}
    missing = sorted(number for number in wanted if number not in known)
    if missing and states_of is not None:
        known.update(states_of(missing))

    def state(number: int) -> Optional[str]:
        return known.get(number)

    for row in rows:
        if "adopted_by_nos" in row:
            row["adopted_by_nos"] = node_indexes(sorted(row["adopted_by_nos"]), state)
        if isinstance(row.get("current_parent_no"), int):
            row["current_parent_no"] = node_index(row["current_parent_no"], state(row["current_parent_no"]))
    for card in payload["nodes_by_parent"]:
        if isinstance(card.get("parent_no"), int):
            card["parent_no"] = node_index(card["parent_no"], state(card["parent_no"]))
    for post in payload["signposts"]:
        if "node_nos" in post:
            post["node_nos"] = node_indexes(post["node_nos"], state)


def reserve_dict(
    outcome: ReserveOutcome,
    dressed: Mapping[int, ItemCompanion],
    levels: ReliabilityLevels,
    already: Sequence[int] = (),
    cards: Sequence[OverviewCard] = (),
    maps: Sequence[MapProse] = (),
    registration_doors: Optional[Mapping[str, Any]] = None,
    unconfirmed: Sequence[ConfrontationHit] = (),
    sections: Optional[Mapping[str, Sequence[SectionRow]]] = None,
    states_of: Optional[NodeStatesReader] = None,
    adopted_nodes: Sequence[Mapping[str, Any]] = (),
) -> Dict[str, Any]:
    """예약 응답 — 번호·정본 대면·다음 문의 고정 계약을 한데 싣는다.

    ``commit_calls`` 는 이 직렬화 층이 만들지 않는다. 부르는 표면이 실제
    :class:`RequestShape` 에서 읽은 계약을 건네므로, 여기에는 판단도 인자 목록의
    사본도 없다.

    대면이 보인 번호는 ``similarity_report`` 의 대면 목록이 읽기로만 나른다. 확정이 답해야 할 번호 칸
    (옛 ``relation_answer_nos``)은 없다.
    """
    answer: Dict[str, Any] = {
        "draft_no": outcome.reservation_no,
        "expires_time": time_text(outcome.expires_at),
        "notices": [one.as_dict() for one in outcome.notices],
        "commit_calls": dict(registration_doors or {}),
        "similarity_report": confrontation_dict(
            outcome.confrontation,
            dressed,
            levels,
            already,
            cards,
            maps,
            unconfirmed,
            sections,
            states_of,
        ),
    }
    # 초안이 데려갈 자식들 — 밝힌 초안에만 칸이 선다.
    if adopted_nodes:
        answer["adopted_nodes"] = [dict(one) for one in adopted_nodes]
    return answer


def register_dict(
    outcome: RegisterOutcome, levels: ReliabilityLevels
) -> Dict[str, Any]:
    """등록 응답 — 확정 번호·태그 에코·누운 간선.

    ``citation_count``·``complement_count`` 는 :func:`_dense` 가 못 뺀다(0은
    빼지 않는다) — 간선이 0이라는 사실을 그 두 계수가 말하므로, 목록들이 빠져도
    «무엇이 안 눕었나»가 조용해지지 않는다.

    ★**이행 칸이 없다**: 등록은 트리를 재배선하지 않는다 — 그 계수는
    대체의 응답이 나른다.
    """
    answer = _dense(
        {
            "node_no": outcome.item_no,
            "stage_tag": outcome.stage_tag,
            **_reliability(levels.mark(outcome.item_no, outcome.stage_tag)),
            "cited_nos": list(outcome.citations_laid),
            # 대면의 related 답으로 누운 연결 — 근거 인용과 갈린 칸이다.
            "related_nos": list(outcome.related_laid),
            "sibling_complement_nos": list(outcome.complements_laid),
            "followed_up_reflection_nos": list(outcome.followed_up_laid),
            "taken_over_nos": list(outcome.taken_over_laid),
            # 한 번호일 때만 선다 — 물린 전부는 superseded_nos가 싣는다.
            "superseded_no": outcome.all_superseded()[0] if len(outcome.all_superseded()) == 1 else None,
            "superseded_nos": list(outcome.all_superseded()),
            # 밝힌 대체를 근거로 물린 확정에만 선다 — 0도 답이다.
            "migrated_children": outcome.migrated_children,
            # 그때 대상 아래 남긴 근거 가지 — 없으면 칸이 없다.
            "kept_child_no": outcome.kept_child_no,
            # 초안이 밝힌 자식을 subtree째 데려온 확정에만 선다.
            "adopted_child_nos": list(outcome.adopted_child_nos),
            "citation_count": outcome.citation_count(),
            "complement_count": outcome.complement_count(),
        }
    )
    # 완료 신고의 다음 대상 — 할 수 있는 일이 없으면 빈 목록이 그 답이라
    # _dense 밖에서 싣는다. 완료 신고가 아니면 칸이 없다.
    if outcome.next_work_rows is not None:
        answer["next_work_rows"] = [
            next_work_row_dict(row) for row in outcome.next_work_rows
        ]
    return answer


def next_work_row_dict(row: NextWorkRow) -> Dict[str, Any]:
    """다음 대상 한 행 — 번호·요지·stage·우선순위·거리."""
    return {
        "node_no": row.node_no,
        "summary_text": row.summary_text,
        "stage_tag": row.stage_tag,
        "priority_tag": row.priority_tag,
        "distance_count": row.distance_count,
    }


# ------------------------------------------------------------ 읽는 문들


def recall_dict(
    report: RecallReport, levels: ReliabilityLevels
) -> Dict[str, Any]:
    """recall 응답 — 0건도 «거절이 아니라 경계의 진술»로 나간다.

    ★**경계의 진술이 말하는 것을 구조로 다시 싣지 않는다**(설계 «같은
    사실을 두 자리에 두지 않는다»). 모집단·축어·문턱·색인 경계·질의 말·스코프·
    강등이 전부 그 문장 안에 있어서, ``counted`` 묶음과 그 곁의 낱개 칸들은
    같은 수치의 두 번째 사본이었다. ``query`` 반향도 뺀다 — 부른 쪽이 방금
    보낸 것이다.

    ★**해상도 넷이 한 봉투에 산다**: ``similar_nodes`` 는
    전문 층, ``nodes_by_parent`` 는 예산 밖 꼬리의 부모별 조망, ``signposts`` 는 카드도 못 담은
    자리의 묶음 안내판, ``node_nos`` 는 해상도와 무관한 전량이다. 카드·산문이
    데려간 번호는 ``similar_nodes`` 에서 빠지고(같은 사실을 두 자리에 두지 않는다), 0장·
    0편이면 그 칸 자체가 없다.

    ★**``already_shown_nos`` 는 대면 봉투의 그 칸과 같은 뜻이다**: 이번 수명에
    이미 준 판이라 줄을 세우지 않은 번호들이다. 꼴은 아직 범위 접기 한 줄이다 —
    대면 봉투는 node 인덱스 배열로 옮겼고, recall은 손댈 때 옮긴다.
    접힘의 총론은 도구 설명이 한 번 나른다.

    ★**unconfirmed 수준의 히트는 ``unconfirmed_nodes`` 에 따로 선다**:
    순위 그대로, 본문·인용 없이. ``similar_nodes`` 의 본문 예산은 나머지가 전부 쓴다.
    """
    payload: Dict[str, Any] = {
        **report.boundary(),
        "notices": [one.as_dict() for one in report.notices()],
        "node_nos": list(report.numbers()),
        "similar_nodes": [
            companion_dict(hit, include_links=False)
            for hit in report.listed_hits()
        ],
        "unconfirmed_nodes": [
            unconfirmed_hit_dict(hit, levels) for hit in report.unconfirmed
        ],
        "nodes_by_parent": [card_dict(card, levels) for card in report.cards],
        "signposts": [map_dict(prose) for prose in report.maps],
    }
    if report.already:
        payload["already_shown_nos"] = folded(report.already)
    _share_parent_summaries(
        payload, payload["similar_nodes"] + payload["nodes_by_parent"],
    )
    dense = _dense(payload)
    # retrieve의 두 깃발은 거짓이어도 늘 선다 — 리랭크하지 않았다는 것이 말할 것이 있는 자리다.
    boundary = report.boundary()
    for key in ("lexical_fused_flag", "reranked_flag"):
        if key in boundary:
            dense[key] = boundary[key]
    return dense


def pinpoint_entry_dict(entry: PinpointEntry) -> Dict[str, Any]:
    """삼분 응답의 한 줄 — 없는 것은 **왜 없는지**가 실린다."""
    return _dense(
        {
            "node_no": entry.item_no,
            "kind_tag": entry.kind,
            "absence_state": entry.absence_state,
            "next_tool": entry.next_tool,
            "asked_count": None if entry.asked_times == 1 else entry.asked_times,
            "folded_flag": entry.was_folded(),
            "item": (
                None
                if entry.companion is None
                else _with_structured_spec(
                    companion_dict(
                        entry.companion,
                        include_links=True,
                        include_related=False,
                    ),
                    entry.structured_spec,
                )
            ),
        }
    )


def _with_structured_spec(item: Dict[str, Any], stored: Optional[Tuple[str, str]]) -> Dict[str, Any]:
    """현행 판의 명세를 ``noun_spec`` 이나 ``concept_spec`` 1급 칸으로 — 명세 없는 node 는 칸이 없다.

    저장된 글은 잎의 규칙을 다시 지나 정규 dict 가 된다; 깨진 줄은 :class:`StructuredSpecError` 로 크게 실패한다.
    """
    if stored is None:
        return item
    kind_tag, spec_json = stored
    return {**item, f"{kind_tag}_spec": spec_of(kind_tag, spec_json).to_dict()}


def axes_dict(carried: CarriedAxes) -> Dict[str, Any]:
    """닫음 node 의 축 — 축이 없는 응답이면 아무 칸도 없다.

    ``reflection_axes`` 는 닫음 node 마다 축의 node index 를 컨셉부터 싣고, ``axis_nodes`` 는 이 응답이 본문째 나르는
    축 node 를 한 번씩 싣는다 — 같은 문맥에 이미 나간 축은 번호만 선다.
    """
    if not carried.axes:
        return {}
    return _dense({
        "reflection_axes": [
            {"node_no": node_no, "axis_nos": node_indexes(axis, carried.states.get)} for node_no, axis in carried.axes
        ],
        "axis_nodes": [
            _dense({
                "node_no": row.node_no,
                "summary_text": row.gist,
                "body_text": row.body,
                "body_state": row.body_state,
                "revision_ordinal": row.ordinal,
                "stage_tag": row.stage_tag,
            })
            for row in carried.rows
        ],
    })


def pinpoint_dict(report: PinpointReport) -> Dict[str, Any]:
    """핀포인트 응답 — **요청 번호마다 명시적으로 하나씩**.

    ★**집계 문장이 없다**: «요청 N건 → 답 M건 · 현행 x · …»는 줄들이
    이미 나르는 사실을 산문으로 한 번 더 적은 것이었다. 세는 쪽이 문장을
    파싱하지 않도록 **계수 칸**으로 선다 — 삼분의 각 건수는 줄을 세어도 같지만,
    센 값을 여기서 주면 받는 쪽이 빼기·세기를 안 한다.
    """
    payload: Dict[str, Any] = {
        "asked_count": report.asked,
        "current_count": report.count_of(PRESENT),
        "deleted_count": report.count_of(DELETED),
        "absent_count": report.count_of(ABSENT),
        "node_nos": list(report.numbers()),
        "entries": [pinpoint_entry_dict(entry) for entry in report.entries],
        **axes_dict(report.carried),
    }
    # 기본값 0만 생략한다. 다른 집계의 0과 빈 entries는 그대로다.
    if report.folded != 0:
        payload["folded_count"] = report.folded
    _share_parent_summaries(
        payload, [entry["item"] for entry in payload["entries"] if "item" in entry],
    )
    return payload


def history_event_dict(event: HistoryEvent) -> Dict[str, Any]:
    """이력 1단계의 한 줄 — 판 ⊥ 이행(남이 선 사건)이 한 축에 병합된다."""
    payload = {
        "kind_tag": event.kind,
        "at_time": time_text(event.at),
        "revision_ordinal": event.ordinal,
        "verb_tag": event.verb,
        "reason_no": event.knot_ref,
        "old_parent_no": event.old_parent,
        "new_parent_no": event.new_parent,
        # ★이름표는 이 칸도 ``reason_no`` 로 적었지만, 같은 사전에
        # 판의 근거 매듭(``reason_no``)이 이미 서 있고 이 칸은 **번호 둘**이라
        # 한 이름에 둘을 담을 수 없다. 뜻(«이 이행을 부른 대체 간선의 두 끝»)과
        # 꼴(번호 목록)을 다 지키는 이름으로 갈랐다.
        "migration_reason_nos": (
            None if event.ground is None else list(event.ground)
        ),
        # 이행의 사유(대체이행 ⊥ 재배치). 부르는 쪽이 «남이 데려간 것»과
        # «내가 옮긴 것»을 세려면 그 갈림이 칸으로 서야 한다.
        "migration_kind_tag": event.cause,
        # 재분류 판의 세 칸 — 같은 이유로 칸이 따로 나간다. «어떤 오분류가
        # 흔한가»는 옛→새 태그 쌍의 집계이므로 문장을 파싱하지 않고 세어져야
        # 하고, 사유는 자유 산문이라 애초에 파싱할 수 없다.
        "old_stage_tag": event.old_stage_tag,
        "new_stage_tag": event.new_stage_tag,
        "note_text": event.note,
        # 재배치의 사유 — 자유 산문이라 값 그대로 실린다.
        "reason_text": event.reason,
        # 저장 형태가 요구한 «왜»가 비어 있는가 — 세 자리가 각자
        # 다른 칸에 «왜»를 적으므로 그 답은 사건이 계산해 준다.
        "validation_bypassed_flag": event.validation_bypassed(),
    }
    # Blank reasons remain observable; only null and false default here.
    return {
        key: value for key, value in payload.items()
        if value is not None and value is not False
    }


def history_track_dict(track: HistoryTrack) -> Dict[str, Any]:
    """이력 1단계 — 구조 **전수**·본문 없음(예산 축이 없다)."""
    return {
        "node_no": track.item_no,
        "revision_count": track.total_versions,
        "current_flag": track.is_current,
        "ordinals": list(track.ordinals()),
        "flaw_count": len(track.flaws()),
        "lookup_tag": track.lookup_tag(),
        "next_tool": track.next_tool(),
        "events": [history_event_dict(event) for event in track.events],
    }


def version_dict(
    snapshot: VersionSnapshot, levels: ReliabilityLevels
) -> Dict[str, Any]:
    """이력 2단계 — 그때-판 하나. **한 홉 동반 없음**(간선에 시제가 없다).

    stage와 신뢰 값은 그 node의 지금 것이다.
    """
    return {
        "node_no": snapshot.item_no,
        **_staged(snapshot.item_no, levels),
        "revision_ordinal": snapshot.ordinal,
        "verb_tag": snapshot.verb,
        "summary_text": snapshot.gist,
        "body_text": snapshot.body,
        "captured_time": time_text(snapshot.captured_at),
        "reason_no": snapshot.knot_ref,
        "verdict_tag": snapshot.knot_disposition,
        "author_text": snapshot.actor,
        # 귀속된 호출자 key — 자기 신고(author_text)와 따로 싣는다.
        "caller_key": snapshot.caller_key,
        "revision_count": snapshot.total_versions,
        "past_flag": snapshot.is_past(),
        "current_coordinate": list(snapshot.current_coordinate()),
    }


def recency_row_dict(
    row: RecencyRow, levels: ReliabilityLevels
) -> Dict[str, Any]:
    """최근활동의 한 줄 — 시각·번호·요지 + **사건의 문면**.

    ★구조 칸(이행의 근거 간선·재분류의 옛→새 태그)은 여기 없다: 이 문의 축은
    저장소 전체의 시각이라 한 항목의 구조를 답할 자리가 아니고, 그것은
    :func:`history_event_dict` 가 이력열람에서 이미 전량으로 답한다. 같은 사실을
    두 자리에 두지 않는다.
    """
    return _dense(
        {
            "at_time": time_text(row.at()),
            "node_no": row.item_no,
            "summary_text": row.gist,
            **_staged(row.item_no, levels),
            "kind_tag": row.kind(),
            "verb_tag": row.event.verb,
            "revision_ordinal": row.event.ordinal,
            "migration_kind_tag": row.event.cause,
            "validation_bypassed_flag": row.event.validation_bypassed(),
            "structural_flaw": row.structural_flaw,
        }
    )


def changelog_group_dict(group: ChangelogGroup, levels: ReliabilityLevels) -> Dict[str, Any]:
    """한 사슬에서 움직인 것 — 머리의 컨셉과 설계, 다음 걸음, 행들(최근순)."""
    return _dense({
        "head_nodes": [
            _dense({"node_no": head.node_no, "summary_text": head.gist, "stage_tag": head.stage_tag})
            for head in group.heads
        ],
        "next_tool": None if group.report_no is None else TOOL_GET_UPSTREAM_REPORT,
        "arguments": None if group.report_no is None else {"node_no": group.report_no},
        "rows": [recency_row_dict(row, levels) for row in group.rows],
    })


def recency_dict(
    report: RecencyReport, levels: ReliabilityLevels
) -> Dict[str, Any]:
    """최근활동 응답 — 0건도 «거절이 아니라 경계의 진술»로 나간다.

    계수(총 판·총 이행·상한·전부인가)는 경계의 진술 **한 자리**에만 산다 —
    구조로 다시 실으면 같은 수치의 두 번째 사본이 된다.

    ★**답한 구간의 양끝은 여기서 표면의 꼴이 된다**: 값객체는 저장의
    꼴(epoch 초)을 쥐고, 그 값을 ISO 8601로 옮기는 것은 이 층이다. 0건이면 두 칸은
    **키째** 빠진다 — 0.0을 실으면 받는 쪽이 그것을 시각으로 읽는다. 여기서
    :func:`_dense` 를 통째로 쓰지 않는 이유는 이 응답의 두 깃발(``empty_flag``·
    ``is_everything_flag``)이 **거짓일 때가 말할 것이 있는 자리**이기 때문이다.
    """
    payload: Dict[str, Any] = {
        "empty_flag": report.is_empty(),
        **report.boundary(),
        "groups": [changelog_group_dict(group, levels) for group in report.groups()],
    }
    newest = report.newest_time_shown()
    oldest = report.oldest_time_shown()
    if newest is not None and oldest is not None:
        payload["newest_time_shown"] = time_text(newest)
        payload["oldest_time_shown"] = time_text(oldest)
    return payload


def hierarchy_row_dict(
    row: HierarchyRow,
    levels: ReliabilityLevels,
    work: Optional[Callable[[int], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """계층 한 줄 — 상태는 4값이고 **열린잎 불리언**이 재개 지점을 가른다."""
    payload = {
        "node_no": row.item_no,
        "summary_text": row.gist,
        "stage_tag": row.stage_tag,
        **_reliability(levels.mark(row.item_no, row.stage_tag)),
        "state_tag": row.state,
        "unresolved_leaf_flag": row.is_open_leaf,
        "current_parent_no": row.current_parent,
        "depth": row.depth,
        "migrated_flag": row.has_migrated,
        "successor_no": row.successor_no,
        "child_verdict_count": row.child_knot_count,
        "review_needed_flag": row.needs_review(),
        # 닫힘의 근거와 결론을 이어받은 후속 — 닫힌 행에만 선다.
        "close_basis": row.close_basis,
        "followup_nos": list(row.followup_nos),
        "truncated_by_tag": row.truncated_by,
        "anomalies": list(row.anomalies),
    }
    answer = {
        key: value for key, value in payload.items()
        if value is not None and value is not False and value != []
    }
    # 일 상태 칸 — 기본값이면 빠진다.
    if work is not None:
        answer.update(work(row.item_no))
    return answer


def hierarchy_dict(
    report: HierarchyReport,
    levels: ReliabilityLevels,
    work: Optional[Callable[[int], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """계층구조 응답 — 잘림은 «미상»으로 드러나지 조용히 닫히지 않는다."""
    return {
        "subtree_root_no": report.origin(),
        "empty_flag": report.is_empty(),
        **report.boundary(),
        "section_tags": list(report.section_tags()),
        "anomalies": [
            {"node_no": item_no, "anomaly_tag": mark}
            for item_no, mark in report.anomalies()
        ],
        "rows": [hierarchy_row_dict(row, levels, work) for row in report.rows()],
    }


def todo_entry_dict(
    entry: TodoEntry, levels: ReliabilityLevels
) -> Dict[str, Any]:
    """TODO 한 줄 — 조상은 행이 아니라 **문맥**으로 동행한다."""
    return {
        "node_no": entry.item_no,
        "summary_text": entry.gist,
        "stage_tag": entry.stage_tag,
        **_reliability(levels.mark(entry.item_no, entry.stage_tag)),
        "state_tag": entry.state,
        "ancestor_summary_texts": list(entry.ancestor_gists),
        "migrated_flag": entry.has_migrated,
        "unknown_flag": entry.is_unknown(),
        "next_stage_tags": list(entry.next_stage_tags),
    }


def todo_dict(report: TodoReport, levels: ReliabilityLevels) -> Dict[str, Any]:
    """TODO 지도 — «열린 것만» 필터. 0건도 경계의 진술로 나간다."""
    payload = {
        "empty_flag": report.is_empty(),
        "truncated_flag": report.was_truncated(),
        **report.boundary(),
        "notices": [one.as_dict() for one in report.notices()],
        "unknown_count": len(report.unknown_entries()),
        "entries": [
            todo_entry_dict(entry, levels) for entry in report.entries()
        ],
    }
    _share_ancestors(payload)
    return payload


def mark_dict(mark: NodeMark, levels: ReliabilityLevels) -> Dict[str, Any]:
    """끝점 표식 — 삭제됨 ⊥ 물러남(+후계)은 다른 사실이다."""
    return _dense(
        {
            "node_no": mark.item_no,
            **_staged(mark.item_no, levels),
            "node_mark": mark.mark_tag(),
            "successor_no": mark.successor_no,
            "expandable_flag": mark.is_expandable(),
        }
    )


def edge_dict(edge: GraphEdgeRow, levels: ReliabilityLevels) -> Dict[str, Any]:
    """간선 한 줄 — 요지·본문은 안 싣는다(**위상만** 답한다)."""
    return {
        "from_no": edge.from_no,
        "to_no": edge.to_no,
        "kind_tag": edge.kind,
        "attr_tag": edge.attr,
        "born_parent_no": edge.born_parent,
        "migrated_flag": edge.has_migrated,
        "reason_no": edge.ground_knot_no,
        "ground_verdict_tag": edge.ground_disposition,
        "from_mark": mark_dict(edge.from_mark, levels),
        "to_mark": mark_dict(edge.to_mark, levels),
    }


def graph_dict(result: GraphResult, levels: ReliabilityLevels) -> Dict[str, Any]:
    """연결관계도 — 중단 세 가지를 **구분해** 말한다."""
    return {
        "seed_nos": list(result.seeds()),
        "radius_max": result.radius(),
        "stop_reason_tag": result.stop_reason(),
        "unexpanded_nos": list(result.unexpanded()),
        "unexpanded_count": len(result.unexpanded()),
        "dropped_neighbours": result.dropped(),
        "node_count": len(result.marks()),
        "edge_count": len(result.edges()),
        "node_nos": list(result.numbers()),
        "anomalies": [
            {"node_no": item_no, "anomaly_tag": mark}
            for item_no, mark in result.anomalies()
        ],
        "marks": [mark_dict(mark, levels) for mark in result.marks()],
        "edges": [edge_dict(edge, levels) for edge in result.edges()],
    }


# ---------------------------------------------------------------- 백업


def archive_dict(directory: Path, manifest: ArchiveManifest) -> Dict[str, Any]:
    """백업 — **변하는 것만**: 산출 경로 · 표별 행 수 · 총 행 수.

    산출물의 꼴(표마다 JSONL·결정론 바이트·시각 없는 형태 표식)과 다음 걸음
    (``git add``)은 부를 때마다 같은 말이라 여기 서지 않는다 — 도구 설명의
    자리다. 칸 이름은 형태 표식의 것을 그대로 쓴다: 합을 여기서
    짓지 않고 :meth:`ArchiveManifest.total_rows` 에 묻는 것도 같은 규율이다
    (이 모듈은 계산하지 않는다).
    """
    return {
        "directory": str(directory),
        "rows": rows_by_table(manifest),
        "total_rows": manifest.total_rows(),
    }


# ------------------------------------------------------------ 밀린 일



def waiting_work_dict(report: WaitingWorkReport, char_max: int) -> Dict[str, Any]:
    """밀린 일의 답 — 할 수 있는 일 앞 세 행의 자리를 먼저 떼고, concept 묶음, 남는 예산에 행을 더.

    크기는 concept 수와 예산이 정하고 밀린 수에 비례하지 않는다. 묶음은
    가장 오래된 대기 번호의 차례로 담고, 예산을 넘는 나머지는 ``omitted_group_count``
    로 센다. 묶음이 많아도 «다음에 할 일»이 사라지지 않도록 앞 행
    (:data:`~lncontext.body.waiting_work_view.READY_ROWS_SHOWN`)의 자리는 묶음보다 먼저 잡는다. 남는 행은
    ``omitted_ready_row_count`` 로 센다. 글자는 그 칸이 목록에 실릴 때의 길이로 센다.
    """
    row_dicts = [ready_row_dict(row) for row in report.ready_rows]
    reserved_rows: list = []
    used = 0
    for one in row_dicts[:READY_ROWS_SHOWN]:
        size = _json_chars(one)
        if used + size > char_max:
            break
        reserved_rows.append(one)
        used += size
    groups: list = []
    for group in report.groups:
        one = _waiting_group_dict(group)
        size = _json_chars(one)
        if used + size > char_max:
            break
        groups.append(one)
        used += size
    rows = list(reserved_rows)
    if len(groups) == len(report.groups):
        for one in row_dicts[len(reserved_rows):]:
            size = _json_chars(one)
            if used + size > char_max:
                break
            rows.append(one)
            used += size
    answer: Dict[str, Any] = {
        "scope_generation_nos": list(report.scope_generation_nos),
        "groups": groups,
        "ready_rows": rows,
    }
    if len(groups) < len(report.groups):
        answer["omitted_group_count"] = len(report.groups) - len(groups)
    if len(rows) < len(row_dicts):
        answer["omitted_ready_row_count"] = len(row_dicts) - len(rows)
    if report.role_ids:
        # 몫을 거른 쓰기 집합 — 비었으면 거르지 않았으므로 칸째 뺀다.
        answer["role_names"] = list(report.role_ids)
    if report.retired:
        answer["retired_work"] = [
            {
                "stage_tag": one.stage_id, "goes_to_stage_tag": one.goes_to, "closing_stage_tag": one.closing,
                **({} if one.decision_no is None else {"decision_no": one.decision_no}),
                "open_count": len(one.open_nos), "open_nos": folded(one.open_nos),
            }
            for one in report.retired
        ]
    return answer


def ready_row_dict(row: ReadyRow) -> Dict[str, Any]:
    """할 수 있는 일 한 행 — 막는 것은 막힌 행에만 싣는다."""
    answer: Dict[str, Any] = {
        "node_no": row.node_no,
        "summary_text": row.summary_text,
        "stage_tag": row.stage_tag,
        "priority_tag": row.priority_tag,
        "ancestor_concept_no": row.ancestor_concept_no,
    }
    if row.blocking_nos:
        answer["blocking_nos"] = list(row.blocking_nos)
    return answer


def node_work_state_dict(state: NodeWorkState) -> Dict[str, Any]:
    """node 하나의 일 상태 칸 — 기본값인 칸은 생략한다."""
    answer: Dict[str, Any] = {}
    if state.work_state_tag != WORK_STATE_NOT_WORK:
        answer["work_state_tag"] = state.work_state_tag
    if state.priority_tag != PRIORITY_NORMAL:
        answer["priority_tag"] = state.priority_tag
    if state.blocking_nos:
        answer["blocking_nos"] = list(state.blocking_nos)
    if state.claimant_no is not None:
        answer["coverage_claim"] = _dense(
            {
                "claimant_no": state.claimant_no,
                "scope_tag": state.scope_tag,
                "remaining_nos": list(state.remaining_nos),
            }
        )
    if state.relevance_tag is not None:
        # 리뷰어가 답한 결정 관련도 — 설계자가 우선순위를 걸 때 읽는다.
        answer["decision_relevance"] = _dense(
            {"tag": state.relevance_tag, "decision_no": state.relevance_decision_no}
        )
    if state.outside_open_count:
        # 닫힘을 막지 않고 남은 결정 밖의 문제 — 닫힌 node 도 싣는다.
        answer["outside_open_count"] = state.outside_open_count
    if state.disposition_tag is not None:
        answer["closing"] = _dense(
            {
                "closing_tag": state.disposition_tag,
                "reason_text": state.reason_text,
                "successor_no": state.successor_no,
            }
        )
    return answer


def _waiting_group_dict(group: WaitingGroup) -> Dict[str, Any]:
    return {
        "node_no": group.node_no,
        "summary_text": group.summary_text,
        "waiting_count": group.waiting_count,
        "ready_count": group.ready_count,
        "blocked_count": group.blocked_count,
        "oldest_waiting_no": group.oldest_waiting_no,
    }


def _json_chars(value: Mapping[str, Any]) -> int:
    """한 칸이 목록 안에 실릴 때의 글자 수 — 구분자 둘(``, ``)까지 센다."""
    return len(json.dumps(value, ensure_ascii=False)) + 2
