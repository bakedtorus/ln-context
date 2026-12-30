"""tool_catalog — 표면 전수를 wire의 tool 목록으로 (계약).

계약 §0: «쓰기 셋(추가·수정·삭제) ⊥ 읽기 다섯. **이 밖의 동사는 표현이 존재하지
않는다**». 이 목록이 그 문장의 실물이다 — 여기 없는 이름은 부를 수 없다.

문이 열여덟인 이유(조건은 인자가 아니라 **이름**이
나른다):

- 추가가 **초안 + 확정 + 폐기**로 펼쳐지고, 확정이 «그대로 ⊥ 고쳐서 × 일반 ⊥
  판정»의 넷으로 갈려 여섯이 된다. 호출 모드를 플래그로 고르지
  않아 각 문의 필수 인자는 고정이다.
- 이력열람이 **2단계**로 둘 — 구조 전수 ⊥ 판 좌표. 인자가 다르고 순서가
  구조로 강제되므로 한 문에 뭉치면 그 강제가 문면으로 내려간다.
- 계층구조도 **둘**이다 — 트리 전수 ⊥ 아직 닫히지 않은 잎만. 한 인자의 값으로
  모집단·기본 기점·예산 칸이 통째로 바뀌던 자리라 문이 갈렸다.
- 결론 인수 표시가 **하나** — 이미 누운 인용에 «이
  reflection의 결론을 전량 이어받는다»는 역할을 나중에 다는 유일한 문이다. 새
  간선을 만들지 않으므로 «간선을 사후에 더하는 문은 없다»는 그대로 참이다.
- 수정은 **대체 하나**다 — 정정(같은 글에 더하기)의 문이 내려왔다.
  대체가 같은 필요를 더 정직하게 지기 때문이다: 정정은 판을 갈아 끼워 읽던 사람이
  읽던 글을 조용히 바꾸고, 대체는 새 글을 세워 두 글이 다 남는다.
- 삭제의 문은 **없다** — 요건이 공집합이라 모든 요청을 거절하고 있었고,
  광고된 채 언제나 거절하는 문은 «왜 없나»를 말하는 것이 아니라 없는 능력을 있다고
  말하는 것이다.
- 이동이 **둘**(·  — 상위만 옮기는 것 ⊥ 자리 =(상위, 층
  태그) 전부를 옮기는 것. 잘못 매단 것을 지우는 대신 옮기는 문이라, 잠긴 삭제
  옆에 열린 채로 선다.
- 최근 변화가 **시각 축의 입구**로 하나 — 번호를 모르는 자의 문이 둘이
  되는데 축이 다르다(유사도 ⊥ 시각). 열린 잎의 문으로 접히지 않는 이유는 모집단이
  다르기 때문이다: 그 문은 열린 잎만 보고 이 문은 사건 열 전부를 본다. 그 문과
  이력열람 1단계는 **같은 판·이행 열을 각자 다른 축으로 자르므로** 대상어를
  나눠 쓴다: ``get_changelog_of_node`` 는 번호로,
  ``get_changelog_during_period`` 는 시각으로 자른다.
- 백업이 **저장소 밖으로 나가는 유일한 문**으로 하나 — 나머지가 항목의 내용을
  다루는 동안 이 문만 저장소 전량을 git이 나를 텍스트로 눕힌다. 인자가 0이라
  광고되는 것은 이름과 설명뿐이다(:mod:`~lncontextservice.surface.archive_surface` —
  범위도 자리도 고를 것이 없다).

★**이름이 조건을 나른다**: ``move_subtree_if_none_resolved`` 처럼
거절의 조건이 이름에 있으면 설명이 그 조건을 다시 길게 적지 않아도 된다. 설명은
«무엇을 하고 무엇을 거절하는가»를 낯선 독자가 읽을 수 있는 만큼만 적는다 —
저장소 안에서만 통하는 은어(예약·등재·매듭·대면)를 쓰지 않는다.

★**문면은 이 모듈이 아니라 카탈로그가 진다**(:mod:`lncontext.interface_text` ·
``tool.<이름>`` 키). 여기 남는 것은 **조립**뿐이다 — 어느 표면에 어느 키를
붙이고, 어휘를 나르는 셋에 무엇을 채워 넣는가. 한 편은 여섯 절을 이 차례로
갖는다: 한 줄 정의 · USE WHEN/NOT WHEN · ARGUMENTS · REFUSED WHEN ·
EFFECT(읽는 문은 READS) · RETURNS. 저장소 전체에 걸린 규칙(이미 보여 준 것·네
해상도·전이 표)은 ``create_draft`` 와 ``retrieve_nodes`` 의 NOTES 절에만 선다.
ARGUMENTS 절의 이름·꼴·필수 여부는 :class:`~lncontextservice.surface.request_shape.
RequestShape` 와 시험이 대조한다 — 설명과 스키마가 갈리는 자리를 구조로 막는다.

설명문은 부르는 쪽(LLM)이 읽는 자리라 영어로 쓰고, **어휘 값은 토큰 그대로** 싣는다
— 그 값이 실제로 저장소에 들어가는 문자열이고, 정본은 카탈로그다.

★**문의 «부류»(접근점·탐색·일반)도 이 표가 정본이다**(:attr:`ToolSpec.tool_class`
· :func:`tool_classes`). 창 압축이 어느 결과를 뼈대로 남길지 그 열로 정하는데
(:mod:`~lncontext.window.item_coordinate_port`), 창 쪽에 이름 목록을 한 벌 더 두면
문이 하나 늘 때마다 둘 중 하나가 조용히 낡는다. 부류는 **광고되지 않는다** — 부르는
쪽이 고르는 데 쓰는 사실이 아니다.

★**층 어휘를 나르는 설명은 상수가 아니라 조립이다**: 도메인을 갈아 끼운 저장소
(저장소 옆 ``domain.json``)에서 설명이 기본 사슬을 말하면, 부르는 쪽은 제 어휘를 R20
거절로만 배우게 된다. 그래서 어휘가 실리는 자리 셋(초안의 전이 표·유사도 검색의
스코프 어휘·층 이동의 ``new_stage_tag`` 자리)은 :class:`~lncontextservice.surface.
process_narration.ProcessNarration` 이 **기동에서 한 번** 렌더한다. 나머지 문면은
어휘와 무관하므로 상수 그대로다.

기본 사슬의 **층별 산문과 매뉴얼 경로**는 그 사슬에서만 참이라 갈림 뒤에 선다 —
갈림의 눈금은 «주입했는가»가 아니라 «표가 기본과 같은가»다(:meth:`~lncontext.
body.process_definition.ProcessDefinition.is_default`).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from typing import AbstractSet, Any, Callable, Dict, FrozenSet, Mapping, Optional, Tuple, cast

from lncontext.body.node_index import node_index_legend
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.product_stages import product_process_definition
from lncontext.body.stage_retirement import unspoken_of
from lncontext.body.structured_specs import KIND_CONCEPT, KIND_NOUN
from lncontext.body.write_thresholds import BODY_MAX_CHARS_DEFAULT
from lncontext.interface_text import (
    ENGLISH,
    decision_relevance_meanings_line,
    ROLE_POLICY_ANNOUNCED_TOKENS,
    ROLE_POLICY_ANNOUNCED_UNKNOWN,
    SCOPE_READ,
    SCOPE_TOKENS,
    SCOPE_WRITE,
    refused_when_section,
    text,
)
from lncontextservice.access.request_wire import WAITING_TOOL_CEILING_SECONDS
from lncontextservice.surface.other_project_reads import OTHER_PROJECT_DOORS, route_other_project
from lncontextservice.surface.archive_surface import (
    EXPORT_DIRECTORY_NAME,
    EXPORT_SHAPE,
    LEGACY_EXPORT_DIRECTORY_NAME,
)
from lncontextservice.surface.process_narration import ProcessNarration
from lncontextservice.surface.project_message_doors import (
    GET_PROJECT_MESSAGES,
    GET_PROJECT_MESSAGES_SHAPE,
    GET_UNREAD_PROJECT_MESSAGES,
    GET_UNREAD_PROJECT_MESSAGES_SHAPE,
    SEND_PROJECT_MESSAGE,
    SEND_PROJECT_MESSAGE_SHAPE,
    WAIT_FOR_PROJECT_MESSAGE,
    WAIT_FOR_PROJECT_MESSAGE_SHAPE,
)
from lncontextservice.surface.delivered_bodies import DeliveredBodies
from lncontextservice.surface.request_shape import RequestShape
from lncontextservice.surface.structured_draft_doors import CREATE_SHAPES, MODIFY_SHAPES
from lncontextservice.surface.surface_response import with_notices
from lncontextservice.surface.surface_settings import (
    RETRIEVE_CANDIDATE_COUNT,
    RETRIEVE_OUTPUT_COUNT,
    SurfaceSettings,
)
from lncontextservice.surface.service_assembly import (
    ConversationSurfaces,
    ServiceAssembly,
)
from lncontextservice.surface.write_shapes import (
    draft_text_shapes,
    storeless_draft_text_shapes,
    COMMIT_DRAFT_AS_VERDICT_SHAPE,
    COMMIT_DRAFT_SHAPE,
    DISCARD_DRAFT_SHAPE,
    CANCEL_NODE_DEFERRAL_SHAPE,
    CLAIM_PARENT_COVERAGE_SHAPE,
    CLOSE_NODE_AS_LEGACY_SHAPE,
    MARK_CITATION_AS_TAKEOVER_SHAPE,
    DEFER_NODE_UNTIL_SHAPE,
    MARK_FOLLOWUP_SHAPE,
    SET_NODE_PRIORITY_SHAPE,
    MOVE_CONCEPT_SUBTREE_SHAPE,
    MOVE_LEAF_TO_OTHER_STAGE_SHAPE,
    MOVE_SUBTREE_SHAPE,
    DECLARE_ROLES_SHAPE,
    SPLIT_SHAPE,
    SUPERSEDE_SHAPE,
)
from lncontextservice.surface.recovery_surface import (
    APPLY_SHAPE,
    DECIDE_SHAPE,
    GET_SHAPE as GET_RECOVERY_SHAPE,
    ORIGIN_SHAPE,
    PLAN_SHAPE,
    REHEARSE_SHAPE,
)
from lncontextservice.surface.read_surface import (
    GET_CHANGELOG_DURING_PERIOD_SHAPE,
    GET_CHANGELOG_OF_NODE_SHAPE,
    GET_LINKS_AROUND_NODES_SHAPE,
    GET_NODES_SHAPE,
    GET_NODE_REVISION_SHAPE,
    GET_SUBTREE_SHAPE,
    GET_UNRESOLVED_LEAVES_SHAPE,
    GET_UPSTREAM_REPORT_SHAPE,
    GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT_SHAPE,
    GET_WAITING_WORK_SHAPE,
    RETRIEVE_NODES_SHAPE,
)
from lncontext.window.item_coordinate_port import (
    TOOL_ACCESS,
    TOOL_GENERAL,
    TOOL_SEARCH,
)

@dataclass(frozen=True)
class ToolSpec:
    """tool 하나 — 이름·설명·받는 것의 선언·부를 자리·**부류**."""

    name: str
    description: str
    shape: RequestShape
    call: Callable[[Mapping[str, Any]], Dict[str, Any]]
    # ★**부류는 창 압축이 읽는 칸이고 이 표가 그 정본이다**(:mod:`~lncontext.
    # window.item_coordinate_port`). 창은 어느 이름이 접근점인지를 스스로 알면
    # 안 된다 — 목록을 두 벌 두면 문이 하나 늘 때마다 둘 중 하나가 조용히 낡고,
    # 그 낡음은 «왜 이 등재가 접혔지»로만 드러난다.
    #
    # ★**기본값이 일반인 이유**: 부류를 안 적은 문은 «번호를 안 나르는 도구»이고,
    # 그것이 :func:`~lncontext.window.item_coordinate_port.
    # classify_by_default_table` 의 표 밖 규칙과 같은 답이다.
    tool_class: str = TOOL_GENERAL
    # 목록을 내기 전에 쓰는 호출 자리 — 이 문의 설명이 호출자에게 전달된 적 없을 때
    # 서버가 ``call`` 대신 부른다. 설명에 실린 값을 호출에 묶는 문만 채우고(지금은
    # declare_roles 하나), 비어 있으면 서버는 언제나 ``call`` 을 부른다. 부를 자리를 갈아
    # 끼우는 쪽은 :meth:`rewired` 로 둘을 함께 갈아 끼운다.
    call_before_listing: Optional[Callable[[Mapping[str, Any]], Dict[str, Any]]] = None
    # ★**접근 태그는 그 문이 요구하는 자격 범위다**: ``read`` 는 노드
    # 정본을 바꾸지 않는 문, ``write`` 는 바꾸거나 번호를 예약하거나 저장소 밖으로
    # 내보내는 문이다. 이 표는 **값만** 나른다 — 어느 자격이 어느 범위를 쥐고 무엇을
    # 부를 수 있나의 판정은 :mod:`~lncontextservice.access.credential_scope` 가 진다. 기본값을
    # 두지 않는다: 새 문이 제 범위를 안 밝히면 조용히 어느 쪽으로도 서지 않고 그
    # 자리에서 선언 오류로 죽는다.
    access_tag: str = field(kw_only=True)

    def __post_init__(self) -> None:
        if self.access_tag not in SCOPE_TOKENS:
            raise ValueError(
                f"tool {self.name!r} carries access_tag {self.access_tag!r} — "
                f"it has to be one of {SCOPE_TOKENS}"
            )

    def rewired(
        self,
        wrap: Callable[
            [Callable[[Mapping[str, Any]], Dict[str, Any]]],
            Callable[[Mapping[str, Any]], Dict[str, Any]],
        ],
    ) -> "ToolSpec":
        """부를 자리 둘(``call`` · ``call_before_listing``)을 *wrap* 으로 함께 감싼 문.

        한쪽만 감싸면 목록 전 호출이 그 감싸기(호출 경계 같은 것)를 건너뛴다.
        """
        before = self.call_before_listing
        return replace(
            self,
            call=wrap(self.call),
            call_before_listing=None if before is None else wrap(before),
        )

    def advertised(self) -> Dict[str, Any]:
        """``tools/list`` 가 싣는 꼴 — 스키마는 **선언 한 자리**에서 나온다.

        ★**부류는 광고하지 않는다**: 부르는 쪽(LLM)이 고르는 데 쓰는 사실이
        아니라 우리 창이 접을 때 읽는 사실이라, 광고에 실으면 문면 예산만 먹고
        아무도 안 읽는다.
        """
        return {
            "name": self.name,
            "description": self.description,
            "inputSchema": self.shape.json_schema(),
        }


def _stage_prose(narration: ProcessNarration) -> str:
    """층별 산문의 갈림 — 눈금은 «기본 산문이 이 표에서 참인가»다.

    기본 그 자체면 산문만, 기본 사슬을 내장한 도메인(기본 + 창고 갈래)이면
    산문에 정본 안내가 더해지고(내장 밖 태그의 뜻은 설정이 정하므로), 내장이
    깨진 도메인이면 정본 안내만 선다 — 없는 층의 산문은 참일 수 없다.
    """
    canon = narration.domain_canon_note()
    if narration.is_default_domain():
        return narration.default_prose()
    if narration.carries_default_prose():
        return "\n\n".join((narration.default_prose(), canon))
    return canon


class StorelessSurfaceSettings(SurfaceSettings):
    """저장소를 만나기 전의 광고가 쓰는 표면 예산 — 본문 상한을 모른다고 말한다.

    Hermes 등록과 PendingStore 서버는 세션과 저장소를 만나기 전에 문을 광고하고, Hermes 한 프로세스는 여러 프로젝트를
    나른다. 그래서 이 광고에는 한 저장소의 상한이 설 수 없다 — 수를 지어내지 않고 «그 저장소의 상한»이라고 적는다.
    """

    def body_limit_known(self) -> bool:
        return False


def _body_limit_text(settings: SurfaceSettings) -> str:
    """설명의 body_text 줄에 들 상한 글 — 아는 조립은 그 수, 저장소 전의 광고는 «그 저장소의 상한»이다."""
    if settings.body_limit_known():
        return text("tool.body_limit.known", ENGLISH, body_max_chars=settings.body_max_chars())
    return text("tool.body_limit.storeless", ENGLISH, body_limit_default=BODY_MAX_CHARS_DEFAULT)


def _quote_budget(settings: SurfaceSettings) -> Dict[str, object]:
    """본문을 싣는 문 셋의 QUOTE BUDGET 절 — **조립 정책의 유효값**.

    값객체 :class:`~lncontext.verbatim.quotation_budget.QuotationBudget` 의 단독
    기본값을 읽지 않는다: 제품이 실제로 쓰는 예산은 조립이 주입한 값이고, 설명이
    다른 숫자를 말하면 부르는 쪽이 잘린 본문의 크기를 잘못 짐작한다. node당 수는 본문 상한이라,
    저장소 전의 광고는 그 수 대신 «그 저장소의 본문 상한»을 적는다.
    """
    return {
        "quote_per_hit": (settings.quote_per_hit() if settings.body_limit_known()
                          else text("tool.quote_per_hit.storeless", ENGLISH)),
        "quote_total": settings.quote_total(),
    }


def tool_description(tool_name: str, table: str = ENGLISH, **params: object) -> str:
    """도구 설명 한 편 — REFUSED WHEN 절은 카탈로그의 문 → 코드 표에서 코드마다 한 줄로 조립한다."""
    return text(
        f"tool.{tool_name}", table, refused_when=refused_when_section(tool_name, table), **params
    )


def create_draft_doc(
    narration: ProcessNarration, settings: SurfaceSettings
) -> str:
    """초안 설명 — 전이 표 전량이 실리고, 층별 산문은 그것이 참인 표에서만 선다."""
    return tool_description(
        "create_draft",
        ENGLISH,
        transition_table=narration.transition_table(),
        stage_prose=_stage_prose(narration),
        node_index_legend=node_index_legend(),
        body_limit_text=_body_limit_text(settings),
        **_quote_budget(settings),
    )


# 본문을 받는 확정 문 둘 — 설명의 body_text 줄이 그 저장소의 본문 상한을 싣는다.
_BODY_TAKING_COMMIT_TOOLS = frozenset({"modify_and_commit_draft", "modify_and_commit_draft_as_verdict"})


def commit_doc(tool_name: str, settings: Optional[SurfaceSettings] = None) -> str:
    """확정 문 넷의 설명 — 표류 거절의 node 인덱스 글자표를 :mod:`~lncontext.body.node_index` 의
    표에서 짓는다. 결정 관련도를 받는 두 문은 그 뜻을 한 자리에서 싣고, 본문을 받는 두
    문은 *settings* 의 본문 상한을 싣는다."""
    params: Dict[str, object] = {}
    if tool_name in _BODY_TAKING_COMMIT_TOOLS:
        if settings is None:
            raise ValueError(f"{tool_name} carries the store's body limit: give the surface settings")
        params["body_limit_text"] = _body_limit_text(settings)
    if tool_name in _RELEVANCE_COMMIT_TOOLS:
        params["decision_relevance_meanings"] = decision_relevance_meanings_line()
    return tool_description(tool_name, ENGLISH, **params)


# The commit tools whose arguments carry decision_relevance_tag.
_RELEVANCE_COMMIT_TOOLS = frozenset({"commit_draft", "modify_and_commit_draft"})


def retrieve_nodes_doc(
    narration: ProcessNarration, settings: SurfaceSettings
) -> str:
    """검색 설명 — 스코프 인자 옆에 이 저장소의 어휘 한 줄."""
    return tool_description(
        "retrieve_nodes",
        ENGLISH,
        vocabulary_line=narration.vocabulary_line(),
        # retrieve의 고정된 수와 문턱 기본 — 설명이 표면 설정의 값을 그대로 싣는다.
        retrieve_output_count=RETRIEVE_OUTPUT_COUNT,
        retrieve_candidate_count=RETRIEVE_CANDIDATE_COUNT,
        retrieve_candidate_floor_default=settings.retrieve_candidate_floor(),
        **_quote_budget(settings),
    )


def get_subtree_doc(narration: ProcessNarration) -> str:
    """트리 설명 — 이 저장소의 어휘 한 줄과, NOTES 맨 앞의 예시."""
    examples = _best_practice_examples(
        narration, ("generations", "concept_tree", "waiting_of_generation")
    )
    return tool_description(
        "get_subtree",
        ENGLISH,
        vocabulary_line=narration.vocabulary_line(),
        examples=f"\n{examples}" if examples else "",
    )


def get_waiting_work_doc(narration: ProcessNarration) -> str:
    """밀린 일 설명 — 예시가 서면 NOTES 절이 생긴다."""
    examples = _best_practice_examples(
        narration, ("generations", "waiting_of_generation", "waiting_of_concept")
    )
    return tool_description(
        "get_waiting_work",
        ENGLISH,
        examples=f"\n\nNOTES\n{examples}" if examples else "",
    )


def _best_practice_examples(narration: ProcessNarration, rows: Tuple[str, ...]) -> str:
    """예시 한 벌 — 구분이 없는 정의면 빈 글, 결정이 없으면 컨셉 트리 줄만 빠진다."""
    divisions, decisions = narration.division_names(), narration.decision_names()
    if not divisions:
        return ""
    lines = [f"  {text('tool.best_practice_examples.head', ENGLISH)}"]
    for row in rows:
        names: Dict[str, str] = {}
        if row == "generations":
            names = {"division_names": json.dumps(divisions, ensure_ascii=False)}
        elif row == "concept_tree":
            if not decisions:
                continue
            names = {"decision_names": json.dumps(decisions, ensure_ascii=False)}
        lines.append(f"    {text(f'tool.best_practice_examples.{row}', ENGLISH, **names)}")
    return "\n".join(lines)


def get_nodes_doc(settings: SurfaceSettings) -> str:
    """번호 조회 설명 — 인용 예산 절만 조립의 값으로 채운다."""
    return tool_description(
        "get_nodes", ENGLISH, index_legend=node_index_legend(), **_quote_budget(settings)
    )


def declare_roles_doc(
    process: ProcessDefinition, announced_role_policy: str, unspoken: AbstractSet[str] = frozenset(),
) -> str:
    """역할 선언의 설명 — 받는 어휘가 이 저장소의 지금 역할이다.

    역할 변경 문단은 안내 값 넷(:data:`ROLE_POLICY_ANNOUNCED_TOKENS`) 가운데 이 카탈로그가
    읽은 하나의 것만 선다.
    """
    if announced_role_policy not in ROLE_POLICY_ANNOUNCED_TOKENS:
        raise ValueError(
            f"announced role policy has to be one of {ROLE_POLICY_ANNOUNCED_TOKENS}, "
            f"got {announced_role_policy!r}"
        )
    return tool_description(
        "declare_roles",
        ENGLISH,
        roles_lines="\n".join(
            "    " + text(
                "tool.declare_roles.role", role=one.name,
                stages=", ".join(process.name_of(tag) for tag in one.writes if tag not in unspoken) or "-",
            )
            for one in process.roles().each()
        ),
        role_change_paragraph=text(
            f"tool.declare_roles.role_change.{announced_role_policy}", ENGLISH
        ),
    )


def move_leaf_doc(narration: ProcessNarration) -> str:
    """층 이동 설명 — 새 태그의 자리에 이 저장소의 어휘가 선다."""
    return tool_description(
        "move_leaf_to_other_stage",
        vocabulary_line=narration.vocabulary_line(),
    )


def move_subtree_doc() -> str:
    """상위만 옮기는 설명 — 층 어휘를 안 부르므로 표와 무관하다."""
    return tool_description("move_subtree_if_none_resolved")


def build_catalog(assembly: ServiceAssembly) -> Tuple[ToolSpec, ...]:
    """Bind every actual call to the assembly's shared lifetime boundary."""
    return _guarded_catalog(
        assembly, _catalog(assembly, assembly.write(), assembly.read())
    )


