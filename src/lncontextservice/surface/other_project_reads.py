"""other_project_reads — 읽기 문 열 개의 ``project_text`` 갈래.

``project_text`` 가 없으면 문은 지금 그대로다 — 이 모듈은 부르지도 않는다. 있으면 :func:`~lncontextservice.surface.
other_project.open_other_project` 로 대상을 읽기 전용으로 열고, 그 연결 위에 **이 호출만의** 읽기 표면을 세워 같은
문을 ``project_text`` 를 뺀 인자로 부른 뒤, 답의 맨 위에 ``project_coordinate`` 를 더한다.

★**쓰지 않는다**: 그 표면에는 라이터·만료 쓸기·색인 따라잡기가 없다. 연결은 ``mode=ro`` 이고, 본문 접기의 장부는
이 호출만의 것이라 세션의 수명 장부와 written_nos 를 건드리지 않는다.

★**검색**: direct 대상의 ``retrieve_nodes`` 는 :mod:`~lncontextservice.surface.other_project_search`
가 그 저장소의 색인을 읽기 전용으로 열고 이 프로세스의 임베더로 질의를 재서 답한다. 이 세대의 색인이 없으면
``other_project_index_absent`` 로 크게 거절한다. 봉인 저장소는 열지 않고
``other_project_sealed`` 로 거절한다.

★**모듈 경계**: 카탈로그가 열 문의 ``call`` 을 얇은 갈림 하나(:func:`route_other_project`)로
감쌀 뿐이다. 이 모듈을 빼면 그 갈림만 걷으면 되고, 읽기 표면과 뷰는 이 모듈을 모른다.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Tuple, cast

from lncontext.body.body_context import BodyContext
from lncontext.body.companion import Companion
from lncontext.body.graph_view import GraphView
from lncontext.body.hierarchy_view import HierarchyView
from lncontext.body.history_view import HistoryView
from lncontext.body.pinpoint_view import PinpointView
from lncontext.body.live_process_definition import LiveProcessDefinition
from lncontext.body.schema import StageDefinitionAbsent, refuse_store_without_definition
from lncontext.body.stage_definition_store import StageDefinitionStore
from lncontext.body.recall_view import RecallView
from lncontext.body.recency_view import RecencyView
from lncontext.body.refusal import Refusal
from lncontext.body.reliability_levels import ReliabilityLevels
from lncontext.body.revision_text_port import is_sealed_store
from lncontext.body.stage_work import StageWork
from lncontext.body.todo_map import TodoMap
from lncontext.body.upstream_reading import UpstreamReading
from lncontext.body.waiting_work_view import WaitingWorkView
from lncontext.store.birth_issuer import BirthIssuer
from lncontextservice.surface.expiry_watch import ExpiryWatch
from lncontextservice.surface.other_project import (
    OTHER_PROJECT_UNREADABLE,
    OtherProject,
    OtherProjectRefused,
    OtherProjectUnreadable,
    open_other_project,
)
from lncontextservice.surface.other_project_search import IndexAbsent, IndexUnreadable, OtherProjectSearch
from lncontextservice.surface.project_text_argument import PROJECT_TEXT, PROJECT_TEXT_MAX_CHARS
from lncontextservice.surface.read_surface import ReadSurface
from lncontextservice.surface.stage_name_doors import StageNameDoors
from lncontextservice.surface.stage_names import StageNames
from lncontextservice.surface.response_wire import surface_rejection_dict
from lncontextservice.surface.surface_rejection import SurfaceRejection
from lncontextservice.surface.surface_response import refused
from lncontextservice.surface.subtree_cursor import SubtreeCursorCodec, process_cursor_key
from lncontextservice.surface.surface_settings import SurfaceSettings
from lncontextservice.surface.upstream_report import UpstreamReports

logger = logging.getLogger(__name__)

PROJECT_COORDINATE = "project_coordinate"
# 다른 프로젝트를 읽을 수 있는 문 열 개 — 쓰기 문과 그 밖의 문에는 없다.
OTHER_PROJECT_DOORS: Tuple[str, ...] = (
    "retrieve_nodes",
    "get_nodes",
    "get_subtree",
    "get_unresolved_leaves",
    "get_waiting_work",
    "get_links_around_nodes",
    "get_changelog_of_node",
    "get_node_revision",
    "get_changelog_during_period",
    "get_upstream_report",
)
OTHER_PROJECT_INDEX_ABSENT = "other_project_index_absent"
OTHER_PROJECT_SEALED = "other_project_sealed"
PROJECT_TEXT_INVALID = "project_text_invalid"


class _NoExpiry(ExpiryWatch):
    """만료 쓸기가 없는 자리 — 다른 프로젝트의 초안을 이 프로세스가 쓸지 않는다(읽기 전용)."""

    def __init__(self) -> None:  # noqa: D107 — 라이터 없이 선다. 부모 초기화를 부르지 않는 것이 뜻이다.
        pass

    def notices(self) -> Tuple[Any, ...]:
        return ()


class OtherProjectReads:
    """열 문의 ``project_text`` 갈래 — 호출마다 대상을 열고 닫는다."""

    def __init__(
        self,
        settings: SurfaceSettings,
        own_store_id: Callable[[], str],
        registry_directory: Callable[[], Optional[Path]],
        citation_cap: int,
        search: Optional[OtherProjectSearch] = None,
    ) -> None:
        self._citation_cap = citation_cap
        self._settings = settings
        self._own_store_id = own_store_id
        self._registry_directory = registry_directory
        # direct 대상의 뜻 검색에 이 프로세스가 빌려 주는 임베더와 세대.
        self._search = search

    def call(self, door: str, arguments: Mapping[str, Any]) -> Dict[str, Any]:
        """*door* 를 다른 프로젝트에서 부른다 — 열지 못하면 ``project_text`` 의 FIX_ARGUMENT 다."""
        text = arguments.get(PROJECT_TEXT)
        if not isinstance(text, str) or not text.strip() or len(text) > PROJECT_TEXT_MAX_CHARS:
            return project_text_refusal(door, PROJECT_TEXT_INVALID,
                            f"project_text must be a non-blank string of at most {PROJECT_TEXT_MAX_CHARS} characters")
        rest = {key: value for key, value in arguments.items() if key != PROJECT_TEXT}
        try:
            other = open_other_project(text, self._registry_directory(), self._own_store_id())
        except OtherProjectRefused as not_opened:
            return project_text_refusal(door, not_opened.reason_tag, not_opened.detail, not_opened.values)
        except OtherProjectUnreadable as denied:
            # The OS judges a direct target — a refusal, not a fault.
            return refused(door, surface_rejection_dict(SurfaceRejection(door, Refusal(
                case=OTHER_PROJECT_UNREADABLE,
                values={"reason_tag": OTHER_PROJECT_UNREADABLE, "detail": denied.detail}))), ())
        with other:
            if is_sealed_store(other.connection):
                return project_text_refusal(door, OTHER_PROJECT_SEALED,
                                f"{other.name!r} keeps its text sealed, and this edition of ln-context does not read "
                                "sealed stores")
            try:
                refuse_store_without_definition(other.connection)
            except StageDefinitionAbsent as absent:
                logger.error("other project read refused — %s#%s: %s why=%s", other.name, other.store_id[:8], absent,
                             OTHER_PROJECT_UNREADABLE)
                return refused(door, surface_rejection_dict(SurfaceRejection(door, Refusal(
                    case=OTHER_PROJECT_UNREADABLE,
                    values={"reason_tag": OTHER_PROJECT_UNREADABLE, "detail": f"{other.name!r}: {absent}"}))), ())
            started = time.monotonic()
            if door == "retrieve_nodes":
                response = self._search_in(other, rest)
            else:
                response = cast(Dict[str, Any], getattr(self._surface_on(other), door)(rest))
            moved = other.changed_while_read()
            if moved is not None:
                return changed_while_read_refusal(door, other, moved)
            logger.info("other project read — door=%s project=%s#%s ok=%s %.3fs", door, other.name,
                        other.store_id[:8], response.get("ok"), time.monotonic() - started)
            if response.get("ok") and isinstance(response.get("result"), dict):
                response["result"] = {PROJECT_COORDINATE: other.coordinate(), **response["result"]}
            else:
                response[PROJECT_COORDINATE] = other.coordinate()
            return response

    def _search_in(self, other: OtherProject, arguments: Mapping[str, Any]) -> Dict[str, Any]:
        """direct 대상의 뜻 검색 — 대상 색인을 읽기 전용으로 열어 이 호출만의 recall 로 답한다."""
        if self._search is None:
            raise RuntimeError("other-project reads were built without their search parts; ServiceAssembly wires them")
        ctx, levels, companion = self._reading_parts(other)
        try:
            with self._search.recall_on(other.database_path, ctx, companion, levels) as (recall, index):
                answer = cast(Dict[str, Any], self._surface_on(other, recall, (ctx, levels, companion)).retrieve_nodes(
                    arguments))
                moved = index.changed_while_read()
                return answer if moved is None else changed_while_read_refusal("retrieve_nodes", other, moved)
        except IndexAbsent as absent:
            logger.error("other project search refused — %s#%s has no index of this generation: %s why=%s",
                         other.name, other.store_id[:8], absent.detail, OTHER_PROJECT_INDEX_ABSENT)
            return refused("retrieve_nodes", surface_rejection_dict(SurfaceRejection("retrieve_nodes", Refusal(
                case=OTHER_PROJECT_INDEX_ABSENT,
                values={"reason_tag": OTHER_PROJECT_INDEX_ABSENT,
                        "detail": f"{absent.detail}; open {other.name!r} once with its own server so its index of "
                                  "this embedder stands, or read it by number with get_nodes or get_subtree"}))), ())
        except IndexUnreadable as broken:
            logger.error("other project search refused — %s#%s: %s why=%s", other.name, other.store_id[:8],
                         broken.detail, OTHER_PROJECT_UNREADABLE)
            return refused("retrieve_nodes", surface_rejection_dict(SurfaceRejection("retrieve_nodes", Refusal(
                case=OTHER_PROJECT_UNREADABLE,
                values={"reason_tag": OTHER_PROJECT_UNREADABLE, "detail": broken.detail}))), ())

    def _reading_parts(self, other: OtherProject) -> Tuple[BodyContext, ReliabilityLevels, Companion]:
        issuer = BirthIssuer(wall_ns=time.time_ns, monotonic_ns=time.monotonic_ns, store_floor=0)
        # 이름도 판정도 대상의 정의로 한다 — 자기 정의로 남의 저장소를 읽지 않는다.
        latest = StageDefinitionStore(other.connection).latest()
        assert latest is not None  # call 이 판 없는 대상을 먼저 거절한다
        ctx = BodyContext(
            other.connection, issuer,
            LiveProcessDefinition(latest.definition.process_definition(), latest.revision_no),
        )
        levels = ReliabilityLevels(ctx)
        return ctx, levels, Companion(ctx, citation_cap=self._citation_cap, levels=levels)

    def _surface_on(self, other: OtherProject, recall: Optional[RecallView] = None,
                    parts: Optional[Tuple[BodyContext, ReliabilityLevels, Companion]] = None) -> Any:
        """대상의 읽기 전용 연결 위의 읽기 표면 하나 — 이 호출만의 것이고, 이름은 대상의 정의의 것이다."""
        ctx, levels, companion = parts if parts is not None else self._reading_parts(other)
        real_path = os.path.realpath(other.database_path)
        return StageNameDoors(ReadSurface(
            # 검색 문이 아니면 recall 은 불리지 않는다 — 검색은 _search_in 이 대상 색인으로 세운 것을 준다.
            recall=cast(RecallView, recall),
            pinpoint=PinpointView(ctx, companion, bundle_cap=self._settings.pinpoint_bundle_cap()),
            history=HistoryView(ctx),
            hierarchy=HierarchyView(ctx),
            graph=GraphView(ctx),
            todo=TodoMap(ctx),
            recency=RecencyView(ctx),
            expiry=_NoExpiry(),
            settings=self._settings,
            levels=levels,
            cursor_codec=SubtreeCursorCodec(process_cursor_key(), real_path),
            waiting=WaitingWorkView(ctx),
            upstream=UpstreamReports(UpstreamReading(ctx), process_cursor_key(), time.time,
                                     self._settings.expiry_window(), real_path),
            reviewer_stage_tags=lambda: StageWork(ctx.process_definition()).terminal_stages(),
            work_stage_tags=lambda: StageWork(ctx.process_definition()).work_stages(),
        ), lambda: StageNames.of(ctx.process_definition(), ctx.stage_definitions().former_names()))


def changed_while_read_refusal(door: str, other: OtherProject, moved: str) -> Dict[str, Any]:
    """The answer of a snapshot read whose project moved under it is thrown away — call again."""
    logger.warning("other project read thrown away — %s#%s: %s why=changed_while_read", other.name,
                   other.store_id[:8], moved)
    return refused(door, surface_rejection_dict(SurfaceRejection(door, Refusal(
        case=OTHER_PROJECT_UNREADABLE,
        values={"reason_tag": OTHER_PROJECT_UNREADABLE,
                "detail": f"{moved}; the answer was thrown away — call again"}))), ())


def route_other_project(
    door: str, call: Callable[[Mapping[str, Any]], Dict[str, Any]], reads: Callable[[], OtherProjectReads]
) -> Callable[[Mapping[str, Any]], Dict[str, Any]]:
    """문 *door* 의 ``call`` 을 감싼다 — ``project_text`` 가 있으면 다른 프로젝트로, 없으면 그대로."""

    def routed(arguments: Mapping[str, Any]) -> Dict[str, Any]:
        if PROJECT_TEXT in arguments:
            return reads().call(door, arguments)
        return call(arguments)

    return routed


def project_text_refusal(
    door: str, reason_tag: str, detail: str, values: Optional[Mapping[str, object]] = None
) -> Dict[str, Any]:
    """``FIX_ARGUMENT project_text`` 의 응답 — 다른 프로젝트를 쓰는 문(메시지 채널)도 이 꼴을 쓴다.

    고칠 값(expected)을 늘 싣는다 — 사유마다 넣을 수 있는 것이 다르다.
    """
    if reason_tag not in _PROJECT_TEXT_CASES:
        raise ValueError(f"project_text refusal with a reason outside its cases: {reason_tag!r}")
    # 이 거절의 경우 이름은 사유 태그와 같은 낱말이다.
    refusal = Refusal(case=reason_tag, values={
        "argument_name": PROJECT_TEXT, "reason_tag": reason_tag, "detail": detail,
        "expected": _PROJECT_TEXT_EXPECTED.get(reason_tag, _OTHER_PROJECT),
        **dict(values or {})})
    return refused(door, surface_rejection_dict(SurfaceRejection(door, refusal)), ())


# project_text 거절의 경우 — 사유마다 대처가 갈린다.
_PROJECT_TEXT_CASES = frozenset({
    "project_text_invalid",
    "project_ambiguous",
    "project_unregistered",
    "project_is_self",
    "project_registry_stale",
    "registry_absent",
    "registry_unreadable",
    "other_project_sealed",
})

_OTHER_PROJECT = "a registered project's name or store_id prefix (8+ hex characters), other than this project"
_PROJECT_TEXT_EXPECTED: Dict[str, str] = {
    OTHER_PROJECT_SEALED: "a project whose store is not sealed",
}


__all__ = [
    "OTHER_PROJECT_DOORS",
    "OTHER_PROJECT_SEALED",
    "OTHER_PROJECT_INDEX_ABSENT",
    "OtherProjectReads",
    "PROJECT_COORDINATE",
    "PROJECT_TEXT",
    "PROJECT_TEXT_MAX_CHARS",
    "project_text_refusal",
    "route_other_project",
]
