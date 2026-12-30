"""WriteSurface — 쓰기 문 아홉의 표면 (계약).

계약 §0의 쓰기에서 **추가가 2스텝 + 취소**로 펼쳐지고, 확정이 «그대로 ⊥ 고쳐서 ×
일반 ⊥ 판정»의 넷으로 갈리며, 여기에 **이동 둘**과 **대체**와
**결론 인수 표시**가 더 선다: 초안 생성 · 확정 넷 · 초안 폐기 · 이동 둘 ·
대체 · 결론 인수 표시.

★**이동은 삭제의 대체재가 아니라 그 옆의 다른 동사다**: 잘못 매단 것은 지우는 게
아니라 옮긴다. 이동이 둘인 이유는 바꾸는 것이 상위 하나인가 «자리 = (상위, 층
태그)» 전부인가가 갈리기 때문이고, 층까지 바꾸는 문은 자식 없는 잎에만 선다.

★**대체**(:meth:`supersede_node_by_newer_leaf`) — 정정본이 **이미** 서 있을 때 그
번호를 후계로 물린다. 대상의 자식은 후계 아래로 이행하고, 후계의 내용을 한 번 더
새 항목으로 쓰지 않는다. 후계로 세울 글이 아직 없으면 먼저 잎으로 확정한 뒤 이
문을 부른다. **초안이 없는 한 스텝**이다 — 초안·대면은 «새 글이 이미 있는 것과
겹치나»를 묻는 절차인데 여기서는 대상이 이미 정해져 있어 그 물음이 성립하지 않는다.

★**삭제와 정정의 문이 여기 없다**: 삭제는 요건이 공집합이라 형식
검증을 지난 모든 요청을 거절하고 있었고 — 광고된 채 언제나 거절하는 문은 없는
능력을 있다고 말하는 것이다 — 정정은 대체가 같은 필요를 더 정직하게 진다.

이 층이 지는 것과 지지 않는 것:

- **진다** — 형식층 검증(선언 밖 키 loud 거절)·거절 문구 조립·만료 고지 동반.
- **안 진다** — 저장·검증 판정. 전부 op 안이고 op은 큐를 지난다(«검증은 op
  안, 쓰기와 한 트랜잭션»). 여기서 사전 검증을 흉내내면 그 검증이 지키려는 창을
  다시 연다.

★**확정은 내용 출처와 판정 유무에 따라 네 문이다**: 대면
결과를 다듬지 않았으면 ``commit_draft`` 가 **초안**(:class:`~lncontext.body.
reserved_drafts.ReservedDrafts` — 라이터 스레드가 든 이 서버 수명의 재료)을 그대로
쓰고, 다듬었으면 ``modify_and_commit_draft`` 가 확정 내용 셋을 필수로 받는다.
사슬을 닫는 판정을 실을 때는 ``…_as_verdict`` 짝이 서고, 판정의 값은 인자가 아니라
문이 정한다 — 쓰기 어휘의 유일한 값(done)을 표면이 싣는다.
공개 표면에는 ``as_reserved`` 같은 모드 스위치가 없다 — 한 인자의 값에 따라 다른
인자의 필수·금지가 뒤집히지 않는다. 넷은 같은 :class:`RegisterOp` 으로 합류하고 실제 초안 갈아끼움은 큐 안의 op이 한다. 초안
그대로인 문에서는 본문이 구성상 초안과 같아 표류 계량도 돌지 않는다. 초안이
프로세스 경계를 넘지 못한 자리(서버 재기동·형제 프로세스의 초안)는 이 층이 판정할
수 없다 — 그 거절은 큐 안의 검증이 낸다(``RESERVED_DRAFT_ABSENT``).

이 모듈이 붙드는 것은 **문의 차례와 응답 조립**이고, 그 옆의 것들은 각자의 자리에
선다:

- :mod:`~lncontextservice.surface.write_shapes` — 문들이 선언대로 받는 것(요청 꼴).
- :mod:`~lncontextservice.surface.writer_submission` — 큐 제출 한 자리와 드롭·경합의
  거절 번역.
- :mod:`~lncontextservice.surface.drift_measurement` — 확정의 표류 계량.
- :mod:`~lncontextservice.surface.confrontation_dressing` — 대면 히트의 예산 안 입힘.
- :mod:`~lncontextservice.surface.revision_caller` — 판에 실을 호출자 key.
"""

from __future__ import annotations

import logging
import time
from typing import (
    Any,
    Callable,
    Dict,
    List,
    Mapping,
    Optional,
    Protocol,
    Sequence,
    Tuple,
)

from lncontext.body.cancel_op import CancelOp
from lncontext.body.cancel_reason import CancelReason
from lncontext.body.companion import Companion
from lncontext.body.concept_move_op import ConceptMoveOp
from lncontext.body.confrontation import CorpusConfrontation
from lncontext.body.confrontation_seam import Confrontation
from lncontext.body.corpus_seam import CorpusIndexer
from lncontext.body.followup_mark_op import MarkCitationAsReflectionFollowupOp
from lncontext.body.map_prose_layer import MapProseLayer
from lncontext.body.notice import Notice
from lncontext.body.register_op import RegisterOp
from lncontext.body.register_request import RegisterRequest
from lncontext.body.relocate_op import RelocateOp
from lncontext.body.node_states import NodeStates
from lncontext.body.waiting_work_view import WaitingWorkView
from lncontext.body.work_queries import node_work_state
from lncontext.body.reliability_levels import ReliabilityLevels
from lncontext.body.reserve_op import ReserveOp
from lncontext.body.reserve_outcome import ReserveOutcome
from lncontext.interface_text import BODY_SHOWN_THIS_LIFETIME
from lncontext.body.role_table import UNDECLARED, RoleSet
from lncontext.body.split_op import SplitOp
from lncontext.body.split_part import SplitPart
from lncontext.body.supersede_op import SupersedeWithExistingOp
from lncontext.body.write_rejection import WriteRejection
from lncontext.store.durable_writer import DurableWriter
from lncontextservice.surface.commit_argument_acts import TAKEN_OVER_ARGUMENT, legacy_work_taken_over, may_reproduce
from lncontextservice.surface.confrontation_dressing import ConfrontationDressing
from lncontextservice.surface.delivered_bodies import DeliveredBodies
from lncontextservice.surface.drift_measurement import DriftMeasurement
from lncontextservice.surface.expiry_watch import ExpiryWatch
from lncontextservice.surface.index_catchup import IndexCatchup
from lncontextservice.surface.request_shape import (
    AcceptedRequest,
    RequestShape,
)
from lncontextservice.surface.response_wire import (
    node_work_state_dict,
    register_dict,
    reserve_dict,
    surface_rejection_dict,
    write_rejection_dict,
)
from lncontextservice.surface.surface_rejection import SurfaceRejection
from lncontextservice.confrontation_policy import POLICY_UNREADABLE
from lncontext.body.refusal import Refusal
from lnsettings.layered_policy import LayeredPolicyError
from lncontextservice.surface.surface_response import answered, refused
from lncontextservice.surface.reserved_body_probe import ReservedStageProbe
from lncontextservice.surface.designer_asking import DESIGNER_ASKING_POLICY, asking_address
from lncontextservice.surface.stage_guides import STAGE_GUIDES, guide_address
from lncontextservice.surface.session_writes import SessionWrites, RoleSlot
from lncontextservice.surface.surface_settings import SurfaceSettings
from lncontextservice.surface.retired_stage_gate import RetiredStageGate
from lncontext.body.structured_spec_rules import CREATE_DOOR_OF_KIND, MODIFY_DOOR_OF_KIND, STAGE_OF_KIND
from lncontext.body.structured_specs import KIND_CONCEPT, KIND_NOUN
from lncontextservice.surface.structured_draft_doors import (CREATE_SHAPES, MODIFY_SHAPES, StructuredStoreProbe,
                                                             require_structured_store, structured_registration_doors,
                                                             structured_spec_of, structured_stage_refusal)