def build_conversation_catalog(
    assembly: ServiceAssembly, surfaces: ConversationSurfaces
) -> Tuple[ToolSpec, ...]:
    """대화 문맥 하나의 tool 전수 — 같은 조립·같은 백업 문에 **그 문맥의 표면**.

    공용 서버가 클라이언트 문맥마다 세운다. 이름·설명·스키마는
    :func:`build_catalog` 와 같고 부를 자리만 그 문맥의 쓰기·읽기 표면이다.
    """
    specs = _guarded_catalog(assembly, _catalog(assembly, surfaces.write, surfaces.read))
    if surfaces.delivered is None:
        return specs
    return tuple(_told_unbound(spec, surfaces.delivered) for spec in specs)


def _told_unbound(spec: ToolSpec, delivered: DeliveredBodies) -> ToolSpec:
    """풀리지 않는 결속 실패를 **모든 문의 응답**에 싣는 얇은 감싸기.

    장부를 무는 문(초안·확정의 대면과 recall)은 제 진입에서 이미 판정했다 — 그 문이 진입했는지는 진입 수로 안다. 장부를
    묻지 않는 문은 여기서 :meth:`~lncontextservice.surface.delivered_bodies.DeliveredBodies.standing` 으로 같은 판정을
    지난다. 이 감싸기를 걷으면 장부를 무는 문만 그 고지를 싣는 지금 꼴로 돌아간다(모듈 경계).
    """

    def wrap(door: Callable[[Mapping[str, Any]], Dict[str, Any]]) -> Callable[[Mapping[str, Any]], Dict[str, Any]]:
        def call(arguments: Mapping[str, Any]) -> Dict[str, Any]:
            before = delivered.entries()
            envelope = door(arguments)
            if delivered.entries() != before or not isinstance(envelope, dict):
                return envelope
            return with_notices(envelope, delivered.standing())

        return call

    return spec.rewired(wrap)


