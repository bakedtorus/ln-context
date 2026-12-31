"""SurfaceRegistry — **저장소마다 표면 한 벌**을 lazy 하게 세워 캐시한다.

v0.2 의 ``_ServiceRegistry`` 를 그대로 이식한 자리다. 그쪽의 문장은 «durable 은
프로세스 유일이 아니라 **프로젝트 유일**»이었고, 0.3 에서도 같다 — 다만 파티션
키가 git root 가 아니라 **발견된 저장소의 자리**(``.ln_context/store.sqlite3``)다.

★**«한 기동 한 저장소»의 뜻은 조립 단위로 유지되고, 플러그인은 그 조립을 여럿
캐시할 뿐이다.** :class:`~lncontextservice.surface.service_assembly.ServiceAssembly` 하나는
여전히 저장소 하나에 대한 연결 둘·임베더 한 벌·색인 한 벌이고, 그 불변식은 이
모듈이 조립을 여러 벌 쥔다고 해서 흔들리지 않는다. 흔들리는 것은 «프로세스 =
저장소»라는 **배포 형태의 우연**뿐인데, hermes 게이트웨이에서는 그 우연이 애초에
성립하지 않는다(서버명당 프로세스 하나 · 스폰에 세션 cwd 없음).

★**조립의 캐시 키는 저장소 파일의 경로다.** 세션 id 가 아니다 — 같은 프로젝트에서
도는 세션 열은 **한 조립**을 나눠 써야 sqlite 연결과 색인이 열 벌로 불어나지 않는다.
반대로 다른 프로젝트는 다른 파일이라 프로세스 안에서 경합하지 않는다(프로세스
사이의 직렬화는 sqlite 파일 잠금이 진다).

★**문 한 벌은 세션마다다**: 조립은 공유하되 «이미 보여 줬다»의
장부는 세션의 것이라, 같은 저장소의 문을 세션 키(``hermes:<session_id>``)마다
따로 세운다. 그 장부는 저장소 옆 세션 운용 파일의 epoch 로 비워지고, 문맥 ID 는
세션 키 그대로다 — hermes 는 호출 전에 세션을 알므로 결속을 응답 뒤 훅에 기대지
않고 문을 세우는 자리에서 곧 결속한다. DB 호출의 잠금은 조립 단위로 그대로
공유된다(:func:`~lncontextservice.surface.tool_catalog.build_conversation_catalog`).
세션 id 없이 온 호출은 캐시하지 않고 생략을 보류한 문으로 답한다 — 빈 ID 를 공용
세션에 모으지 않는다.

★**조립은 잠금 안에서 짓는다**: 두 세션이 같은 저장소로 동시에 들어오면 조립이
두 번 서고 그중 하나는 아무도 안 쓴 채 라이터 스레드를 물고 남는다. 짓는 동안
남을 기다리게 하는 비용(화해는 배경으로 가므로 짧다)이 그 누수보다 싸다.

★**화해는 배경으로 간다**: 이 조립은 **살아 있는 턴 안에서** 서므로, 색인이 아직
없는 첫 기동의 채움(실측 104초)이 :meth:`ServiceAssembly.open` 안에서 완주하면 그
시간이 통째로 첫 도구 호출 앞에 선다. 그 사이의 정직은 강등 라벨 ``indexing`` 이
진다(MCP 서버 엔트리가 악수 마감 앞에서 켜는 것과 **같은 이유·같은 꼴**). 색인이
살아 남은 뒤의 기동은 대조뿐이라 짧다.

★**검색 설정은 Hermes 플러그인 구역에서 읽는다** — config.yaml의
``plugins.entries.<플러그인 키>`` 항목이고, :mod:`~lnhermes.plugin_settings` 가 그 읽기를 진다. 프로세스 env는
``*_api_key_env`` 가 이름한 변수의 값으로만 쓰이고, :func:`~lncontextservice.surface.server_environment.
process_environment` 가 준 것을 넘긴다. embed_host가 없거나 API 키·CA 번들을 쓸 수 없으면 첫 조립이 서는 순간 :class:`ValueError` 로 멈추고, 그 문면은 항목의 자리와 경로를
말하며 도구 응답의 오류로 나간다 — **턴은 산다**(:mod:`~lnhermes.surface_doors`).
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from typing import Callable, Dict, Optional, Tuple

from lncontext.search.endpoint_connection import EndpointConnection
from lnhermes import plugin_settings
from lncontextservice.surface.delivered_bodies import DeliveredBodies, SuspendedEpochs
from lncontextservice.surface.fault_log import FaultLog
from lncontextservice.surface.hermes_call_attribution import HermesDoorAttribution
from lncontextservice.surface.mcp_server import McpServer, build_conversation_server
from lncontextservice.surface.server_environment import process_environment
from lncontextservice.surface.service_assembly import ServiceAssembly
from lncontextservice.surface.session_state import SessionKey, SessionStateFile
from lncontextservice.surface.session_writes import SessionDoorWrites
from lncontextservice.surface.surface_settings import SurfaceSettings
from lncontextservice.surface.tool_catalog import build_conversation_catalog
from lnhermes.session_store import SessionStore
from lncontextservice.caller_names import HERMES_NAMESPACE

logger = logging.getLogger(__name__)

# 조립을 짓는 손의 꼴 — 시험이 갈아 끼우는 seam(v0.2 ``_ServiceRegistry.install``).
SurfaceBuilder = Callable[[SessionStore], ServiceAssembly]

# 세션 키의 이름공간 HERMES_NAMESPACE — hermes 가 준 session_id 는 이 출처의 것이다.


def surface_settings() -> SurfaceSettings:
    """표면 예산 한 벌 — MCP 서버와 **같은 모듈 상수**를 쓴다.

    무대가 둘이라고 값이 둘이 되면 같은 저장소가 무대마다 다른 예산으로 답한다.
    값의 소유자는 :mod:`~lncontextservice.surface.surface_settings` 하나다.
    """
    return SurfaceSettings()


def embed_host() -> str:
    """임베딩 서버 접속처 — 플러그인 항목(``plugins.entries.<키>.embed_host``)의 지금 값, **없으면 크게 실패한다**
    (문면은 그 항목의 자리와 config.yaml 경로를 말한다)."""
    return plugin_settings.required_plugin_embed_host()


def embed_connection() -> EndpointConnection:
    """저장소를 여는 자리의 검증 — 플러그인 항목의 지금 연결 명세, **주소가 없거나 API 키·CA 번들을 쓸 수 없으면 크게
    실패한다**. 연 뒤의 임베더는 :func:`~lnhermes.plugin_settings.plugin_embed_connection_reader` 로 읽는다."""
    return plugin_settings.required_plugin_embed_connection(process_environment())


def open_surface(store: SessionStore) -> ServiceAssembly:
    """저장소 하나 → 표면 조립 한 벌(기본 손 · 시험은 이 자리를 갈아 끼운다).

    검색 설정은 Hermes 플러그인 구역에서 읽는다 — 임베더와 리랭커는 부를 때마다 그 항목을
    다시 물으므로 config.yaml을 고치면 다음 검색이 새 주소를 쓴다. 저장소를 여는 자리는 embed_host가 없거나 API 키·CA
    번들을 쓸 수 없으면 크게 멈춘다. 연 뒤에 쓸 수 없게 되면 검색이 낱말로 답하고 고지한다.
    """
    database_path, cache_path = store.paths()
    embed_connection()
    return ServiceAssembly.open(
        database_path=database_path,
        cache_path=cache_path,
        settings=surface_settings(),
        embed_host_of=plugin_settings.plugin_embed_connection_reader(process_environment()),
        background_fill=True,
        managed_ollama_directory=plugin_settings.plugin_managed_ollama_directory_if_set(),
        reranker=plugin_settings.plugin_reranker_following(process_environment()),
    )


@dataclass
class _OpenStore:
    """캐시 한 칸 — 조립 하나와 그 위에 세션마다 선 문들은 같이 나고 같이 죽는다."""

    assembly: ServiceAssembly
    doors: Dict[str, McpServer] = field(default_factory=dict)
    # 세션마다 문의 쓴 번호와 쓰기 집합 자리.
    session_writes: Dict[str, SessionDoorWrites] = field(default_factory=dict)


class SurfaceRegistry:
    """저장소 경로 → 표면 한 벌. **프로세스 전역·잠금 보호·lazy 1회.**"""

    def __init__(self, builder: Optional[SurfaceBuilder] = None) -> None:
        self._lock = threading.Lock()
        self._open: Dict[str, _OpenStore] = {}
        self._builder: SurfaceBuilder = builder or open_surface

    # ------------------------------------------------------------------ 조회

    def doors_for(
        self, store: SessionStore, session_id: Optional[str] = None
    ) -> McpServer:
        """이 저장소의 문 한 벌 — 없는 저장소에는 **빈 표면**이 선다.

        빈 표면은 캐시하지 않는다: 사유가 세션의 자리마다 다르고(어디서 얼마나
        걸었나), 세우는 값이 0이다. 그 서버는 악수·목록에 정상으로 답하고 문을
        두드리면 «저장소가 없다»를 배선 안내와 함께 문장으로 답한다 — MCP 무대의
        그 응답과 **같은 코드·같은 꼴**이다.
        """
        if not store.found():
            return McpServer(
                (),
                fault_log=FaultLog(None),
                absence=store.statement(),
                absence_reason=store.absence_reason,
                absence_remedy_command=store.remedy_command,
            )
        key, _ = store.paths()
        with self._lock:
            standing = self._open.get(key)
            if standing is None:
                logger.info("lnhermes: opening the surface — %s", key)
                standing = _OpenStore(self._builder(store))
                self._open[key] = standing
            if not session_id:
                # 세션을 모르는 호출 — 캐시하지 않고, 세션 간 생략을 보류한 문이다.
                logger.warning(
                    "lnhermes: a surface call without a session id — answering with "
                    "cross-session elision suspended (store %s)", key,
                )
                return McpServer(
                    build_conversation_catalog(
                        standing.assembly,
                        standing.assembly.conversation(DeliveredBodies(SuspendedEpochs())),
                    ),
                    fault_log=_faults(key),
                )
            context = SessionKey(HERMES_NAMESPACE, session_id).text()
            doors = standing.doors.get(context)
            if doors is None:
                # 세션의 쓴 번호는 이 문(플러그인 프로세스 메모리)에 살고, 쓰기 집합은 저장소 옆 세션
                # 운용 파일의 그 세션 칸에 산다 — 플러그인이 다시 떠도 역할이 남고, 압축이 준 새 session
                # id 에는 계보가 앞 역할을 옮긴다. 문맥 = 세션이라 결속 전이 없다. 이 세션 문 자체가 호출자다
                # 판의 호출자 칸이 그 세션 key 를 싣는다. 메모리 저장소면 그 칸도 문의 메모리다.
                writes = SessionDoorWrites(SessionStateFile.beside(key), context)
                doors = build_conversation_server(
                    standing.assembly, context, _faults(key),
                    session_writes=writes,
                    attribution=HermesDoorAttribution(context),
                )
                standing.session_writes[context] = writes
                self._bind(key, context)
                standing.doors[context] = doors
                logger.info("lnhermes: doors opened for session %s — %s", context, key)
            return doors

    @staticmethod
    def _bind(database_path: str, context: str) -> None:
        """hermes 는 호출 전에 세션을 안다 — 문맥 = 세션 키로 곧 결속한다."""
        state = SessionStateFile.beside(database_path)
        if state is None:
            return
        try:
            outcome = state.bind(
                SessionKey(HERMES_NAMESPACE, context.split(":", 1)[1]), context
            )
        except Exception as failed:  # noqa: BLE001 — 결속 실패는 문을 막지 않는다.
            logger.error(
                "lnhermes: session %s could not be bound in the session state — %s "
                "(its ledger stays unbound and epochs for it are not applied)",
                context, failed,
            )
            return
        logger.info("lnhermes: session %s bound (%s)", context, outcome.kind)

    def opened(self) -> Tuple[str, ...]:
        """지금 서 있는 저장소 전량 — 시험과 진단이 읽는다."""
        with self._lock:
            return tuple(self._open)

    # ------------------------------------------------------------------ 수명

    def install(self, builder: SurfaceBuilder) -> None:
        """조립을 짓는 손을 갈아 끼운다 — **시험 seam**(선 것은 먼저 거둔다)."""
        with self._lock:
            self._stop_all()
            self._builder = builder

    def reset(self) -> None:
        """선 표면 전량을 거두고 기본 손으로 되돌린다 — 시험 간 격리.

        라이터 스레드와 배경 보강 스레드가 뜨므로 거두지 않으면 시험 사이에
        스레드가 쌓인다(:meth:`ServiceAssembly.stop` 이 순서를 안다).
        """
        with self._lock:
            self._stop_all()
            self._builder = open_surface

    def _stop_all(self) -> None:
        """부르는 쪽이 잠금을 쥔다 — 하나가 터져도 나머지는 거둔다."""
        failures = []
        for key, standing in tuple(self._open.items()):
            try:
                standing.assembly.stop()
            except Exception as failure:  # noqa: BLE001 — 거둠은 끝까지 간다.
                failures.append(failure)
                logger.exception(
                    "lnhermes: the surface could not be closed — %s", key
                )
            else:
                del self._open[key]
        if failures:
            raise ExceptionGroup("surfaces could not be closed; retained for retry", failures)


def _faults(database_path: str) -> FaultLog:
    """사고 파일은 **저장소 옆**이다 — 조립이 아니라 저장소의 자리가 정한다."""
    return FaultLog.beside(database_path)


# 프로세스 전역 캐시 하나. 클래스 밖에 두는 이유는 세션 표와 같다: 호스트가
# 엔진을 에이전트마다 deepcopy 해도 **저장소 하나에 조립 하나**여야 한다.
REGISTRY = SurfaceRegistry()


__all__ = [
    "REGISTRY",
    "SurfaceBuilder",
    "SurfaceRegistry",
    "embed_connection",
    "embed_host",
    "open_surface",
    "surface_settings",
]