from lncontextservice.surface.write_shapes import (
    draft_text_shapes,
    COMMIT_DRAFT,
    COMMIT_DRAFT_AS_VERDICT,
    COMMIT_DRAFT_AS_VERDICT_SHAPE,
    COMMIT_DRAFT_SHAPE,
    CREATE_DRAFT,
    DISCARD_DRAFT,
    DISCARD_DRAFT_SHAPE,
    MARK_FOLLOWUP,
    MARK_FOLLOWUP_SHAPE,
    MODIFY_AND_COMMIT_DRAFT,
    MODIFY_AND_COMMIT_DRAFT_AS_VERDICT,
    MOVE_CONCEPT_SUBTREE,
    MOVE_CONCEPT_SUBTREE_SHAPE,
    MOVE_LEAF_TO_OTHER_STAGE,
    MOVE_LEAF_TO_OTHER_STAGE_SHAPE,
    MOVE_SUBTREE,
    MOVE_SUBTREE_SHAPE,
    DECLARE_ROLES,
    DECLARE_ROLES_SHAPE,
    SPLIT,
    SPLIT_SHAPE,
    SUPERSEDE,
    SUPERSEDE_SHAPE,
    registration_doors,
)
from lncontextservice.surface.work_ledger_doors import WorkLedgerDoors
from lncontextservice.surface.request_transport import current_request
from lncontextservice.surface.call_attribution import active_caller, main_session_of
from lncontextservice.surface.project_message_doors import MessagePlaces, ProjectMessageDoors
from lncontextservice.surface.revision_caller import revision_caller_key
from lncontextservice.surface.writer_bound_confrontation import WriterBoundConfrontation
from lncontextservice.surface.writer_submission import WriterSubmission

logger = logging.getLogger(__name__)


class RoleSeam(Protocol):
    """역할 경계 판정의 seam(:class:`~lncontextservice.surface.role_gate.RoleGate`).

    쓰기 문은 이 꼴만 안다 — 판정 모듈을 빼면 조립이 seam 없이 이 표면을 세우고,
    쓰기는 판정 없이 그대로 돈다.
    """

    def judge_write(
        self, slot: Optional[RoleSlot], surface: str, stage_tag: str,
        parent_no: Optional[int], has_verdict: bool, argument_name: str = "stage_name",
        reproduces: bool = False,
    ) -> Tuple[Notice, ...]: ...

    def declare_roles(
        self, slot: RoleSlot, surface: str, requested: Sequence[str],
        announced: Optional[str] = None,
    ) -> Tuple[Dict[str, Any], Tuple[Notice, ...]]: ...

    def judge_node_write(
        self, slot: Optional[RoleSlot], surface: str, node_no: int,
        argument_name: str = "node_no", parent_no: Optional[int] = None,
    ) -> Tuple[Notice, ...]: ...

    def judge_ordering_act(
        self, slot: Optional[RoleSlot], surface: str, node_no: int, argument_name: str = "node_no",
    ) -> Tuple[Notice, ...]: ...

    def held(self, slot: Optional[RoleSlot]) -> RoleSet: ...