def _guarded_catalog(
    assembly: ServiceAssembly, specs: Tuple[ToolSpec, ...]
) -> Tuple[ToolSpec, ...]:
    def guarded(spec: ToolSpec) -> ToolSpec:
        # 다른 프로젝트 읽기의 갈림 — project_text 가 있는 호출만 그 갈래로 간다. 이 한 줄을 걷으면
        # 열 문은 지금 그대로다(모듈 경계).
        def bounded(
            door: Callable[[Mapping[str, Any]], Dict[str, Any]],
        ) -> Callable[[Mapping[str, Any]], Dict[str, Any]]:
            inner = (route_other_project(spec.name, door, assembly.other_project_reads)
                     if spec.name in OTHER_PROJECT_DOORS else door)

            def call(arguments: Mapping[str, Any]) -> Dict[str, Any]:
                with assembly.operation():
                    return inner(arguments)

            return call

        if spec.name in WAITING_TOOL_CEILING_SECONDS:
            # 오래 붙드는 문은 준비 동안만 호출 경계를 쥔다 — 바깥에서 기다림 전체를 감싸지 않는다.
            return spec
        # 목록 전 호출 자리도 같은 경계를 지난다.
        return spec.rewired(bounded)

    return tuple(guarded(spec) for spec in specs)


