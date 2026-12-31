"""store_opening — 해소 하나를 **선 저장소 한 벌**로 여는 자리.

기동도 부재 상태의 재해소도 같은 :func:`open_store` 를 지나므로 «어느 저장소를
열었나»의 답이 두 자리에서 갈리지 않는다. 부재를 캐시하지 않는 규율은
:class:`PendingStore` 가 진다 — 저장소를 못 찾고 뜬 서버가 자기 거절문이 안내한
초기화를 자기가 못 보는 자리를 만들지 않기 위해서다.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from lncontextservice.surface.fault_log import FaultLog
from lncontextservice.surface.service_assembly import ServiceAssembly
from lncontext.store.store_discovery import StoreResolution, discover_store
from lncontext.search.endpoint_connection import Endpoint
from lncontext.search.reranker_client import Reranker
from lncontextservice.surface.surface_settings import SurfaceSettings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class OpenedStore:
    """열린 저장소 한 벌 — 조립 · 그 옆의 사고 파일 · «어디를 열었나» 한 문장."""

    assembly: ServiceAssembly
    fault_log: FaultLog
    statement: str


def open_store(
    resolution: StoreResolution,
    settings: SurfaceSettings,
    embed_host_of: Callable[[], Endpoint],
    managed_ollama_directory: Optional[str] = None,
    global_asking_policy: Optional[Path] = None,
    global_confrontation_policy: Optional[Path] = None,
    reranker: Optional[Reranker] = None,
) -> OpenedStore:
    """해소 하나 → 선 저장소 하나. **기동과 재해소가 같은 이 함수를 쓴다.**

    순서가 계약이다: 사고 파일은 **조립보다 먼저** 선다(조립이 사고의 자리를
    정하는 게 아니라 저장소의 자리가 정하고, 조립이 터지는 사고도 있다). stage 의
    정의는 저장소가 쥐고 있어 여기서 읽을 파일이 없다.

    ★**화해는 배경으로 간다**: 색인 디렉터리가 아직 없는 **첫** 기동의 채움(실측
    104초)이 ``open`` 안에서 완주하면 그 시간이 통째로 악수·응답 앞에 선다.
    색인이 살아 남은 뒤의 기동은 대조뿐이라 짧지만
    꼴을 갈라 둘 이유는 그대로다 — «짧을 것이다»에 기대는 배선은 처음 한
    번을 설명하지 못한다.

    *global_asking_policy* 는 설계자가 사람에게 올리는 법의 전역 파일 자리다.
    *global_confrontation_policy* 는 초안 대면 정책의 전역 파일 자리다.
    *embed_host_of* 와 *reranker* 는 여는 쪽이 search 구역에서 지은 것이다 — 둘 다 부를 때마다 지금의
    연결 명세(주소·API 키·CA 번들)를 묻는다. *reranker* 를 안 주면 retrieve가 리랭커 없이 답하고 경고를 싣는다.
    """
    database_path, cache_path = resolution.opened()
    fault_log = FaultLog.beside(database_path)
    assembly = ServiceAssembly.open(
        database_path=database_path,
        cache_path=cache_path,
        settings=settings,
        embed_host_of=embed_host_of,
        background_fill=True,
        managed_ollama_directory=managed_ollama_directory,
        global_asking_policy=global_asking_policy,
        global_confrontation_policy=global_confrontation_policy,
        # 리랭커는 여는 쪽이 search 구역으로 지은 것이다 — 기동과 재해소가 같은 이 자리를 지난다.
        reranker=reranker,
    )
    return OpenedStore(assembly, fault_log, resolution.statement())


class PendingStore:
    """아직 서지 못한 저장소 — **호출마다 다시 찾고, 찾으면 그 자리에서 세운다.**

    ★**부재는 캐시하지 않는다**(hermes 무대가 먼저 세운 원칙): 기동의
    부재를 프로세스 수명 내내 쥐면, 이 서버가 거절문으로 안내한 초기화 명령을 이
    서버가 못 본다. 자기가 시킨 일을 자기가 못 보는 자리다. **있음은 그대로
    캐시다** — 있던 저장소의 소멸은 재해소의 대상이 아니라 조립이 크게 실패하는
    자리이고(그 실패는 사고로 뜬다), 그래서 부재→조립의 전이는 한 번뿐이고
    되돌아가지 않는다.

    ★**재해소는 기동의 발견과 같은 함수를 같은 인자로 다시 부르는 것이다** —
    ``discover_store(Path.cwd)``. 판정을 여기서 새로 지으면 «어느 저장소를
    열었나»의 답이 기동과 호출에서 갈린다.
    """

    def __init__(
        self,
        settings: SurfaceSettings,
        embed_host_of: Callable[[], Endpoint],
        absence: str,
        managed_ollama_directory: Optional[str] = None,
        absence_reason: str = "",
        global_asking_policy: Optional[Path] = None,
        global_confrontation_policy: Optional[Path] = None,
        reranker: Optional[Reranker] = None,
    ) -> None:
        self._global_asking_policy = global_asking_policy
        self._global_confrontation_policy = global_confrontation_policy
        self._settings = settings
        self._embed_host_of = embed_host_of
        self._reranker = reranker
        self._managed_ollama_directory = managed_ollama_directory
        self._absence = absence
        # 부재의 사유(:mod:`~lncontext.store.store_discovery` 의 ``ABSENT_*``)
        # 거절의 처방이 «세우는 명령»인지 수리인지 사람의 확인인지를 사유가
        # 가른다. 문장과 함께 재해소마다 갱신된다.
        self._absence_reason = absence_reason
        self._opened: Optional[OpenedStore] = None

    # -------------------------------------------------------------- 조회

    def absence(self) -> str:
        """가장 최근에 걸은 범위의 문장 — 거절문의 «왜»가 이것을 싣는다."""
        return self._absence

    def absence_reason(self) -> str:
        """가장 최근 부재의 사유 — 거절이 처방을 고르는 근거."""
        return self._absence_reason

    def opened_now(self) -> Optional[OpenedStore]:
        """지금 다시 해소한다 — 찾으면 세워서 돌려주고, 없으면 ``None``.

        조립의 실패를 여기서 삼키지 않는다: «저장소는 있는데 못 연다»를 «아직
        없다»로 접으면 그 처방(«초기화하라»)이 영원히 안 듣는다.
        """
        resolution = discover_store(Path.cwd())
        if not resolution.found():
            self._absence = resolution.statement()
            self._absence_reason = resolution.absence_reason
            return None
        logger.info(
            "server that started with no store found one — %s",
            resolution.statement(),
        )
        opened = open_store(
            resolution, self._settings, self._embed_host_of,
            self._managed_ollama_directory, self._global_asking_policy,
            global_confrontation_policy=self._global_confrontation_policy,
            reranker=self._reranker,
        )
        self._opened = opened
        return opened

    # -------------------------------------------------------------- 수명

    def stop(self) -> None:
        """세운 조립이 있으면 거둔다 — 엔트리의 ``finally`` 가 부른다.

        한 번도 못 세웠으면 거둘 것이 없다(그것도 정상 상태다).
        """
        if self._opened is not None:
            self._opened.assembly.stop()