class WriteSurface:
    """쓰기 문들 — 각 문이 받는 것을 선언대로 받고 op으로만 눕힌다."""

    def __init__(
        self,
        writer: DurableWriter,
        corpus: CorpusIndexer,
        confrontation: Confrontation,
        drift_meter: CorpusConfrontation,
        companion: Companion,
        expiry: ExpiryWatch,
        settings: SurfaceSettings,
        levels: ReliabilityLevels,
        verdict_value: str,
        clock: Callable[[], float] = time.time,
        delivered: Optional[DeliveredBodies] = None,
        maps: Optional[MapProseLayer] = None,
        catchup: Optional[IndexCatchup] = None,
        session_writes: Optional[SessionWrites] = None,
        role_seam: Optional[RoleSeam] = None,
        role_slot: Optional[RoleSlot] = None,
        retired_stages: Optional[RetiredStageGate] = None,
        node_states: Optional[NodeStates] = None,
        message_places: Optional[MessagePlaces] = None,
        designer_stages: Callable[[], Sequence[str]] = tuple,
        confrontation_policy: Optional[Callable[[], object]] = None,
        waiting: Optional[WaitingWorkView] = None,
    ) -> None:
        # 대면 히트의 일 상태 칸을 get_nodes 와 같은 계산으로 읽는 뷰. 안 주면 그 칸이 없다.
        self._waiting = waiting
        # 지금 정의의 설계자의 stage — 넘친 본문의 거절이 본다. 안 주면 어느 stage 도 설계자의 것이 아니다.
        self._designer_stages = designer_stages
        # 이 저장소의 본문 상한 — 본문을 받는 세 문의 형식이 이 값으로 지어진다.
        self._body_max_chars = settings.body_max_chars()
        # 대면 정책을 읽는 함수 — 대면을 부르는 문이 op 앞에서 한 번 읽어, 깨졌으면 아무것도 쓰기 전에 거절한다.
        self._confrontation_policy = confrontation_policy
        # 역할 경계 — seam 이 없으면 판정하지 않는다. 칸은 호출자의 쓰기
        # 집합이고, 안 주면 세션 쓴 번호 자리가 함께 진다.
        self._role_seam = role_seam
        self._retired_stages = retired_stages
        # node가 실리는 응답 자리마다 싣는 신뢰 값의 조회.
        self._levels = levels
        # 대면 응답이 가리키는 번호들의 상태를 한 번에 읽는 문.
        self._node_states = node_states
        # verdict 문이 싣는 처분 값 — 프로세스 정의의 쓰기 어휘의 유일한 값.
        self._verdict_value = verdict_value
        self._role_slot: Optional[RoleSlot] = (
            role_slot if role_slot is not None else session_writes
        )
        self._corpus = corpus
        # 세션의 쓴 번호를 적는 자리 — 안 주면 세션을 모르는 무대(시험·
        # in-process)이고, 그 무대의 지도는 저장소 쓰기에서 선다.
        self._session_writes = session_writes
        # 대면 seam은 **라이터 스레드에 묶인 한 벌**이고(op의 apply 안에서만
        # 불린다), 표류 계량은 **표면 스레드의 한 벌**이다(«표면 사전 계산»).
        # 둘이 같은 임베더·색인을 공유하되 sqlite 연결이 달라 객체가 갈린다.
        self._confrontation = confrontation
        self._expiry = expiry
        # 색인 커서 — 형제 프로세스가 눕힌 판을 이 진입에서 색인에 들인다.
        # 안 주면 **끄는 것이 아니라 형제가 없는 무대**다
        # (in-process 시험처럼 이 프로세스가 유일한 라이터인 자리).
        self._catchup = catchup
        self._settings = settings
        self._clock = clock
        # 장부를 안 주면 **끄는 것이 아니라 압축을 관측하지 않는 것**이다(표식
        # 없는 장부 = 이 표면과 수명을 같이하는 기억). in-process 무대에는
        # 호스트 압축 자체가 없으므로 그 자리에서는 이것이 정상 형태다.
        self._delivered = delivered or DeliveredBodies()
        self._writer = writer
        self._submission = WriterSubmission(writer)
        self._drifts = DriftMeasurement(drift_meter, writer)
        self._dressing = ConfrontationDressing(
            companion, settings, self._delivered, levels, maps
        )
        # 프로젝트 사이 메시지의 문 둘 — 제 모듈에 살고 이 표면이 내준다. 자리가 없으면 문도 없다.
        self._message_doors: Optional[ProjectMessageDoors] = (
            None if message_places is None
            else ProjectMessageDoors(self._submission, clock, self._surface_notices, message_places)
        )
        # 일의 판단 원장을 쓰는 문 넷 — 제 모듈에 살고 이 표면이 내준다.
        self._work_doors = WorkLedgerDoors(
            self._submission,
            clock,
            self._surface_notices,
            role_seam,
            self._role_slot,
        )

    def work_ledger_doors(self) -> WorkLedgerDoors:
        """덮임 신고·우선순위·먼저 할 것의 문 넷."""
        return self._work_doors

    def project_message_doors(self) -> ProjectMessageDoors:
        """프로젝트 사이 메시지의 문 둘 — 조립이 자리를 주지 않은 표면에서 부르면 크게 죽는다."""
        if self._message_doors is None:
            raise RuntimeError(
                "this write surface was built without the project message places; only ServiceAssembly.open "
                "wires them"
            )
        return self._message_doors

    def accepts_writes(self) -> bool:
        """지금 쓰기를 받는가 — 판정은 큐로 가는 문 한 자리가 진다.

        (:meth:`~lncontextservice.surface.writer_submission.WriterSubmission.
        accepts_writes` — «비우기 전에 물어라»의 그 자리.)
        """
        return self._submission.accepts_writes()

    # ------------------------------------------------------------ 예약

    def create_draft(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """추가 첫 스텝 — 번호 발급과 정본 대면이 **한 응답에 융합**된다."""
        return self._open(CREATE_DRAFT, payload, None)

    def create_noun_draft(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """명사 초안 — 명세가 요지·본문을 렌더한다."""
        return self._open(CREATE_DOOR_OF_KIND[KIND_NOUN], payload, KIND_NOUN)

    def create_concept_draft(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """컨셉 초안 — 주어·동사·목적어·이유의 명세가 요지·본문을 렌더한다."""
        return self._open(CREATE_DOOR_OF_KIND[KIND_CONCEPT], payload, KIND_CONCEPT)

    def _open(self, surface: str, payload: Mapping[str, Any], kind: Optional[str]) -> Dict[str, Any]:
        """초안을 여는 세 문의 한 길 — *kind* 가 있으면 명세를 받는 문이다."""
        notices = self._entry_notices()
        try:
            spec: Optional[Tuple[str, str]] = None
            if kind is None:
                request = draft_text_shapes(self._body_max_chars).create_draft.accept(payload, self._designer_stages())
                stage_tag = request.text("stage_name")
            else:
                request = CREATE_SHAPES[kind].accept(payload, self._designer_stages())
                require_structured_store(surface, self._probe)
                stage_tag, spec = STAGE_OF_KIND[kind], structured_spec_of(surface, kind, request)
            # 초안 번호를 내기 전에 판정한다 — 거절이면 초안이 없다.
            notices = (*notices, *self._role_notices(
                surface, stage_tag,
                request.integer("parent_no"), has_verdict=False,
                # 남의 node 를 대체하는 초안은 새 재현이 아니다.
                reproduces=request.optional_integer("replaces_no") is None,
            ))
            # 명사·컨셉의 초안은 그 전용 문으로 연다 — 역할 판정 뒤다.
            bypass = None if kind is not None else structured_stage_refusal(self._probe, stage_tag)
            if bypass is not None:
                raise SurfaceRejection(surface, bypass)
            adopted_child_nos = request.integers("adopted_child_nos")
            for child_no in dict.fromkeys(adopted_child_nos):
                # 데려가기는 그 자식을 옮기는 일이라 move_concept_subtree 와 같은 판정을 받는다.
                notices = (*notices, *self._node_role_notices(
                    surface, child_no, "adopted_child_nos",
                    parent_no=request.integer("parent_no"),
                ))
            self._require_confrontation_policy(surface)
            self._submission.require_writable(surface)
            outcome = self._submission.run(
                surface,
                ReserveOp(
                    receipt=current_request(),
                    gist=request.text("summary_text"),
                    body=request.text("body_text"),
                    stage_tag=stage_tag,
                    parent_no=request.integer("parent_no"),
                    confrontation=self._confrontation_of_caller(),
                    now=self._clock(),
                    expiry_window=self._settings.expiry_window(),
                    actor=request.text("author_text") or None,
                    replaces_no=request.optional_integer("replaces_no"),
                    adopted_child_nos=adopted_child_nos,
                    structured_spec=spec, body_max_chars=self._body_max_chars, surface=surface,
                ),
            )
            (dressed, already, cards, maps, unconfirmed), sections = (
                self._dressing.dress_sections(outcome.confrontation)
            )
            # 이 컨텍스트가 연 초안 — 그대로 확정하는 문이 본문의 자리를 이것으로 안다.
            self._delivered.record_draft(outcome.reservation_no)
            adopted_nodes = self._adopted_nodes(outcome)
            report = self._with_work_states(
                reserve_dict(
                    outcome,
                    dressed,
                    self._levels,
                    already,
                    cards,
                    maps,
                    registration_doors(
                        outcome.reservation_no,
                        request.integer("parent_no"),
                        sorted(outcome.confrontation.upstream_concepts),
                    ) if kind is None else structured_registration_doors(
                        kind, outcome.reservation_no, request.integer("parent_no")),
                    unconfirmed,
                    sections,
                    None if self._node_states is None else self._node_states.of,
                    adopted_nodes,
                )
            )
            return answered(surface, report, notices)
        except SurfaceRejection as rejection:
            return refused(surface, surface_rejection_dict(rejection), notices)
        except WriteRejection as rejection:
            return refused(surface, write_rejection_dict(rejection), notices)

    def _probe(self, op: StructuredStoreProbe) -> Tuple[bool, Optional[str]]:
        """명세 문의 판정 재료를 큐로 읽는다."""
        answer: Tuple[bool, Optional[str]] = self._writer.submit(op).result()
        return answer

    def _with_work_states(self, report: Dict[str, Any]) -> Dict[str, Any]:
        """대면 히트의 node_state 마다 일 상태 칸을 더한다 — get_nodes 와 같은 계산 한 벌.

        상태를 실은 히트가 없으면 계산을 세우지 않는다.
        """
        hits = [
            hit for hit in report.get("similarity_report", {}).get("similar_nodes", ())
            if "node_state" in hit
        ]
        if self._waiting is None or not hits:
            return report
        state = self._waiting.state_of_every_generation(CREATE_DRAFT)
        for hit in hits:
            hit["node_state"].update(node_work_state_dict(node_work_state(state, int(hit["node_no"]))))
        logger.debug("confrontation hits given work states — %d hits", len(hits))
        return report

    def _adopted_nodes(self, outcome: ReserveOutcome) -> List[Dict[str, Any]]:
        """데려갈 자식들의 줄 — 번호 차례, 인용 예산 밖이고 잘리지 않는다.

        이번 수명에 같은 판의 본문을 이미 건넸으면 본문 없이 shown_this_lifetime 으로 접는다.
        본문을 건넨 판은 수명 장부에 적는다 — 쓰는 이가 데려갈 것을 읽은 것이다.
        """
        rows: List[Dict[str, Any]] = []
        for one in outcome.adopted:
            row: Dict[str, Any] = {
                "node_no": one.node_no,
                "summary_text": one.summary_text,
                "revision_ordinal": one.revision_ordinal,
            }
            if self._delivered.remembers_whole(one.node_no, one.revision_ordinal):
                row["body_state"] = BODY_SHOWN_THIS_LIFETIME
            else:
                row["body_text"] = one.body_text
                row["body_state"] = one.body_state
                self._delivered.record(one.node_no, one.revision_ordinal)
            rows.append(row)
        return rows

    # ------------------------------------------------------------ 등록

    def commit_draft(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """초안을 그대로 확정 — 내용 인자도 판정 인자도 이 문엔 없다."""
        return self._commit(
            payload,
            shape=COMMIT_DRAFT_SHAPE,
            surface=COMMIT_DRAFT,
            as_reserved=True,
            has_verdict=False,
        )

    def modify_and_commit_draft(
        self, payload: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """다듬은 확정 내용으로 확정 — 내용 셋은 스키마에서 언제나 필수다."""
        return self._commit(
            payload,
            shape=draft_text_shapes(self._body_max_chars).modify_and_commit_draft,
            surface=MODIFY_AND_COMMIT_DRAFT,
            as_reserved=False,
            has_verdict=False,
        )

    def modify_and_commit_noun_draft(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """명사 초안을 다듬은 명세로 확정."""
        return self._commit(payload, shape=MODIFY_SHAPES[KIND_NOUN], surface=MODIFY_DOOR_OF_KIND[KIND_NOUN],
                            as_reserved=False, has_verdict=False, kind=KIND_NOUN)

    def modify_and_commit_concept_draft(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """컨셉 초안을 다듬은 명세로 확정."""
        return self._commit(payload, shape=MODIFY_SHAPES[KIND_CONCEPT], surface=MODIFY_DOOR_OF_KIND[KIND_CONCEPT],
                            as_reserved=False, has_verdict=False, kind=KIND_CONCEPT)

    def commit_draft_as_verdict(
        self, payload: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """초안을 그대로 확정하되 **판정을 실어** 사슬을 닫는다.

        판정을 받을 수 있는 층인지는 이 층이 판정하지 않는다 — 초안의 층 태그가
        큐 안에서 갈아끼워지고, 어긋남은 본체의 검증 열이 R12~R14로 말한다.
        """
        return self._commit(
            payload,
            shape=COMMIT_DRAFT_AS_VERDICT_SHAPE,
            surface=COMMIT_DRAFT_AS_VERDICT,
            as_reserved=True,
            has_verdict=True,
        )

    def modify_and_commit_draft_as_verdict(
        self, payload: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """다듬은 확정 내용에 **판정을 실어** 사슬을 닫는다."""
        return self._commit(
            payload,
            shape=draft_text_shapes(self._body_max_chars).modify_and_commit_draft_as_verdict,
            surface=MODIFY_AND_COMMIT_DRAFT_AS_VERDICT,
            as_reserved=False,
            has_verdict=True,
        )

    def _commit(
        self,
        payload: Mapping[str, Any],
        *,
        shape: RequestShape,
        surface: str,
        as_reserved: bool,
        has_verdict: bool,
        kind: Optional[str] = None,
    ) -> Dict[str, Any]:
        """네 확정 문이 합류하는 한 트랜잭션.

        *has_verdict* 는 **어느 문으로 왔는가**가 정한다 — 인자 값이
        아니다. 참이면 처분으로 쓰기 어휘의 유일한 값을 싣는다.
        """
        notices = self._entry_notices()
        try:
            request = shape.accept(payload, self._designer_stages())
            if kind is not None:
                require_structured_store(surface, self._probe)
            spec = None if kind is None else structured_spec_of(surface, kind, request)
            # stage 가 초안 뒤에 바뀌었을 수 있으므로 확정 문도 다시 판정한다.
            notices = (*notices, *self._commit_role_notices(
                request, surface, as_reserved, has_verdict, None if kind is None else STAGE_OF_KIND[kind],
            ))
            if kind is None and not as_reserved:
                # 명사·컨셉의 초안은 고쳐도 그 전용 문으로 확정한다.
                bypass = structured_stage_refusal(self._probe, request.text("stage_name"), request.integer("draft_no"))
                if bypass is not None:
                    raise SurfaceRejection(surface, bypass)
            self._require_confrontation_policy(surface)
            self._submission.require_writable(surface)
            outcome = self._submission.run(
                surface,
                RegisterOp(
                    receipt=current_request(),
                    # 판의 호출자 칸 — 요청 스레드에서 읽어 넘긴다.
                    caller_key=revision_caller_key(),
                    session_of=main_session_of,
                    request=self._commit_request(request, as_reserved, has_verdict, spec),
                    body_max_chars=self._body_max_chars,
                    corpus=self._corpus,
                    confrontation=self._confrontation_of_caller(),
                    now=self._clock(),
                    surface=surface,
                ),
            )
            self._note_written(outcome.item_no)
            self._note_own_commit(
                request.integer("draft_no"), outcome.item_no, outcome.revision_ordinal, as_reserved,
            )
            return answered(
                surface,
                register_dict(outcome, self._levels),
                notices,
            )
        except SurfaceRejection as rejection:
            return refused(surface, surface_rejection_dict(rejection), notices)
        except WriteRejection as rejection:
            return refused(surface, write_rejection_dict(rejection), notices)

    def _role_notices(
        self, surface: str, stage_tag: str, parent_no: Optional[int], *,
        has_verdict: bool, argument_name: str = "stage_name", reproduces: bool = False,
    ) -> Tuple[Notice, ...]:
        """물러난 stage 와 역할 경계의 판정 — seam 이 없으면 빈손. 거절은 :class:`SurfaceRejection` 으로 올라간다."""
        if self._retired_stages is not None:
            # 역할을 바꾸라는 거절보다 먼저다 — 물러난 stage 는 어느 역할도 쓰지 못한다.
            self._retired_stages.require_in_use(surface, stage_tag, parent_no, argument_name)
        if self._role_seam is None:
            return ()
        return self._role_seam.judge_write(
            self._role_slot, surface, stage_tag, parent_no, has_verdict, argument_name, reproduces,
        )

    def _node_role_notices(
        self, surface: str, node_no: int, argument_name: str, *, parent_no: Optional[int] = None,
    ) -> Tuple[Notice, ...]:
        """이미 누운 node를 바꾸는 문의 판정 — seam 이 없으면 빈손."""
        if self._retired_stages is not None:
            # 그 stage 를 쓰는 역할을 더하라는 거절보다 먼저다.
            self._retired_stages.refuse_to_rearrange(surface, node_no)
        if self._role_seam is None:
            return ()
        return self._role_seam.judge_node_write(
            self._role_slot, surface, node_no, argument_name=argument_name, parent_no=parent_no,
        )

    def _commit_role_notices(
        self, request: AcceptedRequest, surface: str, as_reserved: bool,
        has_verdict: bool, structured_stage: Optional[str] = None,
    ) -> Tuple[Notice, ...]:
        """확정 문의 판정 — 초안 그대로면 stage 를 초안에서(큐로) 읽는다."""
        if self._role_seam is None:
            return ()
        taken_over = legacy_work_taken_over(request)
        if taken_over:
            # Taking over legacy work is the designer's act whichever tool does it.
            self._role_seam.judge_ordering_act(self._role_slot, surface, taken_over[0], TAKEN_OVER_ARGUMENT)
        if as_reserved:
            stage_tag = self._writer.submit(
                ReservedStageProbe(request.integer("draft_no"))
            ).result()
            if stage_tag is None:
                logger.debug(
                    "role check skipped — draft %d has no stage in this lifetime; the "
                    "commit validation refuses it", request.integer("draft_no"),
                )
                return ()
        else:
            stage_tag = structured_stage or request.text("stage_name")
        return self._role_notices(
            surface, stage_tag, request.integer("parent_no"),
            has_verdict=has_verdict,
            # 다른 node의 상태를 바꾸는 인자를 단 확정은 새 재현이 아니다.
            reproduces=may_reproduce(request),
        )

    # ------------------------------------------------------------ 역할

    def _held_roles(self) -> RoleSet:
        return UNDECLARED if self._role_seam is None else self._role_seam.held(self._role_slot)

    def _require_confrontation_policy(self, surface: str) -> None:
        """대면 정책 파일이 읽히는지 — 깨졌으면 그 문의 NOT_RECOVERABLE(policy_unreadable)로, 번호도 기록도 없이."""
        if self._confrontation_policy is None:
            return
        try:
            self._confrontation_policy()
        except LayeredPolicyError as broken:
            logger.error("confrontation policy unreadable — tool %s, layer %s, path %s: %s",
                         surface, broken.layer, broken.path, broken.reason)
            raise SurfaceRejection(surface, Refusal(
                case=POLICY_UNREADABLE,
                values={"reason_tag": POLICY_UNREADABLE, "detail": str(broken)},
            )) from broken

    def _confrontation_of_caller(self) -> Confrontation:
        """호출자가 쥔 역할의 대면 stage 로 좁힌 대면 — 역할이 없으면 전부다."""
        roles = self._held_roles()
        if not roles.is_declared() or not isinstance(self._confrontation, WriterBoundConfrontation):
            return self._confrontation
        return self._confrontation.within(roles)

    def declare_roles(
        self, payload: Mapping[str, Any], announced_role_policy: Optional[str] = None,
    ) -> Dict[str, Any]:
        """호출자의 역할을 선언한다 — 저장소의 node 는 안 바뀐다.

        *announced_role_policy* 는 이 문의 설명이 안내한 정책이다 — 카탈로그가
        설명을 지을 때 읽은 값을 붙여 넘기고, seam 이 지금 정책과 견준다.
        """
        # The guides are left out when this context was shown them, so the ledger is checked for a new context here.
        notices = self._entry_notices()
        try:
            request = DECLARE_ROLES_SHAPE.accept(payload)
            if self._role_seam is None or self._role_slot is None:
                raise RuntimeError(
                    "this write surface was built without a role seam or a writing slot; "
                    "only an assembled surface declares roles"
                )
            result, changed = self._role_seam.declare_roles(
                self._role_slot, DECLARE_ROLES,
                request.strings("role_names") or (),
                announced_role_policy,
            )
            return answered(DECLARE_ROLES, self._with_asking_policy(self._with_stage_guides(result)), (*notices, *changed))
        except SurfaceRejection as rejection:
            return refused(
                DECLARE_ROLES, surface_rejection_dict(rejection), notices
            )

    def _with_stage_guides(self, result: Mapping[str, Any]) -> Dict[str, Any]:
        """The declaration's result with the guides not yet shown to this caller in this context:
        changing roles back and forth shows each once, a new context shows it again."""
        shaped = dict(result)
        held = shaped.pop(STAGE_GUIDES, ())
        fresh = [one for one in held if not self._delivered.remembers_map(guide_address(one))]
        if fresh:
            shaped[STAGE_GUIDES] = fresh
            for one in fresh:
                self._delivered.record_map(guide_address(one))
        logger.debug("stage guides — held=%d sent=%d", len(held), len(fresh))
        return shaped

    def _with_asking_policy(self, result: Mapping[str, Any]) -> Dict[str, Any]:
        """The result with what a designer is told of asking the person, once for these values in this
        context like the guides; absent for roles that design nothing."""
        shaped = dict(result)
        row = shaped.pop(DESIGNER_ASKING_POLICY, None)
        if row is None:
            return shaped
        fresh = not self._delivered.remembers_map(asking_address(row))
        if fresh:
            shaped[DESIGNER_ASKING_POLICY] = row
            self._delivered.record_map(asking_address(row))
        logger.debug("designer asking policy — %s/%s %s", row["ask_when"], row["approval_when"],
                     "sent" if fresh else "already shown")
        return shaped

    def _note_written(self, item_no: int) -> None:
        """확정이 성공한 node 를 세션의 ``written_nos`` 에 적는다.

        적기 실패는 쓰기를 무르지 않는다 — 그 자리가 error 로그로 띄운다.
        """
        if self._session_writes is None:
            return
        try:
            self._session_writes.note_written(item_no)
        except Exception:  # noqa: BLE001 — 누운 쓰기의 응답을 막지 않는다.
            logger.exception(
                "written node %d could not be noted in the session state", item_no
            )

    def _note_own_commit(self, draft_no: int, item_no: int, ordinal: int, as_reserved: bool) -> None:
        """확정이 세운 판을 호출자의 수명 장부에 적는다.

        고쳐 확정하는 두 문은 호출 인자로 본문을 실었으므로 언제나 적는다. 그대로 확정하는 두
        문은 그 초안을 이 컨텍스트에서 열었을 때만 적는다 — 다른 호출자가 연 초안이거나 초안과
        확정 사이에 epoch 가 바뀌었으면 그 본문은 이 컨텍스트에 없다. 어느 쪽이든 초안 번호는
        칸에서 뺀다.
        """
        opened_here = self._delivered.take_draft(draft_no)
        if as_reserved and not opened_here:
            logger.debug(
                "own write not recorded — caller=%s node=%d ordinal=%d: draft %d was not opened in "
                "this context", active_caller() or "connection", item_no, ordinal, draft_no,
            )
            return
        self._delivered.record(item_no, ordinal)
        logger.debug(
            "own write recorded — caller=%s node=%d ordinal=%d reason=%s", active_caller() or "connection",
            item_no, ordinal, "draft opened in this context" if as_reserved else "modified commit",
        )

    def _commit_request(
        self, request: AcceptedRequest, as_reserved: bool, has_verdict: bool,
        spec: Optional[Tuple[str, str]] = None,
    ) -> RegisterRequest:
        reservation_no = request.integer("draft_no")
        if has_verdict:
            logger.debug(
                "draft %d commits through a verdict tool — verdict %r",
                reservation_no,
                self._verdict_value,
            )
        gist = request.text("summary_text")
        body = request.text("body_text")
        # 명세를 실은 확정은 stage 가 명세의 것이고 요지·본문은 확정이 렌더한다.
        stage_tag = request.text("stage_name") if spec is None else STAGE_OF_KIND[spec[0]]
        return RegisterRequest(
            structured_spec=spec,
            reservation_no=reservation_no,
            gist=gist,
            body=body,
            stage_tag=stage_tag,
            as_reserved=as_reserved,
            derivation_ref=request.integer("parent_no"),
            citations=request.integers("cited_nos"),
            complements=request.integers("sibling_complement_nos"),
            # 확정은 대면 번호의 관계 답을 받지 않는다 — 히트 응답은 언제나 비어 있다.
            decision_fits=request.responses("decision_fit_by_no"),
            decision_relevance_tag=(
                request.text("decision_relevance_tag") or None if request.has("decision_relevance_tag") else None
            ),
            relevance_decision_no=(
                request.optional_integer("relevance_decision_no") if request.has("relevance_decision_no") else None
            ),
            followed_up_reflections=request.integers(
                "followed_up_reflection_nos"
            ),
            covers_parent_tag=request.text("covers_parent_tag") or None,
            remaining_sibling_nos=request.integers("remaining_sibling_nos"),
            taken_over_nos=request.integers("taken_over_nos"),
            supersedes_own_recent_no=request.optional_integer("supersedes_own_recent_no"),
            replacement_reason_no=request.optional_integer("replacement_reason_no"),
            todo_stage_tags=self._held_roles().todo if self._held_roles().is_declared() else None,
            disposition=self._verdict_value if has_verdict else None,
            # 예약본 그대로면 본문이 구성상 예약과 동일이라 표류가 정의상 0이다
            # 재료를 떠 올 일도, 임베더를 부를 일도 없다.
            drift=(
                # 명세를 실은 확정의 글은 확정이 렌더하므로 여기서 잴 본문이 없다.
                None
                if as_reserved or spec is not None
                else self._drifts.registration_drift(reservation_no, body)
            ),
            actor=request.text("author_text") or None,
        )

    # ------------------------------------------------------------ 취소

    def discard_draft(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """열린 초안을 닫는다 — 등록된 번호의 취소는 **삭제의 문**이다."""
        notices = self._surface_notices()
        try:
            request = DISCARD_DRAFT_SHAPE.accept(payload)
            reason = CancelReason(
                code=request.text("reason_text"),
                target_no=request.optional_integer("duplicate_of_no"),
            )
            self._submission.require_writable(DISCARD_DRAFT)
            acknowledged = self._submission.run(
                DISCARD_DRAFT,
                CancelOp(
                    receipt=current_request(),
                    reservation_no=request.integer("draft_no"),
                    reason=reason,
                    now=self._clock(),
                ),
            )
            # 닫힌 초안은 이 컨텍스트의 칸에서 뺀다.
            self._delivered.take_draft(request.integer("draft_no"))
            return answered(
                DISCARD_DRAFT, {"draft_no": acknowledged}, notices
            )
        except SurfaceRejection as rejection:
            return refused(
                DISCARD_DRAFT, surface_rejection_dict(rejection), notices
            )
        except WriteRejection as rejection:
            return refused(
                DISCARD_DRAFT, write_rejection_dict(rejection), notices
            )

    # ------------------------------------------------------------ 재배치

    def move_subtree_if_none_resolved(
        self, payload: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """— 아직 결론 나지 않은 가지를 새 상위 아래로 옮긴다.

        판을 만들지 않고 색인도 건드리지 않는다 — 바뀌는 것은 구조 하나이고, 그
        사실과 **사유**는 이행 사건(``cause=재배치``)이 나른다. 사유는 두 이동 문
        모두 필수다.
        """
        return self._move(
            payload,
            shape=MOVE_SUBTREE_SHAPE,
            surface=MOVE_SUBTREE,
            with_stage=False,
        )

    def move_leaf_to_other_stage(
        self, payload: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """— 자식 없는 잎의 **자리 = (상위, 층 태그)** 를 함께 옮긴다.

        ★이 문에서만 판이 하나 선다(재분류 · 태그가 판에 살아서 판 없이는 못
        바꾼다). 그때도 색인은 그대로다 — 내용이 안 바뀌었다. 응답이 두
        끝점·딸려 간 서브트리 크기·옛→새 태그와 그 판 서수를 함께 싣는 이유는
        «시스템이 말없이 재배선했다»를 남기지 않기 위해서다(의 이행
        고지와 같은 결).
        """
        return self._move(
            payload,
            shape=MOVE_LEAF_TO_OTHER_STAGE_SHAPE,
            surface=MOVE_LEAF_TO_OTHER_STAGE,
            with_stage=True,
        )

    def _move(
        self,
        payload: Mapping[str, Any],
        *,
        shape: RequestShape,
        surface: str,
        with_stage: bool,
    ) -> Dict[str, Any]:
        """두 이동 문이 합류하는 한 자리 — 갈리는 것은 층 태그 하나다."""
        notices = self._surface_notices()
        try:
            request = shape.accept(payload)
            if with_stage:
                # The node stands already: both the stage it leaves and the one it takes are judged.
                notices = (*notices, *self._node_role_notices(surface, request.integer("node_no"), "node_no"))
                notices = (*notices, *self._role_notices(
                    surface, request.text("new_stage_name"),
                    request.integer("new_parent_no"), has_verdict=False,
                    argument_name="new_stage_name",
                ))
            else:
                # Moving a subtree is writing its root under the new parent.
                notices = (*notices, *self._node_role_notices(
                    surface, request.integer("node_no"), "node_no", parent_no=request.integer("new_parent_no"),
                ))
            self._submission.require_writable(surface)
            outcome = self._submission.run(
                surface,
                RelocateOp(
                    receipt=current_request(),
                    # 재분류 판의 호출자 칸 — 요청 스레드에서 읽어 넘긴다.
                    caller_key=revision_caller_key(),
                    item_no=request.integer("node_no"),
                    current_body=request.text("expected_body_text"),
                    new_parent_ref=request.integer("new_parent_no"),
                    now=self._clock(),
                    actor=request.text("author_text") or None,
                    new_stage_tag=(
                        request.text("new_stage_name") if with_stage else None
                    ),
                    reason=request.text("reason_text"),
                    surface=surface,
                ),
            )
            return answered(
                surface,
                {
                    "node_no": outcome.item_no,
                    "old_parent_no": outcome.old_parent,
                    "new_parent_no": outcome.new_parent,
                    "moved_subtree": outcome.moved_subtree,
                    "old_stage_tag": outcome.old_stage_tag,
                    "new_stage_tag": outcome.new_stage_tag,
                    "retag_ordinal": outcome.retag_ordinal,
                    "moved_flag": outcome.moved_flag,
                    "stage_changed_flag": outcome.stage_changed_flag,
                },
                notices,
            )
        except SurfaceRejection as rejection:
            return refused(surface, surface_rejection_dict(rejection), notices)
        except WriteRejection as rejection:
            return refused(surface, write_rejection_dict(rejection), notices)

    # ------------------------------------------------------- 컨셉 이동

    def move_concept_subtree(
        self, payload: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """컨셉을 subtree째 다른 컨셉이나 세대 아래로 옮긴다(설계와 그 보완).

        안쪽 매듭은 거절 사유가 아니다 — 컨셉의 부모는 배치라 그 아래 사슬이
        무엇을 구체화했는가는 바뀌지 않는다. 판을 만들지 않고 색인도
        건드리지 않으며, 사유는 이행 사건이 나른다.
        """
        notices = self._surface_notices()
        try:
            request = MOVE_CONCEPT_SUBTREE_SHAPE.accept(payload)
            notices = (*notices, *self._node_role_notices(
                MOVE_CONCEPT_SUBTREE, request.integer("concept_no"), "concept_no",
                parent_no=request.integer("new_parent_no"),
            ))
            self._submission.require_writable(MOVE_CONCEPT_SUBTREE)
            outcome = self._submission.run(
                MOVE_CONCEPT_SUBTREE,
                ConceptMoveOp(
                    receipt=current_request(),
                    concept_no=request.integer("concept_no"),
                    current_body=request.text("expected_body_text"),
                    new_parent_ref=request.integer("new_parent_no"),
                    reason=request.text("reason_text"),
                    now=self._clock(),
                    actor=request.text("author_text") or None,
                ),
            )
            return answered(
                MOVE_CONCEPT_SUBTREE,
                {
                    "concept_no": outcome.item_no,
                    "old_parent_no": outcome.old_parent,
                    "new_parent_no": outcome.new_parent,
                    "moved_subtree": outcome.moved_subtree,
                },
                notices,
            )
        except SurfaceRejection as rejection:
            return refused(
                MOVE_CONCEPT_SUBTREE,
                surface_rejection_dict(rejection),
                notices,
            )
        except WriteRejection as rejection:
            return refused(
                MOVE_CONCEPT_SUBTREE, write_rejection_dict(rejection), notices
            )

    # -------------------------------------------------------------- 대체

    def supersede_node_by_newer_leaf(
        self, payload: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """대체 — **이미 선 항목**을 후계로 물린다. 예약 없는 한 스텝이다.

        후계가 새 글이 아니라 이미 선 글이라 그 내용을 한 번 더 쓰지 않는다(같은
        글이 번호 둘로 서는 중복을 막는 자리다). 대상의 자식은 후계 아래로
        이행하고, 그 계수가 응답에 실린다.

        이 층은 계량도 조회도 하지 않는다 — 표류가 없기 때문이다(**어느 본문도
        안 바뀐다**). 바뀌는 것은 둘 사이의 관계이고 그 성립 조건의 판정은 전부
        큐 안의 op이 진다(여기서 흉내내면 그 검증이 지키려는 창이 다시
        열린다).
        """
        notices = self._surface_notices()
        try:
            request = SUPERSEDE_SHAPE.accept(payload)
            notices = (*notices, *self._node_role_notices(SUPERSEDE, request.integer("node_no"), "node_no"))
            self._submission.require_writable(SUPERSEDE)
            outcome = self._submission.run(
                SUPERSEDE,
                SupersedeWithExistingOp(
                    receipt=current_request(),
                    target_no=request.integer("node_no"),
                    successor_no=request.integer("leaf_no"),
                    target_current_body=request.text(
                        "target_expected_body_text"
                    ),
                    successor_current_body=request.text(
                        "successor_expected_body_text"
                    ),
                    knot_no=request.integer("reason_no"),
                    corpus=self._corpus,
                    now=self._clock(),
                    actor=request.text("author_text") or None,
                ),
            )
            return answered(
                SUPERSEDE,
                {
                    "target_no": outcome.target_no,
                    "successor_no": outcome.successor_no,
                    "reason_no": outcome.ground_knot_no,
                    "migrated_children": outcome.migrated_children,
                    # 대상 아래 남긴 근거 가지 — 없으면 칸이 없다.
                    **(
                        {"kept_child_no": outcome.kept_child_no}
                        if outcome.kept_child_no is not None
                        else {}
                    ),
                },
                notices,
            )
        except SurfaceRejection as rejection:
            return refused(
                SUPERSEDE, surface_rejection_dict(rejection), notices
            )
        except WriteRejection as rejection:
            return refused(SUPERSEDE, write_rejection_dict(rejection), notices)

    # ------------------------------------------------------------------ split

    def split_node_by_chunks(self, payload: Mapping[str, Any]) -> Dict[str, Any]:
        """split — 과다하거나 섞인 node를 둘로 가른다.

        예약 없는 한 스텝이고 두 새 node는 대면을 지나지 않는다 — 글이 대상의 것이라
        대면이 찾을 중복은 대상 자신뿐이기 때문이다. 성립 조건(CAS·현행·작업 축·청크
        분할·자식 배정·부모 상한)의 판정은 전부 큐 안의 op이 진다.
        """
        notices = self._surface_notices()
        try:
            request = SPLIT_SHAPE.accept(payload)
            notices = (*notices, *self._node_role_notices(SPLIT, request.integer("node_no"), "node_no"))
            self._submission.require_writable(SPLIT)
            outcome = self._submission.run(
                SPLIT,
                SplitOp(
                    receipt=current_request(),
                    target_no=request.integer("node_no"),
                    target_current_body=request.text("expected_body_text"),
                    successor=_split_part(request, "successor"),
                    sibling=_split_part(request, "sibling"),
                    corpus=self._corpus,
                    now=self._clock(),
                    actor=request.text("author_text") or None,
                    caller_key=revision_caller_key(),
                ),
            )
            # 두 part 의 글은 이 호출이 실어 보냈다 — 호출자의 수명 장부에 적는다.
            for new_no, ordinal in ((outcome.successor_no, outcome.successor_ordinal),
                                    (outcome.sibling_no, outcome.sibling_ordinal)):
                self._delivered.record(new_no, ordinal)
                logger.debug("own write recorded — caller=%s node=%d ordinal=%d reason=split",
                             active_caller() or "connection", new_no, ordinal)
            return answered(
                SPLIT,
                {
                    "target_no": outcome.target_no,
                    "successor_no": outcome.successor_no,
                    "sibling_no": outcome.sibling_no,
                    "stage_tag": outcome.stage_tag,
                    "migrated_children": outcome.migrated_children,
                    "relocated_children": outcome.relocated_children,
                },
                notices,
            )
        except SurfaceRejection as rejection:
            return refused(SPLIT, surface_rejection_dict(rejection), notices)
        except WriteRejection as rejection:
            return refused(SPLIT, write_rejection_dict(rejection), notices)

    # ------------------------------------------------------ 반성 결론 인수

    def mark_citation_as_reflection_followup(
        self, payload: Mapping[str, Any]
    ) -> Dict[str, Any]:
        """이미 누운 인용에 결론 인수 역할을 단다.

        초안 없는 한 스텝이다 — 새 글이 아니라 이미 선 두 글 사이의 인용에 표시
        하나를 더할 뿐이라, «새 글이 이미 있는 것과 겹치나»의 물음이 성립하지
        않는다. 판정은 전부 큐 안의 op이 진다.
        """
        notices = self._surface_notices()
        try:
            request = MARK_FOLLOWUP_SHAPE.accept(payload)
            # Taking over a reflection's conclusion is the taking-over node's act.
            notices = (*notices, *self._node_role_notices(
                MARK_FOLLOWUP, request.integer("followup_no"), "followup_no",
            ))
            self._submission.require_writable(MARK_FOLLOWUP)
            outcome = self._submission.run(
                MARK_FOLLOWUP,
                MarkCitationAsReflectionFollowupOp(
                    receipt=current_request(),
                    reflection_no=request.integer("reflection_no"),
                    followup_no=request.integer("followup_no"),
                    reflection_current_body=request.text(
                        "reflection_expected_body_text"
                    ),
                    followup_current_body=request.text(
                        "followup_expected_body_text"
                    ),
                    now=self._clock(),
                    actor=request.text("author_text") or None,
                ),
            )
            return answered(
                MARK_FOLLOWUP,
                {
                    "reflection_no": outcome.reflection_no,
                    "followup_no": outcome.followup_no,
                    "close_basis": outcome.close_basis,
                    "followup_nos": list(outcome.followup_nos),
                    "already_marked_flag": outcome.already_marked,
                },
                notices,
            )
        except SurfaceRejection as rejection:
            return refused(
                MARK_FOLLOWUP, surface_rejection_dict(rejection), notices
            )
        except WriteRejection as rejection:
            return refused(
                MARK_FOLLOWUP, write_rejection_dict(rejection), notices
            )

    # ------------------------------------------------------------------ 내부

    def _surface_notices(self) -> Tuple[Notice, ...]:
        """표면 진입의 공통 몫 — **색인 커서 전진** + 만료 판정.

        커서가 먼저인 것이 계약이다: 이 진입의 대면·검증이 보는 색인은 형제
        프로세스가 눕힌 것까지 든 색인이어야 한다. 정상 경로에서 커서는 조용하고
        (형제의 쓰기가 보이는 것은 사고가 아니다), 못 들인 자리만 문장이 된다.
        """
        catchup = () if self._catchup is None else self._catchup.catch_up()
        return (*catchup, *self._expiry.notices())

    def _entry_notices(self) -> Tuple[Notice, ...]:
        """수명 장부를 소비하는 문의 진입 고지 — 만료 + 압축으로 비운 장부.

        압축 확인이 **여기** 있는 이유: 장부를 소비하는 표면이 대면의 두 문(예약·등록)과
        역할 선언뿐이라 고지의 독자도 그 셋이다. 새 문맥이면 쓰기 집합도 비운다 —
        새 문맥은 어느 역할의 지침도 받지 않았으므로 역할을 다시 선언한다. 삭제·재배치 응답에 «본문 장부를 비웠다»가 뜨면
        그 자리에서는 아무 의미가 없는 소음이 된다.
        """
        epochs = self._delivered.epochs_seen()
        notices = (*self._surface_notices(), *self._delivered.refreshed())
        if self._delivered.epochs_seen() != epochs and self._role_slot is not None:
            # A new model context has not been told any role's guidance, so its role is declared again. A slot
            # that measures its context by the session epoch needs nothing here; the recorded role stays.
            self._role_slot.retire_for_new_context()
        return notices


def _split_part(request: AcceptedRequest, prefix: str) -> SplitPart:
    """split의 part 하나 — 평평한 인자 넷(접두 successor_/sibling_)을 값객체로 모은다."""
    return SplitPart(
        summary_text=request.text(f"{prefix}_summary_text"),
        addition_text=request.text(f"{prefix}_addition_text"),
        chunk_texts=request.strings(f"{prefix}_chunk_texts") or (),
        child_nos=request.integers(f"{prefix}_child_nos"),
    )