def _catalog(
    assembly: ServiceAssembly, write: Any, read: Any
) -> Tuple[ToolSpec, ...]:
    """조립 하나에 붙은 tool 전수 — 표면 밖의 동사는 여기 없다.

    어휘를 나르는 설명 셋은 **이 조립이 선 표**에서 렌더된다(기동에서 한 번).
    표를 여기서 다시 읽지 않고 조립에 묻는 것이 규율이다 — 표면이 선 표와
    설명이 말하는 표는 같은 한 자리에서 나와야 한다. *write*·*read* 는 조립의
    기본 표면이거나 대화 문맥의 표면이다 — 백업 문은 언제나 조립의 것이다.
    """
    archive = assembly.archive()
    recovery = assembly.recovery()
    unspoken = assembly.unspoken_stages()
    narration = ProcessNarration(assembly.process_definition(), unspoken)
    settings = assembly.surface_settings()
    # 본문을 받는 세 문의 형식과 설명은 이 저장소의 본문 상한 하나에서 나온다.
    shapes = (draft_text_shapes(settings.body_max_chars()) if settings.body_limit_known()
              else storeless_draft_text_shapes())
    # 설명이 말하는 정책과 문 호출이 견줄 정책은 이 한 번의 읽기에서 나온다.
    announced = assembly.announced_role_policy()
    return (
        ToolSpec(
            "create_draft",
            create_draft_doc(narration, settings),
            shapes.create_draft,
            write.create_draft,
            # 초안이 탐색인 이유: 그 결과가 «지금 가까이 있는 것»의 스냅샷이고,
            # 그 번호는 아직 node가 아니다(확정에서 node가 된다).
            TOOL_SEARCH,
            access_tag=SCOPE_WRITE,
        ),
        ToolSpec(
            "commit_draft",
            commit_doc("commit_draft"),
            COMMIT_DRAFT_SHAPE,
            write.commit_draft,
            TOOL_ACCESS,
            access_tag=SCOPE_WRITE,
        ),
        ToolSpec(
            "modify_and_commit_draft",
            commit_doc("modify_and_commit_draft", settings),
            shapes.modify_and_commit_draft,
            write.modify_and_commit_draft,
            TOOL_ACCESS,
            access_tag=SCOPE_WRITE,
        ),
        ToolSpec(
            "commit_draft_as_verdict",
            commit_doc("commit_draft_as_verdict"),
            COMMIT_DRAFT_AS_VERDICT_SHAPE,
            write.commit_draft_as_verdict,
            TOOL_ACCESS,
            access_tag=SCOPE_WRITE,
        ),
        ToolSpec(
            "modify_and_commit_draft_as_verdict",
            commit_doc("modify_and_commit_draft_as_verdict", settings),
            shapes.modify_and_commit_draft_as_verdict,
            write.modify_and_commit_draft_as_verdict,
            TOOL_ACCESS,
            access_tag=SCOPE_WRITE,
        ),
        # 명사·컨셉의 전용 문 넷 — 초안은 탐색이고, 다듬은 확정은 접근점이다.
        *(ToolSpec(name, tool_description(name), shape, getattr(write, name), tag, access_tag=SCOPE_WRITE)
          for name, shape, tag in (
              ("create_noun_draft", CREATE_SHAPES[KIND_NOUN], TOOL_SEARCH),
              ("modify_and_commit_noun_draft", MODIFY_SHAPES[KIND_NOUN], TOOL_ACCESS),
              ("create_concept_draft", CREATE_SHAPES[KIND_CONCEPT], TOOL_SEARCH),
              ("modify_and_commit_concept_draft", MODIFY_SHAPES[KIND_CONCEPT], TOOL_ACCESS))),
        # 폐기는 번호를 안 나른다 — 항목이 안 태어난 자리라 좌표가 없다.
        ToolSpec(
            "discard_draft",
            tool_description("discard_draft"),
            DISCARD_DRAFT_SHAPE,
            write.discard_draft,
            access_tag=SCOPE_WRITE,
        ),
        ToolSpec(
            "move_subtree_if_none_resolved",
            move_subtree_doc(),
            MOVE_SUBTREE_SHAPE,
            write.move_subtree_if_none_resolved,
            # 이사가 접근점인 이유: 번호를 알고 부른 의도의 표현이다.
            TOOL_ACCESS,
            access_tag=SCOPE_WRITE,
        ),
        ToolSpec(
            "move_leaf_to_other_stage",
            move_leaf_doc(narration),
            MOVE_LEAF_TO_OTHER_STAGE_SHAPE,
            write.move_leaf_to_other_stage,
            TOOL_ACCESS,
            access_tag=SCOPE_WRITE,
        ),
        # 컨셉 이동(설계의 보완) — 번호를 알고 부른 의도의 표현이라 접근점이다.
        ToolSpec(
            "move_concept_subtree",
            tool_description("move_concept_subtree"),
            MOVE_CONCEPT_SUBTREE_SHAPE,
            write.move_concept_subtree,
            TOOL_ACCESS,
            access_tag=SCOPE_WRITE,
        ),
        ToolSpec(
            "supersede_node_by_newer_leaf",
            tool_description("supersede_node_by_newer_leaf"),
            SUPERSEDE_SHAPE,
            write.supersede_node_by_newer_leaf,
            TOOL_ACCESS,
            access_tag=SCOPE_WRITE,
        ),
        # 과다하거나 섞인 node를 둘로 가르는 문 — 번호를 알고 부르는
        # 접근점이고 node 둘을 세우므로 write 다.
        ToolSpec(
            "split_node_by_chunks",
            tool_description("split_node_by_chunks"),
            SPLIT_SHAPE,
            write.split_node_by_chunks,
            TOOL_ACCESS,
            access_tag=SCOPE_WRITE,
        ),
        # 결론 인수 표시 — 두 번호를 알고 부른 의도의 표현이라
        # 접근점이다. 판을 안 세워도 결론 인수 사건을 눕히므로 write 다.
        ToolSpec(
            "mark_citation_as_reflection_followup",
            tool_description("mark_citation_as_reflection_followup"),
            MARK_FOLLOWUP_SHAPE,
            write.mark_citation_as_reflection_followup,
            TOOL_ACCESS,
            access_tag=SCOPE_WRITE,
        ),
        # 일의 판단 원장을 쓰는 문 넷 — 번호를 알고 부른 의도의 표현이라
        # 접근점이다. 판을 안 세워도 원장 사건을 눕히므로 write 다. 문 객체는 부를 때
        # 꺼낸다 — 설명만 그리는 조립의 표면은 어떤 호출도 받지 않는다.
        ToolSpec(
            "claim_parent_coverage",
            tool_description("claim_parent_coverage"),
            CLAIM_PARENT_COVERAGE_SHAPE,
            lambda payload: write.work_ledger_doors().claim_parent_coverage(payload),
            TOOL_ACCESS,
            access_tag=SCOPE_WRITE,
        ),
        ToolSpec(
            "set_node_priority",
            tool_description("set_node_priority"),
            SET_NODE_PRIORITY_SHAPE,
            lambda payload: write.work_ledger_doors().set_node_priority(payload),
            TOOL_ACCESS,
            access_tag=SCOPE_WRITE,
        ),
        ToolSpec(
            "defer_node_until",
            tool_description("defer_node_until"),
            DEFER_NODE_UNTIL_SHAPE,
            lambda payload: write.work_ledger_doors().defer_node_until(payload),
            TOOL_ACCESS,
            access_tag=SCOPE_WRITE,
        ),
        ToolSpec(
            "cancel_node_deferral",
            tool_description("cancel_node_deferral"),
            CANCEL_NODE_DEFERRAL_SHAPE,
            lambda payload: write.work_ledger_doors().cancel_node_deferral(payload),
            TOOL_ACCESS,
            access_tag=SCOPE_WRITE,
        ),
        # 처분의 문 둘 — 번호를 알고 부른 의도의 표현이라 접근점이다.
        ToolSpec(
            "close_node_as_legacy",
            tool_description("close_node_as_legacy"),
            CLOSE_NODE_AS_LEGACY_SHAPE,
            lambda payload: write.work_ledger_doors().close_node_as_legacy(payload),
            TOOL_ACCESS,
            access_tag=SCOPE_WRITE,
        ),
        ToolSpec(
            "mark_citation_as_takeover",
            tool_description("mark_citation_as_takeover"),
            MARK_CITATION_AS_TAKEOVER_SHAPE,
            lambda payload: write.work_ledger_doors().mark_citation_as_takeover(payload),
            TOOL_ACCESS,
            access_tag=SCOPE_WRITE,
        ),
        # 프로젝트 사이 메시지의 문 둘 — 보내기는 자기 보낸 함에 한 줄을 쓰므로 write, 읽기는 상대를
        # 읽기 전용으로 읽고 아무것도 쓰지 않으므로 read 다. 번호를 지목하지 않는다. 문 객체는 부를 때 꺼낸다.
        ToolSpec(
            SEND_PROJECT_MESSAGE,
            tool_description("send_project_message"),
            SEND_PROJECT_MESSAGE_SHAPE,
            lambda payload: write.project_message_doors().send_project_message(payload),
            access_tag=SCOPE_WRITE,
        ),
        ToolSpec(
            GET_PROJECT_MESSAGES,
            tool_description("get_project_messages"),
            GET_PROJECT_MESSAGES_SHAPE,
            lambda payload: write.project_message_doors().get_project_messages(payload),
            access_tag=SCOPE_READ,
        ),
        # 기다림 — 호출 경계는 준비 동안만 쥐므로 _guarded_catalog 가 이 문을 감싸지 않는다.
        ToolSpec(
            WAIT_FOR_PROJECT_MESSAGE,
            tool_description("wait_for_project_message"),
            WAIT_FOR_PROJECT_MESSAGE_SHAPE,
            lambda payload: write.project_message_doors().wait_for_project_message(payload, assembly.operation),
            access_tag=SCOPE_READ,
        ),
        # 안 읽은 프로젝트 메시지 — 우편함과 자기 읽음 표시를 읽고 아무것도 쓰지 않으므로 read 다.
        ToolSpec(
            GET_UNREAD_PROJECT_MESSAGES,
            tool_description("get_unread_project_messages"),
            GET_UNREAD_PROJECT_MESSAGES_SHAPE,
            lambda payload: write.project_message_doors().get_unread_project_messages(payload),
            access_tag=SCOPE_READ,
        ),
        # 호출자의 쓰기 집합 — node 를 안 바꾸는 운용 상태라 read 범위다
        # (훅의 결속·관측처럼 제 세션의 운용 사실이다). 번호를 지목하지 않는다.
        ToolSpec(
            "declare_roles",
            declare_roles_doc(assembly.process_definition(), announced, unspoken),
            DECLARE_ROLES_SHAPE,
            lambda payload: write.declare_roles(payload, announced),
            # 설명이 호출자에게 전달되기 전의 호출은 안내 값 없이 부른다 — 견줄 값이 없다.
            call_before_listing=write.declare_roles,
            access_tag=SCOPE_READ,
        ),
        ToolSpec(
            "retrieve_nodes",
            retrieve_nodes_doc(narration, settings),
            RETRIEVE_NODES_SHAPE,
            read.retrieve_nodes,
            TOOL_SEARCH,
            access_tag=SCOPE_READ,
        ),
        ToolSpec(
            "get_nodes",
            get_nodes_doc(settings),
            GET_NODES_SHAPE,
            read.get_nodes,
            TOOL_ACCESS,
            access_tag=SCOPE_READ,
        ),
        ToolSpec(
            "get_changelog_of_node",
            tool_description("get_changelog_of_node"),
            GET_CHANGELOG_OF_NODE_SHAPE,
            read.get_changelog_of_node,
            TOOL_SEARCH,
            access_tag=SCOPE_READ,
        ),
        ToolSpec(
            "get_node_revision",
            tool_description("get_node_revision"),
            GET_NODE_REVISION_SHAPE,
            read.get_node_revision,
            TOOL_SEARCH,
            access_tag=SCOPE_READ,
        ),
        ToolSpec(
            "get_subtree",
            get_subtree_doc(narration),
            GET_SUBTREE_SHAPE,
            read.get_subtree,
            TOOL_SEARCH,
            access_tag=SCOPE_READ,
        ),
        ToolSpec(
            "get_unresolved_leaves",
            tool_description("get_unresolved_leaves"),
            GET_UNRESOLVED_LEAVES_SHAPE,
            read.get_unresolved_leaves,
            TOOL_SEARCH,
            access_tag=SCOPE_READ,
        ),
        # 밀린 일 조회 — 번호를 몰라도 부르는 탐색이다.
        ToolSpec(
            "get_waiting_work",
            get_waiting_work_doc(narration),
            GET_WAITING_WORK_SHAPE,
            read.get_waiting_work,
            TOOL_SEARCH,
            access_tag=SCOPE_READ,
        ),
        ToolSpec(
            "get_links_around_nodes",
            tool_description("get_links_around_nodes"),
            GET_LINKS_AROUND_NODES_SHAPE,
            read.get_links_around_nodes,
            TOOL_SEARCH,
            access_tag=SCOPE_READ,
        ),
        ToolSpec(
            "get_changelog_during_period",
            tool_description("get_changelog_during_period"),
            GET_CHANGELOG_DURING_PERIOD_SHAPE,
            read.get_changelog_during_period,
            TOOL_SEARCH,
            access_tag=SCOPE_READ,
        ),
        # 리뷰 참고 보고서 — 번호 하나를 지목하는 읽기다.
        ToolSpec(
            "get_upstream_report",
            tool_description("get_upstream_report"),
            GET_UPSTREAM_REPORT_SHAPE,
            read.get_upstream_report,
            TOOL_SEARCH,
            access_tag=SCOPE_READ,
        ),
        # 함수에 넣는 chain — 번호를 지목하는 읽기다.
        ToolSpec(
            "get_work_chain_omitting_bodies_in_context",
            tool_description("get_work_chain_omitting_bodies_in_context"),
            GET_WORK_CHAIN_OMITTING_BODIES_IN_CONTEXT_SHAPE,
            read.get_work_chain_omitting_bodies_in_context,
            TOOL_SEARCH,
            access_tag=SCOPE_READ,
        ),
        # 저장소 밖으로 나가는 문이라 항목 하나를 지목하지 않는다.
        ToolSpec(
            "export_to_backup",
            tool_description(
                "export_to_backup",
                export_directory=EXPORT_DIRECTORY_NAME,
                legacy_export_directory=LEGACY_EXPORT_DIRECTORY_NAME,
            ),
            EXPORT_SHAPE,
            archive.export,
            access_tag=SCOPE_WRITE,
        ),
        # 복구 병합의 문 다섯 — 다른 저장소의 기록을 이력째 들인다.
        # 노드 정본을 바꾸는 것은 적용뿐이지만, 계획·결정은 복구 장부(계획·예산 파일)를
        # 쓰므로 write 이고, 조회·예행·원본 조회는 read 다 — 예행은 쓰기 잠금 아래
        # 끝까지 눕힌 뒤 rollback 한다. 번호를 나르지만 그 번호는 원본의
        # 것이라 접근점이 아니다 — 일반 부류다.
        ToolSpec(
            "plan_recovery_merge",
            tool_description("plan_recovery_merge"),
            PLAN_SHAPE,
            recovery.plan_recovery_merge,
            access_tag=SCOPE_WRITE,
        ),
        ToolSpec(
            "get_recovery_merge",
            tool_description("get_recovery_merge"),
            GET_RECOVERY_SHAPE,
            recovery.get_recovery_merge,
            access_tag=SCOPE_READ,
        ),
        ToolSpec(
            "decide_recovery_bundle",
            tool_description("decide_recovery_bundle"),
            DECIDE_SHAPE,
            recovery.decide_recovery_bundle,
            access_tag=SCOPE_WRITE,
        ),
        ToolSpec(
            "apply_recovery_merge",
            tool_description("apply_recovery_merge"),
            APPLY_SHAPE,
            recovery.apply_recovery_merge,
            access_tag=SCOPE_WRITE,
        ),
        ToolSpec(
            "rehearse_recovery_merge",
            tool_description("rehearse_recovery_merge"),
            REHEARSE_SHAPE,
            recovery.rehearse_recovery_merge,
            access_tag=SCOPE_READ,
        ),
        ToolSpec(
            "get_recovery_origin",
            tool_description("get_recovery_origin"),
            ORIGIN_SHAPE,
            recovery.get_recovery_origin,
            TOOL_ACCESS,
            access_tag=SCOPE_READ,
        ),
    )


