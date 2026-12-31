"""ServiceAssembly — **전체 조립 한 자리**.

본체 조립의 마지막 조각이다. 부품은 전부 서 있고, 여기서 하는 일은 그 부품들을
정본이 요구한 **딱 그 배치**로 세우는 것뿐이다:

1. **연결 둘** — 읽기 전용 한 벌(뷰들) ⊥ 라이터 한 벌(op들). sqlite는 연결이
   스레드에 묶이므로 이 갈림은 취향이 아니라 물리다(«읽기는 읽기 전용 연결로
   간다» + «이 프로세스의 모든 쓰기는 라이터 한 큐를 지난다»). ★그 큐는 **프로세스
   안**의 직렬화이고, 저장소를 여러 프로세스가 나눠 쓰는 것은 정상이다
   — 프로세스 사이의 직렬화는 sqlite 파일 잠금이 진다.
2. **임베더·색인은 한 벌**(A1 «조립 유일 자리») — 색인·대면·표류가 **같은 객체**를
   공유해야 벡터 공간과 캐시 세대가 안 갈라진다. 대면만은 연결마다 한 벌이라
   :class:`~lncontextservice.surface.writer_bound_confrontation.WriterBoundConfrontation`
   이 라이터 쪽 한 벌을 그 스레드에서 세운다.
3. **기동 화해**(:func:`fill_corpus_index`) — 색인은 저장소 옆 디렉터리에 살아
   남으므로 기동의 일은 «전량 다시 임베드»가 아니라 장부와 검색 가능
   현행의 **대조**다: 없거나 지문이 달라진 항목만 채우고, 현행에 없는 장부 행을
   끈다. 화해가 도는 동안·못 마친 채의 정직은 ``indexing``·``unindexed`` 라벨이
   진다.
4. **색인 커서**(:class:`~lncontextservice.surface.index_catchup.IndexCatchup`) — 화해가
   끝난 자리부터 **형제 프로세스가 눕힌 판**을 표면 진입마다 들인다.
   형제가 같은 색인 파일에 쓰므로 그 쓰기는 이미 보이지만, 임베더가 죽어
   있었거나 다른 세대로 돈 형제의 자리는 이 커서의 화해가 메운다.
5. **유지보수 방아쇠**(:class:`~lnsealedrecord.index_maintenance.IndexMaintenance`)
   — 라우팅 판 세우기와 재구축은 쓰기 폼 안이 아니라 배경에서 돈다.
   배경 꼴이면 채움 스레드가 그 문을 계속 두드리고, 동기 꼴이면 화해 뒤 한 번
   두드린다.

★**화해에는 두 꼴이 있다 — 동기(기본) ⊥ 배경**(*background_fill* 인자 · §13.2
«색인 편입 = … + 배경 보강»). 기본이 동기인 것은 결정이다: :meth:`open` 이 돌아오면
색인이 **다 찼다**는 것이 in-process 소비자(시험·probe·도구)가 기대는 계약이고, 그
계약을 말없이 «덜 찬 채로 돌아옴»으로 바꾸면 그때부터 «검색이 왜 적게 나오나»가
조용한 실패가 된다. 배경 꼴이 필요한 자리는 **악수 마감이 있는 곳 하나**다
— stdio MCP 서버(:func:`~lncontextservice.surface.mcp_server.main`)는 첫 채움이
``initialize`` 앞에 서면 클라이언트가 죽은 줄 알므로 그 자리에서 켠다(웜 기동은
대조뿐이라 사실상 공짜다).


★**«:memory:» 는 거절한다**: 연결이 둘이므로 메모리 DB면 **서로 다른 두 저장소**가
열린다 — 쓴 것이 안 읽히는 창이 상시화되고, 그 실패는 «검색이 왜 0건인가»의 얼굴로
훨씬 뒤에 나온다. 시험도 임시 파일을 쓴다.

★**한 번에 한 표면 호출**: 읽기 뷰들이 읽기 연결·색인 커서 한 벌에 묶여 있어
이 조립의 표면을 동시에 실행하면 안 된다. 두 소비자(stdio MCP 서버 ⊥ hermes
플러그인)는 모두 :class:`~lncontextservice.surface.mcp_server.McpServer` 를 지나며, 그
한 자리가 실제 표면 호출을 직렬화한다. hermes의 호출 워커는 매번 달라질 수
있으므로 연결 자체는 스레드 사이 인계를 허용하되, **동시 사용은 서버 잠금이
막는다**. 조립의 표면을 직접 부르는 in-process 소비자는 여전히 한 번에 하나라는
계약을 지켜야 하며 종료와 겹칠 수 있는 호출은 operation으로 감싼다.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from functools import partial
from typing import Any, Callable, FrozenSet, Iterator, List, Optional, Sequence, Set, Tuple, cast

from lncontext.body.designer_stages import designer_stages
from lncontext.store.store_ownership import StoreHold, acquire_store
from lncontext.body.index_form_migration import IndexFormMigration, SearchableRows, migrate_index_form
from lncontext.search.index_form import CURRENT_FORM, LEGACY_FORM
from lncontext.body.stage_definition import StageDefinition
from lncontext.body.stage_retirement import unspoken_stages
from lncontext.body.stage_work import StageWork
from lncontext.body.upstream_reading import UpstreamReading
from lncontext.body.work_chain_reading import WorkChainReading
from lncontext.body.waiting_work_view import WaitingWorkView
from lncontext.body.body_assembly import (
    attach_body_context,
    build_body_context,
)
from lncontext.body.body_context import BodyContext
from lncontext.body.companion import Companion
from lncontext.body.confrontation import CorpusConfrontation
from lncontext.body.confrontation_hit import ConfrontationHit
from lncontext.body.corpus_assembly import (
    build_ollama_embedder,
    embedder_generation,
    fill_corpus_index,
)
from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.body.graph_view import GraphView
from lncontext.body.hierarchy_view import HierarchyView
from lncontext.body.history_view import HistoryView
from lncontext.body.map_prose_layer import MapProseLayer
from lncontext.body.pinpoint_view import PinpointView
from lncontext.body.notice import Notice
from lncontext.body.process_definition import ProcessDefinition
from lncontext.body.prompt_recall_scope import recalled_stages
from lncontext.body.recall_view import RecallView
from lncontext.body.recency_view import RecencyView
from lncontext.body.node_states import NodeStates
from lncontext.body.reliability_levels import ReliabilityLevels
from lncontext.body.response_bodies import LifetimeLedger
from lncontext.body.searchable_corpus import SearchableCorpus
from lncontext.body.todo_map import TodoMap
from lncontext.maps.map_cache_file import MapCacheFile
from lncontext.maps.map_demand_file import MapDemandFile
from lncontext.search.text_embedder import TextEmbedder
from lncontext.body.set_store_label_op import ReadStoreLabelOp, SetStoreLabelOp, StoreLabelOutcome
from lncontext.store.durable_writer import DurableWriter
from lncontextservice.surface.archive_surface import ArchiveSurface
from lncontextservice.surface.background_fill import JOIN_SECONDS, BackgroundIndexFill
from lncontextservice.surface.compaction_mark import CompactionMark
from lncontextservice.surface.caller_ledgers import CallerEpochs
from lncontextservice.surface.call_attribution import main_session_of
from lncontextservice.surface.delivered_bodies import DeliveredBodies
from lncontextservice.surface.session_epochs import SessionEpochSource
from lncontextservice.surface.session_state import SessionStateFile
from lncontextservice.surface.retired_stage_gate import RetiredStageGate
from lncontextservice.surface.role_gate import RoleGate, announced_role_policy
from lncontextservice.surface.session_writes import (
    EpochBoundSlot,
    FileSessionWrites,
    MemorySessionWrites,
    SessionWrites,
    RoleSlot,
)
from lncontextservice.surface.definition_bound_writer import DefinitionBoundWriter
from lncontextservice.surface.expiry_watch import ExpiryWatch
from lncontextservice.surface.message_partner import open_message_partner, rows_of_every_partner
from lncontextservice.surface.other_project import (default_registry_directory)
from lncontextservice.surface.other_project_reads import OtherProjectReads
from lncontextservice.surface.project_message_doors import MessagePlaces
from lncontextservice.surface.index_catchup import IndexCatchup
from lncontextservice.surface.other_project_search import OtherProjectSearch
from lncontextservice.surface.read_surface import ReadSurface
from lncontextservice.surface.recovery_surface import RecoverySurface
from lncontextservice.surface.shown_nos_ledger import ShownNosLedger
from lncontextservice.surface.subtree_cursor import (
    SubtreeCursorCodec,
    process_cursor_key,
)
from lncontextservice.surface.stage_definition_announcement import StageDefinitionAnnouncement
from lncontextservice.surface.stage_name_doors import StageNameDoors
from lncontextservice.surface.stage_names import StageNames
from lncontextservice.surface.upstream_report import UpstreamReports
from lncontextservice.surface.work_chain import WorkChains
from lncontext.search.endpoint_connection import Endpoint
from lncontext.search.reranker_client import Reranker
from lncontextservice.confrontation_policy import ConfrontationPolicy
from lncontextservice.body_limit_policy import read_body_max_chars
from lncontextservice.surface.surface_settings import (
    SurfaceSettings,
)
from lncontextservice.surface.write_surface import WriteSurface
from lncontextservice.surface.writer_bound_confrontation import (
    WriterBoundConfrontation,
)

logger = logging.getLogger(__name__)

# 인용 동반 건수 — §13.1의 **잔여 자리표**(«인용 동반 상한·발췌 건수 — 프록시
# 실패·계측 후»)다. 자리표를 조용한 기본값으로 채우지 않으려면 인자여야 하는데,
# 이 값은 «한 히트에 몇 건까지 인용 원문을 뜨나»라 예산과 한 몸이다 — 그래서
# 예산 정책이 설 때 함께 서도록 여기 상수로 두지 않고 :meth:`open` 의 인자로
# 받되, 안 주면 **1**로 선다(가장 좁은 값 = 안 보이는 것이 아니라 적게 보이는
# 쪽). 재론 조건: 계측이 값을 내면 SurfaceSettings로 승격.
_NARROWEST_CITATION_CAP = 1

# 임베더를 **주입한** 자리(시험·probe)의 세대 이름. 실 배선은 임베딩 캐시와 같은
# 문자열을 쓰지만(:func:`embedder_generation`), 주입한 쪽은 자기 임베더의 세대를
# 밖에서 말하지 않았으므로 그 사실을 이름으로 남긴다 — 지어낸 모델 이름으로 적으면
# 실 배선의 색인 디렉터리와 같은 자리를 열어 서로의 벡터가 섞인다. 섞임의 마지막
# 방벽은 장부의 차원 검사다(모양이 다르면 크게 거절한다).
INJECTED_EMBEDDER_GENERATION = "injected-embedder|unnamed"


# 턴 앞의 회상이 물음마다 색인에서 뽑는 후보 수 — 구현·통합 stage와 물러난 node는 뽑은 뒤에 빠지므로 싣는
# 수(다섯)보다 넉넉히 뽑는다. 잠정 값이다.
RECALL_NEAR_CANDIDATES = 100


@dataclass(frozen=True)
class SurfaceParts:
    """표면 두 벌을 세우는 데 드는 공유 부품 — 대화 문맥마다 장부만 갈아 끼운다."""

    database_path: str
    writer: DurableWriter
    read_ctx: BodyContext
    indexer: ItemCorpusIndexer
    bound: WriterBoundConfrontation
    read_confrontation: CorpusConfrontation
    companion: Companion
    levels: ReliabilityLevels
    expiry: ExpiryWatch
    catchup: IndexCatchup
    settings: SurfaceSettings
    clock: Callable[[], float]
    # 인용 동반 상한 — 다른 프로젝트 읽기의 동반 조립도 같은 값을 쓴다.
    citation_cap: int = _NARROWEST_CITATION_CAP
    # 다른 프로젝트의 뜻 검색이 빌리는 이 프로세스의 임베더와 색인 세대.
    embedder: Optional[TextEmbedder] = None
    index_generation: str = ""
    # retrieve의 리랭커 — 다른 프로젝트 검색도 이 한 벌을 빌린다.
    reranker: Optional[Reranker] = None
    # 대면 정책을 읽는 함수 — 쓰기 문이 op 앞에서 부른다.
    confrontation_policy: Optional[Callable[[], object]] = None
    # 설계자가 사람에게 올리는 법의 전역 파일 자리 — 프로필 홈을 쓰지 않는 자리에는 없다.
    global_asking_policy: Optional[Path] = None

    def message_places(self) -> MessagePlaces:
        """프로젝트 사이 메시지의 문 둘이 닿는 자리 — 상대는 등록부로 읽기 전용으로 연다."""
        read_ctx = self.read_ctx

        def own_store_id() -> str:
            return read_ctx.store_identity().store_id

        return MessagePlaces(
            open_partner=lambda project_text: open_message_partner(project_text, _registry_directory(), own_store_id()),
            own_store_id=own_store_id,
            own_messages=read_ctx.project_messages,
            every_partner=lambda: rows_of_every_partner(own_store_id(), _registry_directory()),
        )

    def surfaces(
        self,
        delivered: DeliveredBodies,
        session_writes: Optional[SessionWrites] = None,
    ) -> Tuple[Any, Any]:
        """장부 하나 → 쓰기·읽기 표면 한 쌍 — 문마다 이름의 입구와 출구가 선 꼴이다.

        *session_writes* 는 그 문맥의 세션이 쓴 번호의 자리다 — 쓰기
        표면이 적고 읽기 표면의 TODO 지도가 읽는다.

        지도 산문 층도 장부와 **한 벌**이다 — 내용을 내보내는 문
        둘이 같은 캐시·같은 수요·같은 산문 장부를 문다. 자리는 저장소 옆이고
        (캐시·수요 파일) 읽기 ctx 를 무는 이유는 이 층이 **읽기만** 하기 때문이다:
        산문을 낳는 일은 본체 밖(압축기)이고 여기서는 캐시를 읽어 실을 뿐이다
        (불변식).
        """
        # 호출자의 쓰기 집합 칸 — 세션 자리가 있으면 그것이 written_nos 옆에
        # 함께 지고, 세션을 모르는 무대(조립의 기본 표면)는 이 표면 한 벌의 메모리다.
        # 그 칸은 선언한 문맥에 묶인다. 세션 자리의 칸은 세션 epoch 토큰으로 스스로 재고, 세션을
        # 모르는 메모리 칸만 이 장부가 기다리는 epoch 로 잰다 — 새 문맥이 기다리면 어느 문에서나 미선언으로 읽힌다.
        role_slot: RoleSlot = (
            session_writes if session_writes is not None
            else EpochBoundSlot(MemorySessionWrites(), delivered.epoch_pending)
        )
        # 역할 경계 seam — 이 한 줄을 빼면 쓰기 문은 판정 없이 돈다(모듈 경계).
        role_seam = RoleGate(self.read_ctx, self.database_path, self.global_asking_policy)
        maps = MapProseLayer(
            self.read_ctx,
            MapCacheFile.beside(self.database_path),
            MapDemandFile.beside(self.database_path),
            total=self.settings.map_total(),
            ledger=delivered,
        )
        write_surface = WriteSurface(
            writer=self.bound_writer(),
            corpus=self.indexer,
            confrontation=self.bound,
            drift_meter=self.read_confrontation,
            companion=self.companion,
            expiry=self.expiry,
            settings=self.settings,
            levels=self.levels,
            verdict_value=self.read_ctx.process_definition().written_disposition(),
            clock=self.clock,
            delivered=delivered,
            maps=maps,
            catchup=self.catchup,
            session_writes=session_writes,
            role_seam=role_seam,
            role_slot=role_slot,
            retired_stages=RetiredStageGate(self.read_ctx),
            node_states=NodeStates(self.read_ctx),
            message_places=self.message_places(),
            designer_stages=lambda: designer_stages(self.read_ctx.process_definition()),
            confrontation_policy=self.confrontation_policy,
            waiting=WaitingWorkView(self.read_ctx),
        )
        read_surface = ReadSurface(
            recall=RecallView(
                self.read_ctx,
                self.read_confrontation,
                self.companion,
                self.levels,
                lifetime=delivered,
                maps=maps,
            ),
            pinpoint=PinpointView(
                self.read_ctx,
                self.companion,
                bundle_cap=self.settings.pinpoint_bundle_cap(),
                lifetime=delivered,
            ),
            history=HistoryView(self.read_ctx, lifetime=delivered),
            hierarchy=HierarchyView(self.read_ctx),
            graph=GraphView(self.read_ctx),
            todo=TodoMap(self.read_ctx),
            recency=RecencyView(self.read_ctx),
            expiry=self.expiry,
            settings=self.settings,
            levels=self.levels,
            delivered=delivered,
            catchup=self.catchup,
            # 재개 좌표는 저장소 binding(파일 실경로)과 서버 수명의 키에 매인다
            # 다른 저장소·이전 수명의 좌표는 서명에서 떨어진다.
            cursor_codec=SubtreeCursorCodec(
                process_cursor_key(), os.path.realpath(self.database_path)
            ),
            session_writes=session_writes,
            held_roles=lambda: role_seam.held(role_slot),
            waiting=WaitingWorkView(self.read_ctx),
            # 리뷰 참고 보고서의 장부 — 보고서는 초안과 같은 수명만 이 서버 메모리에 산다.
            upstream=UpstreamReports(
                UpstreamReading(self.read_ctx), process_cursor_key(), self.clock,
                self.settings.expiry_window(), os.path.realpath(self.database_path), delivered,
            ),
            # 함수에 넣는 chain 의 장부 — 같은 수명이고, 이 문맥이 아는 글은 같은 장부가 답한다.
            work_chains=WorkChains(
                WorkChainReading(self.read_ctx), process_cursor_key(), self.clock,
                self.settings.expiry_window(), os.path.realpath(self.database_path), delivered,
            ),
            # 리뷰어의 stage — get_nodes의 상류 보고서 고지 판정 재료.
            reviewer_stage_tags=lambda: StageWork(self.read_ctx.process_definition()).terminal_stages(),
            work_stage_tags=lambda: StageWork(self.read_ctx.process_definition()).work_stages(),
        )
        announcement = StageDefinitionAnnouncement(
            self.read_ctx.stage_definitions, self.read_ctx.definition_revision_no()
        )

        def announced() -> Tuple[Notice, ...]:
            return announcement.pending(self.read_ctx.definition_revision_no())

        return (
            StageNameDoors(write_surface, self.stage_names, announced),
            StageNameDoors(read_surface, self.stage_names, announced),
        )

    def bound_writer(self) -> DurableWriter:
        """쓰기마다 호출의 정의 판을 대조하는 라이터 — 쓰기 표면과 복구 표면이 이것으로 제출한다."""
        return cast(DurableWriter, DefinitionBoundWriter(self.writer, self.read_ctx.definition_revision_no))

    def stage_names(self) -> StageNames:
        """이 호출의 이름 표 — 문이 부를 때마다 한 번 읽는다."""
        self.read_ctx.follow_definition()
        definitions = self.read_ctx.stage_definitions()
        return StageNames.of(
            self.read_ctx.process_definition(), definitions.former_names(), definitions.former_role_names(),
            unspoken=lambda: unspoken_stages(self.read_ctx),
        )


@dataclass(frozen=True)
class ConversationSurfaces:
    """대화 문맥 하나의 표면 두 벌 — 공용 서버의 클라이언트 문맥이 쥔다."""

    write: Any
    read: Any
    # 그 문맥의 열람 장부 — 장부를 묻지 않는 문의 응답에도 풀리지 않는 결속 실패를 싣는 자리가 읽는다.
    delivered: Optional[DeliveredBodies] = None


@dataclass
class _PartlyOpened:
    """What :meth:`ServiceAssembly.open` has opened so far — closed in reverse when a later step fails."""

    read_ctx: Optional[BodyContext] = None
    indexer: Optional[ItemCorpusIndexer] = None
    writer: Optional[DurableWriter] = None
    filling: Optional[BackgroundIndexFill] = None

    def close_after_failure(self, database_path: str) -> None:
        """Close each opened part, newest first; a part that fails to close is logged and the rest still close."""
        logger.error("service assembly failed while opening %r — closing what it opened, then releasing the store",
                     database_path)
        steps: List[Tuple[str, Callable[[], None]]] = []
        filling = self.filling
        if filling is not None:
            steps.append(("background fill", lambda: filling.stop(JOIN_SECONDS)))
        if self.writer is not None:
            steps.append(("writer", self.writer.stop))
        if self.read_ctx is not None:
            steps.append(("read connection", self.read_ctx.close))
        if self.indexer is not None:
            steps.append(("index", self.indexer.close))
        for name, close in steps:
            try:
                close()
            except Exception:
                logger.exception("service assembly — closing the %s after a failed open failed", name)


class ServiceAssembly:
    """열린 저장소 하나에 대한 표면 세 벌(쓰기·읽기·백업) + 그 뒤의 배선 전량."""

    def __init__(
        self,
        writer: DurableWriter,
        read_ctx: BodyContext,
        indexer: ItemCorpusIndexer,
        write_surface: Any,
        read_surface: Any,
        archive_surface: ArchiveSurface,
        filling: Optional[BackgroundIndexFill] = None,
        parts: Optional["SurfaceParts"] = None,
        recovery_surface: Optional[Any] = None,
        hold: Optional[StoreHold] = None,
    ) -> None:
        self._writer = writer
        self._read_ctx = read_ctx
        self._indexer = indexer
        self._write = write_surface
        self._read = read_surface
        self._archive = archive_surface
        self._recovery = recovery_surface
        self._filling = filling
        self._parts = parts
        self._hold = hold
        self._operation_lock = threading.RLock()
        self._stopping = threading.Event()
        self._stopped = False
        self._closed_parts: Set[str] = set()

    # ------------------------------------------------------------ 조립

    @classmethod
    def open(
        cls,
        database_path: str,
        cache_path: str,
        settings: SurfaceSettings,
        embedder: Optional[TextEmbedder] = None,
        embed_host_of: Optional[Callable[[], Endpoint]] = None,
        initial_definition: Optional[StageDefinition] = None,
        clock: Callable[[], float] = time.time,
        citation_cap: int = _NARROWEST_CITATION_CAP,
        background_fill: bool = False,
        embed_generation: Optional[str] = None,
        managed_ollama_directory: Optional[str] = None,
        global_asking_policy: Optional[Path] = None,
        reranker: Optional[Reranker] = None,
        global_confrontation_policy: Optional[Path] = None,
    ) -> "ServiceAssembly":
        """저장소 하나를 열고 표면까지 세운다 — 순서가 계약이다.

        *embedder* 를 주면 실 HTTP를 안 탄다(시험의 주입점). 안 주면
        :func:`build_ollama_embedder` 가 **조립만** 한다 — 첫 임베딩까지
        네트워크를 건드리지 않는다. 그때는 *embed_host_of* 가 있어야 한다(부를
        때마다 search 구역의 지금 주소나 연결 명세를 답한다 · 설계 · 없으면 loud) — 기본값을
        지어내면 그 주소가 설정 어디에도 안 적힌 채 코드 안에서만 산다.

        *background_fill* 이 참이면 화해가 **배경 스레드**로 간다(§모듈 «화해에는
        두 꼴이 있다»): 이 메서드는 화해를 안 기다리고 돌아오고, 그 사이의 정직은
        강등 라벨 ``indexing``(N까지 봤다)이 진다. 그 스레드는 자기 읽기 연결을
        **자기 안에서** 연다(sqlite thread-affine)고, 화해 뒤에는 유지보수
        방아쇠를 계속 두드린다.

        *embed_generation* 은 색인 디렉터리의 이름이 되는 세대 문자열이다. 실
        임베더를 세우는 자리에서는 임베딩 캐시가 쓰는 그 문자열이 기본이고, 임베더
        를 주입한 자리는 :data:`INJECTED_EMBEDDER_GENERATION` 으로 선다 — 주입한
        임베더의 세대를 지어내면 실 배선과 **같은 디렉터리**를 열어 서로의 벡터가
        섞인다.

        *initial_definition* 은 빈 저장소의 첫 판이다 — 판이 이미 있으면 저장소의 것이 선다.

        *global_asking_policy* 는 설계자가 사람에게 올리는 법의 전역 파일 자리다 — 여는 쪽이 프로필 홈에서 정해
        넘긴다. 안 주면 코드 기본과 저장소 옆 파일뿐이다(Hermes 와 시험).

        *reranker* 는 retrieve의 리랭커 한 벌이다 — 여는 쪽이 search 구역의 주소로 세워 넘긴다. 안 주면
        retrieve가 리랭커 없이 후보 차례로 답하고 경고를 싣는다.

        *global_confrontation_policy* 는 초안 대면 정책의 전역 파일 자리다 — 여는 쪽이 프로필 홈에서 정해
        넘긴다. 안 주면 코드 기본과 저장소 옆 파일뿐이다(Hermes 와 시험).
        """
        cls._refuse_memory(database_path)
        cls._ensure_storage_directory(database_path)
        cls._ensure_storage_directory(cache_path)
        # 이 저장소의 본문 상한 — 저장소 옆 body_limit.json을 여기서 한 번 읽어, 형식·설명·
        # 색인·질의·인용이 이 수명 동안 같은 값을 쓴다. 틀린 파일은 여기서 크게 멈춘다.
        settings = settings.with_body_max_chars(read_body_max_chars(database_path))
        # 저장소의 단일 소유 — DB와 색인을 열기 **직전**에 저장소 옆 store.lock을 비차단으로 쥔다. 다른
        # 프로세스가 쥐었으면 StoreAlreadyOwnedError로 여기서 멈추고, 아무것도 열지 않는다. 같은 프로세스 안의 겹친
        # 열기는 수를 센다. 아래 어느 걸음이 실패해도 이미 연 것을 닫은 뒤 쥔 것을 놓는다. 조립은 저장소의 라이터와
        # 색인 하나를 쥐므로 배타로 쥔다 — 같은 프로세스의 둘째 조립도 여기서 거절된다.
        hold = acquire_store(database_path, exclusive=True)
        opened = _PartlyOpened()
        try:
            # (1) 읽기 연결을 **먼저** 연다: 스키마 설치가 여기서 한 번에 끝나므로 뒤에
            #    서는 연결들이 DDL을 다시 치지 않는다. 설치가 겹쳐도 멱등이라 무해
            #    하지만 순서가 서 있으면 «어느 연결이 세웠나»가 한
            #    자리로 남는다.
            read_ctx = opened.read_ctx = build_body_context(database_path, initial_definition)
            real_embedder = embedder or cls._ollama_embedder(
                cache_path, embed_host_of, managed_ollama_directory
            )
            indexer = opened.indexer = ItemCorpusIndexer.beside(
                real_embedder,
                cache_path,
                cls._generation(embedder, embed_generation),
                settings.routing(),
                body_max_chars=settings.body_max_chars(),
            )
            cls._say_index_form(indexer)
            # 대면 정책은 부를 때마다 읽는다 — 대면의 폭과 쓰기 문의 사전 확인이 같은 이 함수를 쓴다.
            confrontation_policy = partial(ConfrontationPolicy.beside, database_path, global_confrontation_policy)
            bound = WriterBoundConfrontation(
                indexer,
                real_embedder,
                lambda: confrontation_policy().breadth(),
                query_chars_cap=settings.query_chars_cap(),
            )
            writer = DurableWriter(
                cls._factory(database_path, initial_definition, bound)
            )
            writer.start()
            opened.writer = writer
            # (2) 기동 화해 — 색인이 디스크에 살아 남으므로 웜 기동은 대조뿐이다. 배경
            #    꼴이면 스레드를 띄우고 **안 기다린다**(악수가 화해를 기다리지 않게).
            filling = opened.filling = cls._started_fill(
                indexer, background_fill, database_path
            )
            filled = 0
            if filling is None:
                filled = fill_corpus_index(indexer, SearchableCorpus(read_ctx))
                # 동기 꼴에는 배경 스레드가 없다 — 조건이 섰으면 여기서 한 번 돈다
                # (안 돌면 판이 영영 안 서고 죽은 행이 영영 안 걷힌다).
                indexer.maintenance().consider()
            read_confrontation = CorpusConfrontation(
                read_ctx,
                indexer,
                real_embedder,
                # 읽기 쪽 한 벌은 retrieve(자기 수 셋)와 표류 계량만 하므로 이 폭을 쓰지 않지만, 대면과 같은 함수를 둔다.
                lambda: confrontation_policy().breadth(),
                query_chars_cap=settings.query_chars_cap(),
                reranker=reranker,
            )
            # 신뢰 수준 조회 한 벌 — 본문 조립과 응답 조립이 같이 문다.
            levels = ReliabilityLevels(read_ctx)
            companion = Companion(read_ctx, citation_cap=citation_cap, levels=levels)
            expiry = ExpiryWatch(writer, clock)
            # 색인 커서 — **채움 뒤에** 초기화한다(설계 «커서 초기값 =
            # 기동 채움 완료 시점의 최대»). 배경 꼴이면 채움이 아직 도는 중이라 이
            # 시점이 채움의 스냅샷보다 **앞**일 수 있는데, 그 어긋남의 비용은 이미
            # 본 자리를 한 번 더 앉히는 것뿐이고(편입은 멱등) 반대로 두면 놓친 자리가
            # 조용히 생긴다 — 커서는 넘치는 쪽에서만 신뢰된다.
            catchup = IndexCatchup(read_ctx, indexer)
            catchup.initialize()
            # 본문 장부는 **이 프로세스의 것**이다(DB에 안 눕는다). 서버가 세션보다
            # 오래 살거나 호스트가 컨텍스트만 접는 경계는 압축 표식이 끊는다. 표식은
            # 저장소 옆에서 읽는다(훅이 별 프로세스라 파일 말고 창구가 없다).
            #
            # ★**한 벌이다**: 내용을 내보내는 문 둘 — 예약 대면과 뜻으로 찾는 검색
            # 이 같은 장부를 보고 적는다. 창구마다 따로 세우면 «이번 수명»이 두
            # 뜻으로 갈려, 검색이 실은 전문이 곧이은 대면에서 다시 실린다(실 배선
            # 관측). 번호로 여는 문들은 이 장부 밖이다.
            delivered = DeliveredBodies(CompactionMark.beside(database_path))
            parts = SurfaceParts(
                database_path=database_path,
                writer=writer,
                read_ctx=read_ctx,
                indexer=indexer,
                bound=bound,
                read_confrontation=read_confrontation,
                companion=companion,
                levels=levels,
                expiry=expiry,
                catchup=catchup,
                settings=settings,
                clock=clock,
                citation_cap=citation_cap,
                embedder=real_embedder,
                index_generation=cls._generation(embedder, embed_generation),
                global_asking_policy=global_asking_policy,
                reranker=reranker,
                confrontation_policy=confrontation_policy,
            )
            write_surface, read_surface = parts.surfaces(delivered)
            logger.info(
                "service assembled — store %r · cache %r · index %s · expiry "
                "window %.1fs",
                database_path,
                cache_path,
                (
                    "filling in the background (the surface answers from now)"
                    if filling is not None
                    else f"{filled} absorbed · {indexer.index_directory()}"
                ),
                settings.expiry_window(),
            )
            return cls(
                writer=writer,
                read_ctx=read_ctx,
                indexer=indexer,
                write_surface=write_surface,
                read_surface=read_surface,
                # 백업 문은 이 조립이 연 **그 경로**를 쥔다 — env를 다시 읽으면
                # «표면이 연 저장소»와 «백업이 내보내는 저장소»가 갈릴 수 있다.
                archive_surface=ArchiveSurface(database_path, expiry),
                filling=filling,
                parts=parts,
                # 복구 병합의 문 다섯 — 백업 문처럼 조립에 하나다:
                # 계획·예산은 저장소 옆 파일이고 적용은 같은 라이터 큐를 지난다.
                hold=hold,
                recovery_surface=StageNameDoors(RecoverySurface(
                    database_path=database_path,
                    read_ctx=read_ctx,
                    writer=parts.bound_writer(),
                    indexer=indexer,
                    catchup=catchup,
                    expiry=expiry,
                    clock=clock,
                    embedder=real_embedder,
                    embedding_generation=cls._generation(embedder, embed_generation),
                ), parts.stage_names),
            )
        except BaseException:
            opened.close_after_failure(database_path)
            hold.release()
            raise

    # ------------------------------------------------------------ 표면

    def conversation(
        self,
        delivered: DeliveredBodies,
        session_writes: Optional[SessionWrites] = None,
    ) -> "ConversationSurfaces":
        """대화 문맥 하나의 표면 두 벌 — **공유 조립 위에 장부만 제 것**이다.

        공용 서버는 저장소 하나에 조립 하나를 두고 대화(클라이언트 문맥)마다
        노출 이력·산문 장부를 따로 쥔다. 그 문맥의 쓰기·읽기
        표면은 같은 라이터·색인·대면·만료 감시를 물고 *delivered* 만 갈린다 —
        영속 노드와 발급 번호는 공유되고 «이미 보여 줬다»만 문맥의 것이다.

        직렬화는 그대로다: 이 표면들도 같은 읽기 연결을 만지므로 부르는 쪽이
        한 번에 하나만
        지나게 한다. 조립을 직접 세운 시험 무대에는 부품 기록이 없다.
        """
        if self._parts is None:
            raise RuntimeError(
                "this assembly was built without its surface parts; only "
                "ServiceAssembly.open builds conversation surfaces"
            )
        write_surface, read_surface = self._parts.surfaces(delivered, session_writes)
        return ConversationSurfaces(write_surface, read_surface, delivered)

    def session_writes(self, context_id: str) -> FileSessionWrites:
        """연결 문맥 하나의 쓴 번호 자리 — direct 는 저장소 옆 세션 운용 파일이다.

        결속된 세션의 ``written_nos`` 에 적고, 결속 전이면 그 문맥의
        ``pending_written_nos`` 에 모은다(:class:`~lncontextservice.surface.session_state.
        SessionStateFile`). 훅이 같은 파일을 읽어 compaction 뒤 재공급에 쓴다.
        """
        database_path = self.database_path()
        if database_path is None:
            raise RuntimeError(
                "this assembly was built without its surface parts; only "
                "ServiceAssembly.open builds session write lists"
            )
        return FileSessionWrites(SessionStateFile.beside(database_path), context_id)

    def session_ledger(self, context_id: str) -> ShownNosLedger:
        """연결 문맥 하나의 장부 — **그 세션의 epoch** 를 저장소 옆 운용 파일에서 읽는다.

        귀속된 호출은 호출자 key 의 장부를 쓴다(:class:`~lncontextservice.surface.
        caller_ledgers.CallerScopedBodies`) — 그 장부는 호출자의 메인 세션 epoch 로 비워진다.

        직접 stdio 서버와 Hermes direct 가 문맥마다 세우는 장부다:
        노출 이력은 문맥의 것이고, 비우는 신호는 훅·어댑터가 세션 운용 파일에
        남긴 epoch 다. 옛 전역 표식은 혼합 판을 감지하는 데만 쓴다.
        """
        database_path = self.database_path()
        if database_path is None:
            raise RuntimeError(
                "this assembly was built without its surface parts; only "
                "ServiceAssembly.open builds session ledgers"
            )
        state = SessionStateFile.beside(database_path)

        def caller_epochs(caller: str) -> CallerEpochs:
            # 귀속된 호출자의 장부는 그 메인 세션의 epoch 로 비운다. 훅이
            # 다른 프로세스에서 그 호출자를 끝냈으면 그 종료 세대로도 비운다.
            session = main_session_of(caller)
            return CallerEpochs(
                lambda: None if state is None else state.session_epoch_token(session),
                caller,
                termination_reader=(
                    lambda: None if state is None else state.termination_of(caller)
                ),
            )

        return ShownNosLedger(
            SessionEpochSource(
                state,
                context_id,
                CompactionMark.beside(database_path),
            ),
            caller_epochs,
            state,
            context_id,
        )

    def database_path(self) -> Optional[str]:
        """이 조립이 연 저장소 파일 — 부품 없는 시험 조립은 ``None``."""
        return None if self._parts is None else self._parts.database_path

    def announced_role_policy(self) -> str:
        """declare_roles 의 설명이 안내할 역할 정책 — 부를 때마다 한 번 읽는다.

        카탈로그가 설명을 지을 때 한 번 부르고, 그 값을 그 카탈로그의 문 호출에 묶는다.
        """
        return announced_role_policy(self.database_path())

    def write(self) -> Any:
        """쓰기 여덟(예약·등록 둘·취소·재배치·수정·리프 대체·삭제[잠김])."""
        return self._write

    def read_store_label(self) -> StoreLabelOutcome:
        """The store's project name as it stands; no MCP tool reads or sets it."""
        return self._writer.submit(ReadStoreLabelOp()).result()

    def set_store_label(self, action: str, name: str, set_by: str) -> StoreLabelOutcome:
        """Set the name through the writer queue while the store is open."""
        return self._writer.submit(SetStoreLabelOp(action, name, set_by, time.time())).result()

    def read(self) -> Any:
        """읽는 문 여섯(recall·핀포인트·이력 2단계·계층구조·연결관계도·최근활동)."""
        return self._read

    def other_project_reads(self) -> OtherProjectReads:
        """읽기 문 열 개의 ``project_text`` 갈래 — 부를 때마다 새로 선다(상태가 없다).

        등록부 자리는 이 프로세스 환경의 실행 영역 뿌리이고, 풀 수 없으면 None 이라 그 갈래가 크게 거절한다.
        """
        parts = self._parts
        if parts is None:
            raise RuntimeError("this assembly was built without its parts; only ServiceAssembly.open wires them")
        return OtherProjectReads(
            parts.settings,
            own_store_id=lambda: self._read_ctx.store_identity().store_id,
            registry_directory=_registry_directory,
            citation_cap=parts.citation_cap,
            search=None if parts.embedder is None else OtherProjectSearch(
                parts.embedder, parts.index_generation, parts.settings, parts.reranker),
        )

    def archive(self) -> ArchiveSurface:
        """백업 문 하나 — 저장소를 git이 나를 텍스트로 내보낸다.

        쓰기도 읽기도 아닌 셋째 결이라 표면이 따로 선다: 쓰기 큐를 안 지나되
        (저장소는 읽기만 한다) 파일을 낳으므로, 어느 한쪽에 얹으면 그 표면의
        계약 문장이 거짓이 된다(:mod:`~lncontextservice.surface.archive_surface`).
        """
        return self._archive

    def recovery(self) -> Any:
        """복구 병합의 문 다섯 — 다른 저장소의 기록을 이력째 들이는 넷째 결.

        부품 없는 시험 조립에는 없다 — 그때 부르면 loud raise 다(조용한 부재는
        «왜 이 문이 없나»를 아무 데도 안 남긴다).
        """
        if self._recovery is None:
            raise RuntimeError(
                "this assembly was built without a recovery surface; only "
                "ServiceAssembly.open wires one"
            )
        return self._recovery

    def unspoken_stages(self) -> FrozenSet[str]:
        """설명에서 빠지는 stage — 열린 것이 없는 물러난 stage."""
        # 문 한 벌은 호출 경계 밖에서도 지어진다 — 공유 읽기 연결은 호출과 겹쳐 만지지 않는다.
        with self._operation_lock:
            return unspoken_stages(self._read_ctx)

    def definition_state(self) -> Tuple[int, FrozenSet[str]]:
        """도구의 설명이 무엇에서 지어지는가 — 저장소의 마지막 판과 설명에서 빠지는 stage."""
        with self._operation_lock:
            self._read_ctx.follow_definition()
            return self._read_ctx.definition_revision_no(), unspoken_stages(self._read_ctx)

    def process_definition(self) -> ProcessDefinition:
        """이 저장소가 선 층 어휘·전이 표 — 도구 목록이 문면을 여기서 세운다.

        조립이 이미 쥐고 있는 것을 돌려줄 뿐이다(읽기 컨텍스트에 실려 있다).
        카탈로그가 env를 다시 읽으면 «표면이 선 표»와 «설명이 말하는 표»가
        갈릴 수 있다 — 한 자리에서 나와야 문면과 거절이 같은 어휘를 쓴다.
        """
        return self._read_ctx.process_definition()

    def recall_near(
        self, queries: Sequence[str], shown: LifetimeLedger, *, limit: int, keep_going: Callable[[], bool],
    ) -> List[Tuple[ConfrontationHit, ...]]:
        """턴 앞의 회상 — 물음마다 히트 한 묶음이고, 층 이름은 이 정의의 지금 이름이다.

        장부 *shown* 은 읽기만 한다. *keep_going* 이 거짓이면 남은 물음을 시작하지 않는다 — 돌려주는 묶음이 물음보다
        적을 수 있다. 한 번 도는 동안 :meth:`operation` 을 쥔다(읽기 연결은 표면의 호출과 함께 쓴다).
        """
        parts = self._parts
        if parts is None:
            raise RuntimeError("this assembly was built without its surface parts; it has nothing to recall from")
        found: List[Tuple[ConfrontationHit, ...]] = []
        with self.operation():
            self._read_ctx.follow_definition()
            process = self._read_ctx.process_definition()
            view = RecallView(
                self._read_ctx, parts.read_confrontation, parts.companion, parts.levels, lifetime=shown)
            for query in queries:
                if not keep_going():
                    break
                hits = view.near(
                    query, recalled_stages(process), cosine_floor=parts.settings.retrieve_candidate_floor(),
                    candidates=RECALL_NEAR_CANDIDATES, limit=limit)
                found.append(tuple(replace(hit, stage_tag=process.name_of(str(hit.stage_tag))) for hit in hits))
        return found

    def surface_settings(self) -> SurfaceSettings:
        """이 조립이 선 표면 예산 — 도구 설명이 유효값을 여기서 읽는다.

        부품 없는 시험 조립에는 없다 — 그때 부르면 loud raise 다(설명이 지어낸
        값을 말하면 안 된다).
        """
        if self._parts is None:
            raise RuntimeError(
                "this assembly was built without its surface parts; only "
                "ServiceAssembly.open knows its surface settings"
            )
        return self._parts.settings

    def accepts_writes(self) -> bool:
        """지금 쓰기를 받는가 — **비우기 전에 물어라**(store 이식 보고의 규율)."""
        return self._write.accepts_writes()

    def indexed(self) -> int:
        """색인이 지금 든 항목 수 — 기동 정직(``indexing`` 라벨의 재료)."""
        return self._indexer.covered()

    def index_form(self) -> int:
        """색인의 꼴 — 꼴 1이면 설치기의 이행을 기다린다."""
        return self._indexer.index_form()

    def migrate_index_form(self, searchable_rows: Callable[[], SearchableRows], limit: int,
                           after_no: int) -> IndexFormMigration:
        """이 조립이 쥔 색인을 꼴 2로 옮기는 한 묶음 — 색인기의 형제로 이행 함수를 돈다.

        *searchable_rows* 는 부르는 스레드가 연 읽기 문맥의 검색 가능 현행이다(sqlite 연결은 스레드에 묶인다).
        """
        indexer = self._indexer
        return migrate_index_form(Path(indexer.index_directory()), indexer.with_form, searchable_rows, limit,
                                  after_no)

    @staticmethod
    def _say_index_form(indexer: ItemCorpusIndexer) -> None:
        """기동의 한 줄: 꼴 1 색인은 WARNING으로 «이행 대기»를 말한다 — 조용히 옛 꼴로 돌지 않는다."""
        form = indexer.index_form()
        if form == LEGACY_FORM:
            logger.warning(
                "index form %d at %s — migration pending: nodes keep the legacy pieces until the global installer "
                "(python -m lninstaller) migrates this index to form %d",
                form, indexer.index_directory(), CURRENT_FORM,
            )
        else:
            logger.info("index form %d at %s", form, indexer.index_directory())

    def is_filling(self) -> bool:
        """배경 보강이 아직 도는가(동기 꼴이면 언제나 거짓)."""
        return self._filling is not None and self._filling.is_running()

    def await_filled(self, timeout: Optional[float] = None) -> bool:
        """배경 보강의 완주(또는 실패·거둠)를 기다린다 — 기다려졌으면 참.

        **시험·probe의 문**이다: 표면은 이 문을 쓰지 않는다(쓰면 배경으로 옮긴
        뜻이 사라진다). 동기 꼴이면 이미 다 찼으므로 즉시 참이다.
        """
        if self._filling is None:
            return True
        return self._filling.wait(timeout)

    def fill_failure(self) -> Optional[str]:
        """배경 보강이 죽었으면 그 사유 — 표면 고지·강등 라벨 밖의 관측 창."""
        return None if self._filling is None else self._filling.failure()

    # ------------------------------------------------------------ 종료

    @contextmanager
    def operation(self) -> Iterator[None]:
        """Serialize a surface call with disposal; never reopen a stopped service."""
        with self._operation_lock:
            if self._stopping.is_set():
                raise RuntimeError("service is stopping or stopped")
            yield

    def stop(self, timeout: float = JOIN_SECONDS) -> None:
        """보강을 거두고 라이터를 세우고(잔여 큐 배수) 읽기 연결을 닫는다.

        순서가 있다: **배경 보강을 먼저 거둔다**(그 스레드가 자기 연결로 읽는
        중이라 라이터·읽기 연결보다 먼저 끝나야 «닫힌 자원 위에서 도는» 창이
        안 생긴다). 그 다음 라이터를 세워야 큐에 남은 op이 다 눕고(``stop`` 은
        센티넬 후 join이라 **항목 소실이 없다**), 마지막이 읽기 연결이다.
        """
        self._stopping.set()
        with self._operation_lock:
            if self._stopped:
                return
            logger.info("service stopping — new calls disabled, active call finished")
            if self._filling is not None:
                # A timeout raises before touching any shared resource. Retrying
                # stop joins the same worker; it never creates another one.
                self._filling.stop(timeout)
            # Every part is closed even when an earlier one fails; a part that failed is kept for a
            # retried stop, and the store stays held until all of them closed.
            failures: List[Tuple[str, BaseException]] = []
            for name, close in self._unclosed_steps():
                try:
                    close()
                except Exception as failure:
                    logger.exception("service stop — closing the %s failed; the store stays held", name)
                    failures.append((name, failure))
                else:
                    self._closed_parts.add(name)
            if failures:
                names = ", ".join(name for name, _ in failures)
                raise RuntimeError(
                    f"service stop left {names} unclosed ({failures[0][1]}); the store stays held until a retried "
                    "stop closes them") from failures[0][1]
            # 저장소의 소유는 **맨 끝에** 놓는다 — 라이터·배경 스레드가 끝나고 연결이 닫힌 뒤라야 다음
            # 소유자가 열어도 이 프로세스의 쓰기와 겹치지 않는다.
            if self._hold is not None:
                self._hold.release()
            self._stopped = True
            logger.info("service stopped — workers joined, read and index connections closed, store ownership released")

    def _unclosed_steps(self) -> List[Tuple[str, Callable[[], None]]]:
        """The parts :meth:`stop` closes, in order (writer, read connection, index), less those already closed."""
        steps: List[Tuple[str, Callable[[], None]]] = [
            ("writer", self._writer.stop),
            ("read connection", self._read_ctx.close),
            ("index", self._indexer.close),
        ]
        return [(name, close) for name, close in steps if name not in self._closed_parts]

    # ------------------------------------------------------------------ 내부

    @staticmethod
    def _generation(
        embedder: Optional[TextEmbedder], given: Optional[str]
    ) -> str:
        """색인 디렉터리의 이름이 되는 세대 — 배선이 말했으면 그것.

        안 말했으면 갈림은 하나다: 실 임베더를 세우는 자리면 임베딩 캐시가 쓰는
        그 문자열이고(캐시와 색인이 같은 날 갈리게), 임베더를 주입한 자리면
        «이름을 안 말한 주입 임베더»다.
        """
        if given:
            return given
        if embedder is None:
            return embedder_generation()
        return INJECTED_EMBEDDER_GENERATION

    @staticmethod
    def _ollama_embedder(
        cache_path: str,
        embed_host_of: Optional[Callable[[], Endpoint]],
        managed_ollama_directory: Optional[str] = None,
    ) -> TextEmbedder:
        """실 임베더 한 벌 — **접속처가 없으면 설 길이 없다**.

        임베더를 주입한 자리(시험·probe)는 여기까지 오지 않는다. 여기까지 온
        것은 «실 ollama를 쓰겠다»는 뜻이고, 그때 접속처는 배선이 대는 값이지
        이 층이 지어낼 값이 아니다 — 지어내면 그 주소가 어느 설정 파일에도 안
        나타나 «어디에 붙어 있나»를 코드로만 답하게 된다.
        """
        if embed_host_of is None:
            raise ValueError(
                "no embedding server address: building the real embedder "
                "requires embed_host_of, and no default is invented. The "
                "opener reads it from the search settings area and "
                "passes it on; call sites that inject an embedder directly "
                "do not need this argument."
            )
        return build_ollama_embedder(
            cache_path, embed_host_of,
            managed_ollama_directory=managed_ollama_directory,
        )

    @staticmethod
    def _started_fill(
        indexer: ItemCorpusIndexer,
        background: bool,
        database_path: str,
    ) -> Optional[BackgroundIndexFill]:
        """배경 꼴이면 보강 스레드를 띄운다(아니면 ``None``).

        팩토리를 넘기고 **부르지 않는다** — 연결은 그 스레드 안에서 태어나야
        한다(라이터 :meth:`_factory` 와 같은 꼴). 그 연결은 스키마를 세우지
        않는다: 첫 연결이 이미 세웠고, DDL은 쓰기라 또 치면 라이터와 잠금을
        다투게 된다(멱등이라 결과는 같지만 기다릴 이유가 없는 대기다).
        """
        if not background:
            return None
        filling = BackgroundIndexFill(
            indexer,
            lambda: attach_body_context(database_path),
            maintenance=indexer.maintenance(),
        )
        filling.start()
        return filling

    @staticmethod
    def _factory(
        database_path: str,
        initial_definition: Optional[StageDefinition],
        bound: WriterBoundConfrontation,
    ) -> Callable[[], BodyContext]:
        """라이터 팩토리 — ctx를 만들고 **그 스레드에서** 대면 한 벌을 묶는다."""

        def factory() -> BodyContext:
            ctx = build_body_context(database_path, initial_definition)
            bound.bind(ctx)
            return ctx

        return factory

    @staticmethod
    def _ensure_storage_directory(path: str) -> None:
        """저장 파일의 부모 디렉토리를 만든다 — 첫 기동 bootstrap.

        저장소는 프로젝트마다 새로 생기므로(«.ln_context/») 디렉토리 준비를
        운용자에게 미루면 첫 기동이 sqlite «unable to open database file»로
        죽는다 — 그 죽음은 MCP 악수 이전이라 호스트 표면에는
        CONNECTION_CLOSED 한 줄로만 보인다(2026-08-12 실 배선 실측). 만든
        사실은 로그로 띄운다(조용한 상태 변화를 남기지 않는다).
        """
        parent = Path(path).resolve().parent
        if parent.is_dir():
            return
        parent.mkdir(parents=True, exist_ok=True)
        logger.info(
            "store directory created — %r (first-start bootstrap)",
            str(parent),
        )

    @staticmethod
    def _refuse_memory(database_path: str) -> None:
        if database_path != ":memory:" and not database_path.startswith(
            "file::memory:"
        ):
            return
        raise ValueError(
            "this assembly cannot stand on an in-memory store: it opens "
            "two connections (read and writer), so ':memory:' becomes two "
            "separate stores and what is written is never read back. Pass a "
            "temporary file path instead."
        )


def _registry_directory() -> Optional[Path]:
    """등록부의 자리 — :func:`~lncontextservice.surface.other_project.default_registry_directory` 에 맡긴다."""
    return default_registry_directory()
