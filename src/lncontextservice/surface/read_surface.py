"""ReadSurface — 읽는 문들의 표면 (~· 계약).

계약 §0의 읽기 다섯: 유사도 검색 · 번호 조회 · 이력열람 · 계층구조 · 연결관계도.
이력열람은 **2단계**라 문이 둘로 갈리고(판 좌표는 1단계에서만 나온다·두
단계의 순서가 구조로 강제된다), 계층구조도 **둘**이다 — 트리 전수와 «아직 닫히지
않은 잎만»이 각자 문으로 선다(옛 ``todo`` 플래그의 자리).

★**여섯째 축이 섰다 — 최근 변화**: 번호를 모르는
자의 문이 둘이 되는데 축이 다르다 — 유사도 검색은 **뜻**으로 찾고 이 문은 **시각**
으로 찾는다. 열린 잎의 문이 «닫히지 않은 것»을 말한다면 이 문은 «최근에 움직인
것»을 말한다(둘은 교집합이 아니다: 닫힌 사슬의 판정도 방금 누웠으면 여기 선다).

★**읽기는 쓰기 큐를 타지 않는다**: 읽기 전용 연결 위의 뷰 한 벌이 답한다.
단 하나 예외가 만료 판정인데(«표면 진입 확인 겸용»), 그것은 이 표면이 답하는
내용이 아니라 **봉투에 실리는 고지**라 응답의 계산과 섞이지 않는다.

★**0건은 거절이 아니다**: 경계의 진술을 실은 정상 응답이다. 이 층이 거절하는
자리는 «물어본 좌표·어휘가 성립하지 않는» 곳뿐이고, 그 판정은 전부 뷰가 진다
(:class:`~lncontext.body.read_rejection.ReadRejection`) — 여기서 미리 흉내내면
판정이 두 자리에 산다.

★**읽는 문 중 하나만 수명 장부를 문다**: 내용을 내보내는 문인
:meth:`ReadSurface.retrieve_nodes` 는 대면과 같은 장부를 보고 적고, 나머지는 그
밖이다 — 번호 조회는 접힘의 사유가 가리키는 **회수 문**이라 거기까지 접으면 안내가
막다른 길이 되고, 최근 변화는 애초에 본문을 안 내보내므로 «이미 줬는가»를 물을
것도 적을 것도 없다. 그래서 압축 표식 확인도 유사도 검색에만 선다(고지의 독자가
장부를 소비하는 문이다 · 다른 문에서는 뜻 없는 소음이 된다).

★**예산은 정책의 천장이고 부르는 쪽은 좁게만 물을 수 있다**: 계약 §3은 읽기 셋이
«예산»을 받는다 하고 §13.1은 그 값을 «잔여 자리표»로 남겼다. 넓히려는 요청을
조용히 깎으면(클램프) 부르는 쪽은 자기가 준 값이 먹은 줄 안다 — 그래서 loud
거절이다.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Mapping, Optional, Tuple

from lncontext.body.graph_view import GraphView
from lncontext.body.hierarchy_view import HierarchyView
from lncontext.body.history_view import HistoryView
from lncontext.body.pinpoint_view import PinpointView
from lncontext.body.notice import Notice
from lncontext.body.read_rejection import ReadRejection
from lncontext.body.waiting_work_view import WaitingWorkView
from lncontext.body.work_queries import node_work_state
from lncontext.body.recall_view import RecallView
from lncontext.body.reliability_levels import ReliabilityLevels
from lncontext.body.role_table import UNDECLARED, RoleSet
from lncontext.body.recency_view import (
    DEFAULT_LIMIT,
    LIMIT_CEILING,
    RecencyView,
)
from lncontext.body.todo_map import TodoMap
from lncontextservice.surface.session_writes import SessionWrites
from lncontext.body.confrontation import RetrieveCounts
from lncontext.body.refusal import Refusal
from lncontext.body.tree_status import TREE_STATES
from lncontext.body.reflection_axis import axis_first_notices
from lncontext.interface_text import (
    BODY_AXIS_FIRST,
    LOOKUP_CURRENT,
    NOTICE_UPSTREAM_REPORT_AVAILABLE,
    REASON_TREE_CHANGED,
    TOOL_GET_CHANGELOG_DURING_PERIOD,
    TOOL_GET_CHANGELOG_OF_NODE,
    TOOL_GET_LINKS_AROUND_NODES,
    TOOL_GET_NODES,
    TOOL_GET_NODE_REVISION,
    TOOL_GET_SUBTREE,
    TOOL_GET_UNRESOLVED_LEAVES,
    TOOL_GET_UPSTREAM_REPORT,
    TOOL_GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT,
    TOOL_GET_WAITING_WORK,
    TOOL_RETRIEVE_NODES,
)
from lncontext.search.time_range import TimeRange
from lncontextservice.surface.delivered_bodies import DeliveredBodies
from lncontextservice.surface.expiry_watch import ExpiryWatch
from lncontextservice.surface.index_catchup import IndexCatchup
from lncontextservice.surface.project_text_argument import project_text_field
from lncontextservice.surface.request_shape import (
    INTEGER,
    INTEGERS,
    NUMBER,
    STRING,
    STRINGS,
    AcceptedRequest,
    Field,
    argument_refusal,
    shape_of,
)
from lncontextservice.surface.response_wire import (
    axes_dict,
    graph_dict,
    history_track_dict,
    pinpoint_dict,
    read_rejection_dict,
    recall_dict,
    recency_dict,
    surface_rejection_dict,
    node_work_state_dict,
    todo_dict,
    version_dict,
    waiting_work_dict,
)
from lncontextservice.surface.surface_rejection import SurfaceRejection
from lncontextservice.surface.surface_response import answered, refused
from lncontextservice.surface.subtree_cursor import (
    CursorUnreadable,
    SubtreeCursor,
    SubtreeCursorCodec,
    SubtreeQuery,
)
from lncontextservice.surface.subtree_page import subtree_page
from lncontextservice.surface.upstream_report import UpstreamReports
from lncontextservice.surface.work_chain import WorkChains
from lncontextservice.surface.surface_settings import (
    RETRIEVE_CANDIDATE_COUNT,
    RETRIEVE_CANDIDATE_FLOOR_DEFAULT,
    RETRIEVE_OUTPUT_COUNT,
    TREE_MIN_CHARS,
    SurfaceSettings,
)
from lncontextservice.surface.wire_time import (
    exclusive_end_time,
    inclusive_start_time,
    parsed_time,
)

logger = logging.getLogger(__name__)

# 문의 표시 이름 — 라벨의 정본은 카탈로그다(쓰기 문들과 같은 규율).
RETRIEVE_NODES = TOOL_RETRIEVE_NODES
GET_NODES = TOOL_GET_NODES
GET_CHANGELOG_OF_NODE = TOOL_GET_CHANGELOG_OF_NODE
GET_NODE_REVISION = TOOL_GET_NODE_REVISION
GET_SUBTREE = TOOL_GET_SUBTREE
GET_UNRESOLVED_LEAVES = TOOL_GET_UNRESOLVED_LEAVES
GET_WAITING_WORK = TOOL_GET_WAITING_WORK
GET_LINKS_AROUND_NODES = TOOL_GET_LINKS_AROUND_NODES
GET_CHANGELOG_DURING_PERIOD = TOOL_GET_CHANGELOG_DURING_PERIOD
GET_UPSTREAM_REPORT = TOOL_GET_UPSTREAM_REPORT
GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT = TOOL_GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT

# 계약 «받는 것: 질의 텍스트 · 스코프(층 태그·기간·사슬 선택) · 예산».
RETRIEVE_NODES_SHAPE = shape_of(
    RETRIEVE_NODES,
    Field("query_text", STRING,
          "what you are looking for — natural language or keywords",
          required=True, non_blank=True),
    Field("stage_names", STRINGS,
          "scope: list of stage tags; a tag outside the vocabulary is "
          "refused", min_items=1),
    Field("ancestor_no", INTEGER, "scope: only under this node's chain"),
    Field("after_time", STRING, "scope: at or after this time (ISO 8601)",
          iso8601=True),
    Field("before_time", STRING, "scope: at or before this time (ISO 8601)",
          iso8601=True),
    # retrieve의 수는 고정이고 후보 코사인 문턱만 호출이 바꾼다.
    Field("candidate_cosine_floor", NUMBER,
          f"candidates below this cosine are dropped (default {RETRIEVE_CANDIDATE_FLOOR_DEFAULT})",
          minimum=-1, maximum=1),
    project_text_field(),
)

# 계약 «받는 것: 번호 묶음(상한 있음·초과는 자르지 않고 loud 거절)».
GET_NODES_SHAPE = shape_of(
    GET_NODES,
    Field("node_nos", INTEGERS, "node numbers to look up", required=True,
          min_items=1),
    project_text_field(),
)

# 계약 «받는 것: 번호» — 1단계(구조 전수).
GET_CHANGELOG_OF_NODE_SHAPE = shape_of(
    GET_CHANGELOG_OF_NODE,
    Field("node_no", INTEGER,
          "number of the node whose history you want", required=True),
    project_text_field(),
)

# 2단계 — 판 좌표(번호 + 판 서수) 단건.
GET_NODE_REVISION_SHAPE = shape_of(
    GET_NODE_REVISION,
    Field("node_no", INTEGER, "node number", required=True),
    Field("revision_ordinal", INTEGER,
          "revision ordinal — a coordinate from get_changelog_of_node",
          required=True),
    project_text_field(),
)

# 계약 «받는 것: 기점(뿌리 번호 또는 전체) · 필터 · 예산».
# ★**열린 잎만 보는 갈래는 제 문으로 갈렸다** — ``todo`` 플래그가
# 사라졌고, 두 문의 인자 집합이 각자 고정이다.
GET_SUBTREE_SHAPE = shape_of(
    GET_SUBTREE,
    Field(
        "subtree_root_no",
        INTEGER,
        "root node number; omit for the whole forest (the root list)",
    ),
    Field(
        "state_tags",
        STRINGS,
        f"state filter {{{' · '.join(TREE_STATES)}}}",
        min_items=1,
        vocabulary=TREE_STATES,
    ),
    Field("stage_names", STRINGS,
          "stage filter: keep only the rows of these stages", min_items=1),
    Field("depth_max", INTEGER, "depth limit for the enumeration",
          minimum=0),
    Field("node_max", INTEGER,
          "node limit for the enumeration, at most the policy ceiling"),
    # 출력 예산과 재개 좌표 — 이름과 뜻은 열린 잎 문의
    # ``char_max`` 와 같고, 하한이 한 행이 늘 들어가는 크기다.
    Field("char_max", INTEGER,
          f"character budget for one page, at least {TREE_MIN_CHARS} and at "
          "most the policy ceiling",
          minimum=TREE_MIN_CHARS),
    Field("cursor_text", STRING,
          "the previous page's next_cursor_text, passed back verbatim",
          non_blank=True),
    project_text_field(),
)

GET_UNRESOLVED_LEAVES_SHAPE = shape_of(
    GET_UNRESOLVED_LEAVES,
    Field(
        "subtree_root_no",
        INTEGER,
        "root node number; omit to map the open nodes most recently written",
    ),
    Field("depth_max", INTEGER, "depth limit for the enumeration",
          minimum=0),
    Field("node_max", INTEGER,
          "node limit for the enumeration, at most the policy ceiling"),
    Field("char_max", INTEGER,
          "character budget, at most the policy ceiling"),
    project_text_field(),
)

# 밀린 일 조회. 기점이 없으면 활성 세대 전부, 있으면 그 기점의 세대.
GET_WAITING_WORK_SHAPE = shape_of(
    GET_WAITING_WORK,
    Field("origin_no", INTEGER,
          "a generation or a node under one; omit to walk every active "
          "generation"),
    Field("char_max", INTEGER,
          "character budget, at most the policy ceiling"),
    project_text_field(),
)

# 계약 «받는 것: 번호 · 반경 · 예산».
GET_LINKS_AROUND_NODES_SHAPE = shape_of(
    GET_LINKS_AROUND_NODES,
    Field("seed_nos", INTEGERS, "seed node numbers", required=True,
          min_items=1),
    Field("radius_max", INTEGER,
          "radius — 0 walks only the edges among the seeds", required=True,
          minimum=0),
    Field("node_max", INTEGER,
          "node limit for the expansion, at most the policy ceiling"),
    project_text_field(),
)

# 설계 «받는 것: 개수 하나(임의) · 시각 구간 둘(임의)» — 기본·천장은
# 뷰의 코드 상수다(운용 자리표가 아니다 · 범위 밖은 깎지 않고 거절).
#
# ★**시각 구간 둘이 함께 선다**: 같은 열을 번호로 자르는 문이
# :data:`GET_CHANGELOG_OF_NODE_SHAPE` 이고 이 문은 **시각**으로 자른다. 꼴은
# 유사도 검색의 같은 이름과 **똑같은 선언**(ISO 8601 문자열)이다 — 같은 이름이
# 문마다 다른 꼴이면 이름만 읽고 안다는 규율이 그 자리에서 깨진다. 응답이 내는
# 시각도 같은 꼴이라 답에서 본 값을 그대로 되물을 수 있다. 구간은 **표면의 눈금
# 단위로 닫힌다**: 두 시각이 가리키는 눈금 칸은 통째로 들어오고
# ``before_time`` 다음 칸은 안 들어온다(:mod:`~lncontextservice.surface.wire_time`).
# 첫 호출은 node_no, 다음 조각은 cursor_text(둘 중 하나는 있어야 한다: 표면이 판정한다).
GET_UPSTREAM_REPORT_SHAPE = shape_of(
    GET_UPSTREAM_REPORT,
    Field("node_no", INTEGER,
          "the node under review; required on the first call"),
    Field("char_max", INTEGER,
          f"character budget for one piece, at least {TREE_MIN_CHARS} and at most the policy ceiling",
          minimum=TREE_MIN_CHARS),
    Field("cursor_text", STRING,
          "the previous piece's next_cursor_text, passed back verbatim",
          non_blank=True),
    project_text_field(),
)

# 첫 호출은 node_nos, 다음 조각은 cursor_text(둘 중 하나는 있어야 한다: 표면이 판정한다).
GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT_SHAPE = shape_of(
    GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT,
    Field("node_nos", INTEGERS,
          "1 to 8 different current nodes on the work axis; required on the first call"),
    Field("char_max", INTEGER,
          f"character budget for one piece, at least {TREE_MIN_CHARS} and at most the policy ceiling",
          minimum=TREE_MIN_CHARS),
    Field("cursor_text", STRING,
          "the previous piece's next_cursor_text, passed back verbatim",
          non_blank=True),
)

GET_CHANGELOG_DURING_PERIOD_SHAPE = shape_of(
    GET_CHANGELOG_DURING_PERIOD,
    Field(
        "row_max",
        INTEGER,
        f"how many rows — default {DEFAULT_LIMIT}, ceiling {LIMIT_CEILING}; "
        "a value outside that range is refused, not clamped",
        minimum=1,
        maximum=LIMIT_CEILING,
    ),
    Field("after_time", STRING,
          "only rows at or after this time (ISO 8601, as the answer's "
          "times are written)", iso8601=True),
    Field("before_time", STRING,
          "only rows at or before this time (ISO 8601, as the answer's "
          "times are written)", iso8601=True),
    project_text_field(),
)


class ReadSurface:
    """읽는 문들 — 뷰가 답하고 이 층은 꼴과 봉투만 진다."""

    def __init__(
        self,
        recall: RecallView,
        pinpoint: PinpointView,
        history: HistoryView,
        hierarchy: HierarchyView,
        graph: GraphView,
        todo: TodoMap,
        recency: RecencyView,
        expiry: ExpiryWatch,
        settings: SurfaceSettings,
        levels: ReliabilityLevels,
        delivered: Optional[DeliveredBodies] = None,
        catchup: Optional[IndexCatchup] = None,
        cursor_codec: Optional[SubtreeCursorCodec] = None,
        session_writes: Optional[SessionWrites] = None,
        held_roles: Callable[[], RoleSet] = lambda: UNDECLARED,
        waiting: Optional[WaitingWorkView] = None,
        upstream: Optional[UpstreamReports] = None,
        work_chains: Optional[WorkChains] = None,
        reviewer_stage_tags: Callable[[], Tuple[str, ...]] = tuple,
        work_stage_tags: Callable[[], Tuple[str, ...]] = tuple,
    ) -> None:
        """*delivered* 는 **recall이 무는 그 수명 장부**다.

        여기서 쓰는 것은 진입 확인 하나뿐이고(:meth:`DeliveredBodies.refreshed`)
        판정·기록은 :class:`RecallView` 가 그 벌을 직접 물어 진다. 안 주면 압축을
        관측하지 않는다 — 장부 없는 무대(시험·in-process)의 정상 형태다.

        *catchup* 은 **색인 커서**다 — 이 진입에서 형제 프로세스가
        눕힌 판을 색인에 들인다. 안 주면 끄는 것이 아니라 형제가 없는 무대다.

        *cursor_codec* 은 get_subtree 재개 좌표의 봉인기다 — 저장소
        binding에 매여 있어 조립이 준다. 안 주면 이 문이 좌표를 못 내므로
        ``cursor_text`` 를 받거나 다음 페이지가 남는 순간 loud로 죽는다.

        *session_writes* 는 부른 세션의 쓴 번호다 — ``get_unresolved_leaves``
        가 기점 인자 없이 오면 그 목록을 지도의 재료로 준다. 안 주면 세션을 모르는
        무대이고, 지도는 저장소 쓰기에서 선다.

        *held_roles* 는 부른 호출자가 지금 쥔 역할들의 합이다 — 지도는 그 TODO stage 로 행을 거르고,
        stage 를 지정하지 않은 검색은 그 대면 stage 안에서 찾는다. 안 주면 미선언이다.

        *levels* 는 node가 실리는 자리마다 싣는 신뢰 값의 조회다.
        """
        self._levels = levels
        self._held_roles = held_roles
        self._recall = recall
        self._pinpoint = pinpoint
        self._history = history
        self._hierarchy = hierarchy
        self._graph = graph
        self._todo = todo
        self._recency = recency
        self._expiry = expiry
        self._settings = settings
        self._delivered = delivered
        self._catchup = catchup
        self._cursor_codec = cursor_codec
        self._session_writes = session_writes
        # 밀린 일의 뷰 — 안 주면 그 문이 부를 때 loud로 죽는다.
        self._waiting = waiting
        # 상류 보고서의 장부 — 안 주면 그 문이 부를 때 loud로 죽는다.
        self._upstream = upstream
        self._work_chains = work_chains
        # 리뷰어의 stage(정의표의 종단 stage) — get_nodes 고지의 판정 재료.
        self._reviewer_stage_tags = reviewer_stage_tags
        # 이 저장소의 작업 축(정의표의 계산) — 고지가 고르는 node의 stage.
        self._work_stage_tags = work_stage_tags

    # ------------------------------------------------------------ recall

    def retrieve_nodes(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """번호를 모르는 자의 문 — 모집단은 **검색 가능 현행**뿐이다.

        읽는 문 중 **수명 장부를 무는 문은 이것 하나**라(§모듈), 압축으로 비운
        장부의 고지도 이 자리에서만 실린다. 성공하든 거절하든 확인은 똑같이 돈다
        — 거절만 반복하는 동안 압축이 지나가면 그 창에서 본문이 조용히 빠진다.
        """
        return self._answer(
            RETRIEVE_NODES,
            RETRIEVE_NODES_SHAPE,
            payload,
            self._retrieval_result,
            ledger_notices=self._ledger_notices(),
        )

    def _ledger_notices(self) -> Tuple[Notice, ...]:
        """압축으로 장부를 비웠으면 그 사실 — 장부가 없으면 조용하다."""
        if self._delivered is None:
            return ()
        return self._delivered.refreshed()

    def _retrieval_result(self, request: AcceptedRequest) -> Dict[str, Any]:
        """시간 축이 없으면 ``period`` 를 **아예 안 넘긴다**.

        :class:`RecallView` 는 «기본 창»을 *정체성*으로 본다(``period is
        _ALL_TIME``) — 같은 뜻의 무한 창을 새로 만들어 넘기면 스코프 객체가 서고
        모집단 문장이 «스코프 없음»에서 바뀐다. 뜻이 같은데 답의 문면이 달라지는
        자리라, 안 준 것은 안 준 채로 둔다.
        """
        period = self._period(request)
        if period is None:
            return recall_dict(
                self._recall.build(
                    query=request.text("query_text"),
                    budget=self._settings.budget(),
                    stage_tags=request.strings("stage_names"),
                    under=request.optional_integer("ancestor_no"),
                    card_total=self._settings.card_total(),
                    counts=self._retrieve_counts(request),
                    roles=self._held_roles(),
                ),
                self._levels,
            )
        return recall_dict(
            self._recall.build(
                query=request.text("query_text"),
                budget=self._settings.budget(),
                stage_tags=request.strings("stage_names"),
                under=request.optional_integer("ancestor_no"),
                period=period,
                after_time=request.text("after_time") or None,
                before_time=request.text("before_time") or None,
                card_total=self._settings.card_total(),
                counts=self._retrieve_counts(request),
                roles=self._held_roles(),
            ),
            self._levels,
        )

    def _retrieve_counts(self, request: AcceptedRequest) -> RetrieveCounts:
        """retrieve의 수 — 출력 15·후보 50은 고정이고, 문턱만 호출이 주거나 설정의 기본이다."""
        floor = request.optional_number("candidate_cosine_floor")
        return RetrieveCounts(
            output=RETRIEVE_OUTPUT_COUNT,
            candidates=RETRIEVE_CANDIDATE_COUNT,
            cosine_floor=self._settings.retrieve_candidate_floor() if floor is None else floor,
        )

    # ------------------------------------------------------------ 핀포인트

    def get_nodes(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """번호를 이미 아는 자의 문 — 검색 비용 0·결정론·상태 전부."""
        return self._answer(
            GET_NODES,
            GET_NODES_SHAPE,
            payload,
            lambda request: self._with_work_states(
                pinpoint_dict(
                    self._pinpoint.build(
                        numbers=request.integers("node_nos"),
                        budget=self._settings.budget(),
                    )
                )
            ),
            ledger_notices=self._ledger_notices(),
            result_notices=self._reading_notices,
        )

    def _reading_notices(self, answer: Mapping[str, Any]) -> Tuple[Notice, ...]:
        """번호로 읽은 답의 고지 — 축이 안 나가 본문을 미룬 닫음 node와 상류 보고서."""
        waiting = [
            int(entry["item"]["node_no"]) for entry in answer.get("entries", ())
            if isinstance(entry.get("item"), dict) and entry["item"].get("body_state") == BODY_AXIS_FIRST
        ]
        return (*axis_first_notices(waiting), *self._upstream_notice(answer))

    def _upstream_notice(self, answer: Mapping[str, Any]) -> Tuple[Notice, ...]:
        """리뷰어가 읽은 작업 축 node 가운데 이 대화가 상류 보고서를 아직 받지 않은 것.

        고지는 값만 싣는다 — 뜻은 get_nodes 설명의 REVIEW 줄이 나른다. 판정이 실패해도 답은 그대로 낸다.
        """
        try:
            writing = self._held_roles().writes
            if not set(writing) & set(self._reviewer_stage_tags()):
                return ()
            work_stages = self._work_stage_tags()
            reported = set() if self._upstream is None else self._upstream.reported_nos()
            nodes = sorted({
                int(entry["item"]["node_no"]) for entry in answer.get("entries", ())
                if entry.get("kind_tag") == LOOKUP_CURRENT and isinstance(entry.get("item"), dict)
                and entry["item"].get("stage_tag") in work_stages
            } - reported)
        except Exception:  # noqa: BLE001 — 고지가 답을 막지 않는다
            logger.exception("get_nodes — the upstream report notice could not be judged why=upstream_notice_failed")
            return ()
        if not nodes:
            return ()
        logger.debug("get_nodes — upstream_report_available for %s (writing stages %s)", nodes, list(writing))
        return (Notice(kind=NOTICE_UPSTREAM_REPORT_AVAILABLE,
                       values={"node_nos": nodes, "next_tool": GET_UPSTREAM_REPORT}),)

    # ------------------------------------------------------------ 이력 2단계

    def get_changelog_of_node(
        self, payload: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """1단계 — 판 열 전수 + 시스템 사건. **본문 없음**.

        ★이름이 대상어를 :meth:`get_changelog_during_period` 와 나눠 쓴다:
        같은 판·이행 열을 이 문은 **번호**로 자르고 그 문은 **시각**으로
        자른다 — 자르는 축이 동사 뒤의 조건으로 붙는다.
        """
        return self._answer(
            GET_CHANGELOG_OF_NODE,
            GET_CHANGELOG_OF_NODE_SHAPE,
            payload,
            lambda request: history_track_dict(
                self._history.track(request.integer("node_no"))
            ),
        )

    def get_node_revision(
        self, payload: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """2단계 — 판 좌표 단건. 좌표는 1단계에서만 나온다."""
        return self._answer(
            GET_NODE_REVISION,
            GET_NODE_REVISION_SHAPE,
            payload,
            lambda request: {
                **version_dict(
                    self._history.snapshot(
                        request.integer("node_no"),
                        request.integer("revision_ordinal"),
                    ),
                    self._levels,
                ),
                # 닫음 node 의 그때-판도 그 축과 함께 나간다.
                **axes_dict(self._history.axis_of(request.integer("node_no"))),
            },
            ledger_notices=self._ledger_notices(),
        )

    # ------------------------------------------------------------ 계층구조

    def get_subtree(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """파생 트리(현재 상위 축) 전수 — 상태 필터는 인자로 고른다."""
        return self._answer(
            GET_SUBTREE, GET_SUBTREE_SHAPE, payload, self._subtree_result
        )

    def get_unresolved_leaves(
        self, payload: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """아직 닫히지 않은 잎만 — 조상은 줄이 아니라 문맥으로 실린다.

        ★**제 문으로 갈렸다**: 옛 ``hierarchy(todo=true)`` 는 한
        인자의 값으로 모집단·기본 기점·예산 칸이 통째로 바뀌던 자리라, 두 답의
        인자 집합이 각자 고정인 두 문으로 선다.
        """
        return self._answer(
            GET_UNRESOLVED_LEAVES,
            GET_UNRESOLVED_LEAVES_SHAPE,
            payload,
            self._unresolved_leaves_result,
        )

    def _subtree_result(self, request: AcceptedRequest) -> Dict[str, Any]:
        """한 페이지 — 좌표가 없으면 첫 페이지, 있으면 그 위치부터.

        좌표가 오면 원질의는 **좌표의 것**이다: 같이 온 질의 인자는 좌표가 결속한
        값과 같아야 하고(다르면 그 인자를 가리키는 FIX_ARGUMENT), 안 온 인자는
        좌표에서 물려받는다. 세대 대조가 기점 판정보다 먼저다 — 기점이 그사이
        지워졌으면 그것도 «트리가 바뀌었다»이기 때문이다.
        """
        query = self._subtree_query(request)
        start = 0
        cursor_text = request.text("cursor_text") or None
        generation = self._hierarchy.generation()
        if cursor_text is not None:
            cursor = self._opened_cursor(cursor_text)
            self._query_matches(request, query, cursor.query)
            query = cursor.query
            if cursor.generation != generation:
                logger.info(
                    "get_subtree — cursor generation (%s) is not the tree's "
                    "(%s): START_OVER tree_changed",
                    cursor.generation.coordinates(),
                    generation.coordinates(),
                )
                raise SurfaceRejection(
                    GET_SUBTREE,
                    Refusal(
                        "tree_changed",
                        {"reason_tag": REASON_TREE_CHANGED},
                    ),
                )
            start = cursor.position
        traversal = self._hierarchy.traversal(
            origin=query.root_no,
            states=query.state_tags,
            max_depth=query.depth_max,
            node_budget=query.node_max,
            stages=query.stage_tags,
        )
        return subtree_page(
            traversal,
            start,
            query.char_max,
            lambda position: self._codec().sealed(
                SubtreeCursor(query, generation, position)
            ),
            self._levels,
            self._work_lookup(GET_SUBTREE),
        )

    def _subtree_query(self, request: AcceptedRequest) -> SubtreeQuery:
        """이번 요청의 유효 질의 — 안 준 예산은 기본값(정책의 천장)으로 선다."""
        return SubtreeQuery(
            root_no=request.optional_integer("subtree_root_no"),
            state_tags=request.strings("state_tags"),
            depth_max=request.optional_integer("depth_max"),
            node_max=self._node_max(request, GET_SUBTREE),
            char_max=self._within(
                GET_SUBTREE,
                "char_max",
                request.optional_integer("char_max"),
                self._settings.tree_max_chars(),
                floor=TREE_MIN_CHARS,
            ),
            stage_tags=request.strings("stage_names"),
        )

    def _opened_cursor(self, text: str) -> SubtreeCursor:
        try:
            return self._codec().opened(text)
        except CursorUnreadable as unreadable:
            logger.info(
                "get_subtree — cursor_text refused: %s", unreadable
            )
            raise SurfaceRejection(
                GET_SUBTREE,
                argument_refusal(
                    "subtree_cursor_unreadable",
                    "cursor_text", "next_cursor_text", text
                ),
            ) from unreadable

    @staticmethod
    def _query_matches(
        request: AcceptedRequest, asked: SubtreeQuery, bound: SubtreeQuery
    ) -> None:
        """좌표와 함께 온 질의 인자는 좌표가 결속한 값과 같아야 한다."""
        pairs = (
            ("subtree_root_no", asked.root_no, bound.root_no),
            ("state_tags", asked.state_tags, bound.state_tags),
            ("depth_max", asked.depth_max, bound.depth_max),
            ("node_max", asked.node_max, bound.node_max),
            ("char_max", asked.char_max, bound.char_max),
            ("stage_names", asked.stage_tags, bound.stage_tags),
        )
        for name, given, kept in pairs:
            if not request.has(name) or given == kept:
                continue
            raise SurfaceRejection(
                GET_SUBTREE,
                argument_refusal(
                    "cursor_query_mismatch",
                    name,
                    list(kept) if isinstance(kept, tuple) else kept,
                    list(given) if isinstance(given, tuple) else given,
                ),
            )

    def _codec(self) -> SubtreeCursorCodec:
        if self._cursor_codec is None:
            raise RuntimeError(
                "get_subtree needs a cursor codec to resume or to hand out "
                "a next page — the assembly did not give one"
            )
        return self._cursor_codec

    def _unresolved_leaves_result(
        self, request: AcceptedRequest
    ) -> Dict[str, Any]:
        # 기점은 두 문이 **같은 이름**을 쓴다 — 안 주면 이 문은
        # 부른 세션의 쓴 번호에서 선다.
        origin = request.optional_integer("subtree_root_no")
        written = (
            self._session_writes.written_nos()
            if origin is None and self._session_writes is not None
            else None
        )
        return todo_dict(
            self._todo.build(
                max_chars=self._within(
                    GET_UNRESOLVED_LEAVES,
                    "char_max",
                    request.optional_integer("char_max"),
                    self._settings.todo_map_max_chars(),
                ),
                origin=origin,
                max_depth=request.optional_integer("depth_max"),
                node_budget=self._node_max(request, GET_UNRESOLVED_LEAVES),
                recent_written_nos=written,
                # 새 인자 없이 호출자가 쥔 역할을 쓴다.
                roles=self._held_roles(),
            ),
            self._levels,
        )

    def get_waiting_work(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """밀린 일 — 맨 위 concept마다 한 줄과 할 수 있는 일의 앞 행."""
        return self._answer(
            GET_WAITING_WORK, GET_WAITING_WORK_SHAPE, payload, self._waiting_work_result
        )

    def _waiting_work_result(self, request: AcceptedRequest) -> Dict[str, Any]:
        if self._waiting is None:
            raise RuntimeError(
                "this read surface was built without the waiting work view; only an "
                "assembled surface answers get_waiting_work"
            )
        report = self._waiting.report(
            GET_WAITING_WORK,
            request.optional_integer("origin_no"),
            roles=self._held_roles(),
        )
        return waiting_work_dict(
            report,
            self._within(
                GET_WAITING_WORK,
                "char_max",
                request.optional_integer("char_max"),
                self._settings.todo_map_max_chars(),
            ),
        )

    def _work_lookup(
        self, surface: str
    ) -> Optional[Callable[[int], Dict[str, Any]]]:
        """node 번호 → 일 상태 칸 — 한 판에 계산 한 번, 뷰가 없으면 칸도 없다."""
        if self._waiting is None:
            return None
        state = self._waiting.state_of_every_generation(surface)
        return lambda node_no: node_work_state_dict(node_work_state(state, node_no))

    def _with_work_states(self, answer: Dict[str, Any]) -> Dict[str, Any]:
        """get_nodes의 현행 항목마다 node_state에 일 상태 칸을 더한다."""
        lookup = self._work_lookup(GET_NODES)
        if lookup is None:
            return answer
        for entry in answer.get("entries", ()):
            item = entry.get("item")
            if not isinstance(item, dict) or "node_state" not in item:
                continue
            item["node_state"].update(lookup(int(item["node_no"])))
        return answer

    def _node_max(self, request: AcceptedRequest, surface: str) -> int:
        return self._within(
            surface,
            "node_max",
            request.optional_integer("node_max"),
            self._settings.tree_node_budget(),
        )

    # ------------------------------------------------------------ 연결관계도

    def get_links_around_nodes(
        self, payload: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """위상만 답한다 — 요지·본문은 안 싣는다. 물러난 노드는 정상 노드."""
        return self._answer(
            GET_LINKS_AROUND_NODES,
            GET_LINKS_AROUND_NODES_SHAPE,
            payload,
            self._links_result,
        )

    def _links_result(self, request: AcceptedRequest) -> Dict[str, Any]:
        return graph_dict(
            self._graph.build(
                seeds=request.integers("seed_nos"),
                radius=request.integer("radius_max"),
                node_budget=self._within(
                    GET_LINKS_AROUND_NODES,
                    "node_max",
                    request.optional_integer("node_max"),
                    self._settings.graph_node_budget(),
                ),
            ),
            self._levels,
        )

    # ------------------------------------------------------------ 상류 보고서

    def get_upstream_report(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """리뷰 참고 보고서 한 조각 — 첫 호출은 node_no로 보고서를 고정하고, 다음은 cursor_text로 잇는다."""
        return self._answer(GET_UPSTREAM_REPORT, GET_UPSTREAM_REPORT_SHAPE, payload, self._upstream_result,
                            ledger_notices=self._ledger_notices(), result_notices=self._held_notices)

    def _upstream_result(self, request: AcceptedRequest) -> Dict[str, Any]:
        if self._upstream is None:
            raise RuntimeError("get_upstream_report needs its report book — the assembly did not give one")
        char_max = None
        if request.has("char_max"):
            char_max = self._within(GET_UPSTREAM_REPORT, "char_max", request.optional_integer("char_max"),
                                    self._settings.tree_max_chars(), floor=TREE_MIN_CHARS)
        node_no = request.optional_integer("node_no")
        cursor_text = request.text("cursor_text") or None
        if cursor_text is not None:
            return self._upstream.next(cursor_text, node_no, char_max)
        if node_no is None:
            raise SurfaceRejection(GET_UPSTREAM_REPORT, argument_refusal(
                "upstream_target_missing",
                "node_no", "a node number, or cursor_text to read the next piece", None))
        return self._upstream.first(node_no, self._settings.tree_max_chars() if char_max is None else char_max)

    def _held_notices(self, piece: Mapping[str, Any]) -> Tuple[Notice, ...]:
        """축이 이 문맥에 안 나가 글을 미룬 닫음 node 의 고지."""
        return axis_first_notices(sorted({
            int(item["node_no"]) for item in piece.get("items", ()) if item.get("body_state") == BODY_AXIS_FIRST
        }))

    # ------------------------------------------------------------ 함수에 넣는 chain

    def get_work_chain_omitting_bodies_in_context(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """chain 한 조각 — 이 문맥이 아는 글은 번호로, 나머지는 본문으로."""
        return self._answer(GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT, GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT_SHAPE,
                            payload, self._work_chain_result, ledger_notices=self._ledger_notices(),
                            result_notices=self._held_notices)

    def _work_chain_result(self, request: AcceptedRequest) -> Dict[str, Any]:
        if self._work_chains is None:
            raise RuntimeError("the work chain needs its book — the assembly did not give one")
        char_max = self._settings.tree_max_chars()
        if request.has("char_max"):
            char_max = self._within(GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT, "char_max",
                                    request.optional_integer("char_max"), char_max, floor=TREE_MIN_CHARS)
        cursor_text = request.text("cursor_text") or None
        if cursor_text is not None:
            return self._work_chains.next(cursor_text, char_max)
        if not request.has("node_nos"):
            raise SurfaceRejection(GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT, argument_refusal(
                "work_chain_target_missing", "node_nos",
                "node numbers, or cursor_text to read the next piece", None))
        return self._work_chains.first(request.integers("node_nos"), char_max)

    # ------------------------------------------------------------ 최근활동

    def get_changelog_during_period(
        self, payload: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """번호를 모르는 자의 둘째 문 — 축이 뜻이 아니라 **시각**이다.

        본문을 안 내보내므로 **수명 장부를 물지 않는다**(§모듈) — 물려받지도
        적지도 않고, 그래서 압축 고지도 여기 서지 않는다.

        ★**구간은 인자로 좁힌다**: 양끝을 안 주면 전 구간이라 종전과
        같은 답이고, 준 만큼만 닫힌다. 인자도 답도 ISO 8601이라 **답에서 본
        시각을 그대로 되물을 수 있다** — 저장의 꼴(epoch 초)로 되돌리는 변환은
        이 층이 지고(그 자리에서 두 끝이 «칸의 시작»과 «다음 눈금»이 된다), 본체와
        저장은 float 그대로 비교한다.
        """
        return self._answer(
            GET_CHANGELOG_DURING_PERIOD,
            GET_CHANGELOG_DURING_PERIOD_SHAPE,
            payload,
            self._changelog_during_period_result,
        )

    def _changelog_during_period_result(
        self, request: AcceptedRequest
    ) -> Dict[str, Any]:
        after_text = request.text("after_time") or None
        before_text = request.text("before_time") or None
        self._ordered_period(after_text, before_text)
        return recency_dict(
            self._recency.build(
                request.optional_integer("row_max"),
                after=(
                    None if after_text is None
                    else inclusive_start_time(after_text)
                ),
                before=(
                    None if before_text is None
                    else exclusive_end_time(before_text)
                ),
            ),
            self._levels,
        )

    @staticmethod
    def _ordered_period(
        after_text: Optional[str], before_text: Optional[str]
    ) -> None:
        """뒤집힌 구간은 **거절**이다 — 빈 답으로 접지 않는다.

        선언이 못 지는 이유는 :meth:`_within` 과 같은 결이다: 이 판정은 인자
        **둘의 관계**라 한 인자의 선언에 담기지 않는다. 빈 결과로 답하면 «그
        구간에 아무것도 없다»와 «구간을 거꾸로 적었다»가 같은 답이 된다.

        실은 값은 **부르는 쪽이 보낸 문자열 그대로**다 — 고칠 자리를 가리키는
        거절이라 그쪽의 어휘로 말해야 한다.
        """
        if after_text is None or before_text is None:
            return
        after = parsed_time(after_text)
        before = parsed_time(before_text)
        # 꼴은 선언이 이미 지켰다 — 여기 오는 문자열은 언제나 읽힌다.
        assert after is not None and before is not None
        if after <= before:
            return
        raise SurfaceRejection(
            GET_CHANGELOG_DURING_PERIOD,
            argument_refusal(
                "period_reversed",
                "after_time", {"max": before_text}, after_text
            ),
        )

    # ------------------------------------------------------------------ 내부

    def _answer(
        self,
        surface: str,
        shape: Any,
        payload: Mapping[str, Any],
        build: Callable[[AcceptedRequest], Dict[str, Any]],
        ledger_notices: Tuple[Notice, ...] = (),
        result_notices: Optional[Callable[[Mapping[str, Any]], Tuple[Notice, ...]]] = None,
    ) -> Dict[str, Any]:
        """읽기 표면 하나의 공통 뼈대 — 봉투·만료 고지·거절 두 갈래.

        *ledger_notices* 는 장부를 무는 문만 실어 보낸다(§모듈) — 부르는 쪽이
        **build 앞에서** 확인을 마치므로 진입 확인이 응답의 계산과 섞이지 않는다.

        ★**색인 커서가 맨 앞이다**: 이 진입의 검색이 보는 색인은
        형제 프로세스가 눕힌 것까지 든 색인이어야 하므로, 커서 전진이 ``build``
        보다 먼저 돈다. 정상 경로에서 커서는 조용하고 못 들인 자리만 문장이 된다.
        """
        catchup = () if self._catchup is None else self._catchup.catch_up()
        notices = (*catchup, *self._expiry.notices(), *ledger_notices)
        try:
            result = build(shape.accept(payload))
            if result_notices is not None:
                notices = (*notices, *result_notices(result))
            return answered(surface, result, notices)
        except SurfaceRejection as rejection:
            return refused(surface, surface_rejection_dict(rejection), notices)
        except ReadRejection as rejection:
            return refused(surface, read_rejection_dict(rejection), notices)

    @staticmethod
    def _within(
        surface: str,
        name: str,
        asked: Optional[int],
        ceiling: int,
        floor: int = 1,
    ) -> int:
        """부르는 쪽의 예산은 **천장 이하로만** — 넘으면 깎지 않고 거절한다.

        선언이 못 지는 유일한 범위다: 천장이 **운용 자리표**(settings)라 도구를
        세우는 시점에 값이 없다. 그래서 판정만 여기 서고 꼴은 선언이 내는 것과
        똑같다 — 같은 코드·같은 값 키라 받는 쪽에는 층이 안 보인다.
        """
        if asked is None:
            return ceiling
        if floor <= asked <= ceiling:
            return asked
        raise SurfaceRejection(
            surface,
            argument_refusal("budget_outside_ceiling", name, {"min": floor, "max": ceiling}, asked),
        )

    @staticmethod
    def _period(request: AcceptedRequest) -> Optional[TimeRange]:
        """ISO 8601 두 끝 → 시간 창. 양끝이 다 비면 ``None``(축 자체가 없다).

        꼴은 **선언이 이미 지켰다** — 여기 오는 문자열은 언제나
        읽히므로 이 자리에 파싱 실패의 갈래가 없다.
        """
        start = parsed_time(request.text("after_time") or "")
        end = parsed_time(request.text("before_time") or "")
        if start is None and end is None:
            return None
        return TimeRange(start, end)