# ------------------------------------------------------- 조립 없는 카탈로그


class _NeverCalled:
    """부를 자리가 아닌 표면 대역 — 이 조립은 **문면만** 내주려고 존재한다."""

    def __getattr__(self, name: str) -> Callable[..., Any]:
        def refuse(*args: Any, **kwargs: Any) -> Any:
            del args, kwargs
            raise RuntimeError(
                f"surface {name!r} cannot be called with no store open — "
                "this assembly only renders tool names, schemas and "
                "descriptions; a real call is served by the assembly that "
                "stands on an opened store"
            )

        return refuse


class _UnopenedAssembly:
    """저장소를 안 연 조립의 자리 — 층 표만 진짜(기본 사슬)다.

    :func:`build_catalog` 는 조립에서 **표면 셋과 층 표**를 꺼내 (이름 · 설명 ·
    스키마 · 부를 자리) 스물을 짓는다. 광고에 필요한 것은 앞 셋뿐이므로 «부를
    자리»는 서지 않아도 되고, 그 사실을 값으로 말하는 것이 :class:`_NeverCalled`
    다 — 실수로 불리면 조용히 도는 대신 그 자리에서 크게 죽는다.
    """

    def write(self) -> Any:
        return _NeverCalled()

    def read(self) -> Any:
        return _NeverCalled()

    def archive(self) -> Any:
        return _NeverCalled()

    def recovery(self) -> Any:
        return _NeverCalled()

    def process_definition(self) -> ProcessDefinition:
        """제품의 정의 — 저장소 이전에 참일 수 있는 표는 이것뿐이다."""
        return product_process_definition()

    def unspoken_stages(self) -> FrozenSet[str]:
        """저장소가 없으니 열린 node 도 없다 — 물러난 stage 는 설명에서 빠진다."""
        return unspoken_of(product_process_definition())

    def surface_settings(self) -> SurfaceSettings:
        """제품 조립 정책의 기본 한 벌 — 본문 상한만은 모른다고 말하는 값이다."""
        return StorelessSurfaceSettings()

    def announced_role_policy(self) -> str:
        """저장소가 없으니 정책을 모른다 — 결과의 ``role_policy`` 가 알린다."""
        return ROLE_POLICY_ANNOUNCED_UNKNOWN


def default_catalog() -> Tuple[ToolSpec, ...]:
    """조립 없이 세우는 tool 전수 — **이름·설명·스키마만 참**이다.

    부르는 자리가 둘이고 둘 다 «저장소를 만나기 전에 문을 광고해야 하는» 자리다:
    hermes 의 tool 등록(프로세스에 한 번 · 세션이 아직 없다)과, 저장소를 못 찾고
    선 MCP 서버(:class:`~lncontextservice.surface.store_opening.PendingStore`). 어느 쪽도
    이 카탈로그로 **호출을 처리하지 않는다** — 실제 호출은 그 저장소가 선 조립이
    받는다.

    ``cast`` 하는 이유는 이 자리가 조립의 «표면 셋»을 안 쓰기 때문이다 —
    카탈로그 조립기를 두 벌로 갈라 «광고용»을 따로 만들면 이름·스키마·설명이
    무대마다 갈리고, 갈린 사실은 아무 데도 안 적힌다.

    ★**한계 하나 — 문면은 기본 사슬의 어휘다**: 어휘를 나르는 설명 셋(초안의
    전이 표·유사도 검색의 스코프 어휘·층 이동의 «자리» 예시)은 그 저장소의 층
    표에서 렌더되는데, 여기에는 아직 저장소가 없다. 도메인을 갈아 끼운 저장소의
    세션은 그래서 기본 어휘의 설명 위에 서고, 어긋남은 첫 거절이 제 표의 낱말
    전량으로 정정한다(:class:`~lncontextservice.surface.process_narration.
    ProcessNarration`).
    """
    unopened = cast(ServiceAssembly, _UnopenedAssembly())
    return _catalog(unopened, unopened.write(), unopened.read())


def tool_classes() -> Dict[str, str]:
    """문 이름 → 부류 한 벌 — **창 압축이 읽는 표의 정본**.

    카탈로그에서 뽑는 이유는 목록을 두 벌 두지 않기 위해서다: 문이 하나 늘면
    그 문의 부류도 :func:`build_catalog` 의 그 줄에서 함께 정해지고, 여기서는
    베낄 것이 없다.

    ★**여기 없는 이름은 «표 밖»이지 «일반»이 아니다.** 표 밖의 답은 부르는
    쪽이 :func:`~lncontext.window.item_coordinate_port.classify_by_default_table`
    로 이어서 묻는다 — 지금 창에 남아 있는 **옛 이름들**(``pinpoint``·
    ``register_item``·``recall`` …)이 그 자리에 산다. 이 카탈로그는 «지금 열려
    있는 문»의 표라 은퇴한 이름을 실을 자리가 없고, 그 이름을 여기에 되살리면
    광고에도 문면에도 없는 문이 표에만 사는 자리가 된다.
    """
    return {spec.name: spec.tool_class for spec in default_catalog()}


def tool_access_tags() -> Dict[str, str]:
    """문 이름 → 접근 태그 한 벌 — 서버가 범위를 판정할 때 읽는 표.

    :func:`tool_classes` 와 같은 이유로 카탈로그에서 뽑는다: 태그는 문을 짓는 그
    줄에서 함께 정해지고, 판정하는 쪽이 이름 목록을 따로 쥐면 문이 하나 늘 때마다
    둘 중 하나가 조용히 낡는다.
    """
    return {spec.name: spec.access_tag for spec in default_catalog()}
