"""BackgroundIndexFill — 기동 화해와 유지보수를 **악수 뒤로** 옮기는 배경 스레드.

§13.2가 «색인 편입 = 등록·대체·삭제 동기 + **배경 보강**»으로 기울여 둔 자리의
실물이다. 고친 문제는 이것이다: :meth:`ServiceAssembly.open` 이 채움을
동기로 완주하고 그 다음에 ``serve`` 하므로, 콜드 기동(실측 104초)이 **MCP 악수
앞에 통째로 선다** — 클라이언트는 서버가 죽은 줄 안다.

색인이 디스크에 살아 남게 된 뒤 이 스레드가 지는 일은 둘이다 —
**기동 화해**(장부와 검색 가능 현행의 대조 · 웜 기동이면 사실상 대조뿐)와, 그
뒤로 계속 두드리는 **유지보수 방아쇠**(라우팅 판 세우기·재구축).
유지보수가 쓰기 폼 안이 아니라 여기 있는 이유는 하나다: 등록 한 건의 op이 색인
재학습을 기다리면 그 한 건의 지연이 색인 규모의 함수가 되고, 그 사실은 어느
표면에도 안 실린다.

옮기면서 지키는 것이 셋이다:

1. **연결은 그 스레드의 것**(sqlite thread-affine): 채움 스레드가 자기
   :class:`~lncontext.body.body_context.BodyContext` 를 **자기 안에서 열고 자기
   안에서 닫는다**. 라이터가 자기 ctx를 자기 스레드에서 만드는 것과 같은 꼴이다.
   공유하는 것은 **락을 가진 것들뿐**이다 — 색인(자기 락)·임베딩 캐시(연산마다
   연결을 열고 닫는다)·벡터 스토어(자기 락).
2. **채우는 동안 표면은 열려 있다**: 그 정직은 강등 라벨 ``indexing``(N까지
   봤다)이 진다. 정본이 정의만 해 두고 도달 경로가 없던 라벨이 여기서
   처음으로 실제 상태가 된다.
3. **실패는 loud**: 임베더가 죽든 연결이 못 서든, 조용히 «완주»로 접지
   않는다 — error 로그 + :meth:`~lncontext.body.corpus_indexer.ItemCorpusIndexer.
   fill_halt` 에 사유가 남아 recall 응답의 고지로 나간다. **프로세스는 죽이지
   않는다**: 이미 찬 벡터 몫과 덮지 못한 번호의 낱말(BM25) 몫이 여전히 답하고, 그 절반이 절반이라는
   사실이 표면에 실리는 것이 정직의 최대치다(죽이면 아무것도 못 답한다).

★**거둠은 기다림이 아니다**: :meth:`stop` 은 «다음 묶음부터 그만»을 켜고 join
한다 — 콜드 전량이 104초인데 세션 종료가 그만큼 기다릴 수는 없다. 그래서 정지
신호는 묶음 사이에서 보이고(:func:`~lncontext.body.corpus_assembly.
fill_corpus_index` 의 *keep_going*), 못 채운 나머지는 «중단»으로 남는다.
"""

from __future__ import annotations

import logging
import threading
from typing import Callable, Optional

from lncontext.body.body_context import BodyContext
from lncontext.body.corpus_assembly import fill_corpus_index
from lncontext.body.corpus_indexer import FILL_BATCH_CHUNKS, ItemCorpusIndexer
from lncontext.body.searchable_corpus import SearchableCorpus
from lncontext.interface_text import FILL_STOP_ERROR
from lnsealedrecord.index_maintenance import IndexMaintenance

logger = logging.getLogger(__name__)

# 거둠이 기다려 주는 최대 시간 — 한 묶음(조각 48개 = 실측 ~0.5초)이 끝나기를
# 기다리는 자리라 넉넉하다. 넘기면 **조용히 두지 않고** error로 말한다.
JOIN_SECONDS = 30.0

# 스레드 이름 — 로그(`threadName`)와 시험이 «이 일이 어느 스레드에서 났나»를
# 같은 한 이름으로 읽게. 이름이 두 자리에 살면 진단이 흩어진다.
FILL_THREAD_NAME = "lncontext-index-fill"

# 화해 뒤 유지보수 방아쇠를 다시 두드리기까지의 간격(초). 조건이 안 서면 방아쇠는
# 조용하므로 이 주기의 비용은 «장부 메타 두 줄 읽기»다 — 짧게 잡을 이유도, 길게
# 잡아 판이 한 세션 내내 안 서게 둘 이유도 없다.
MAINTENANCE_INTERVAL_SECONDS = 60.0


class BackgroundIndexFill:
    """색인 보강 한 벌 — 시작·거둠·완주 관측만 내주는 스레드 한 마리."""

    def __init__(
        self,
        indexer: ItemCorpusIndexer,
        open_context: Callable[[], BodyContext],
        batch: int = FILL_BATCH_CHUNKS,
        maintenance: Optional[IndexMaintenance] = None,
        interval: float = MAINTENANCE_INTERVAL_SECONDS,
    ) -> None:
        """*open_context* 는 **채움 스레드 안에서** 불린다(sqlite thread-affine).

        *maintenance* 를 주면 화해 뒤에도 이 스레드가 살아 그 방아쇠를 *interval*
        마다 두드린다(안 주면 화해만 하고 끝난다 — 유지보수를 다른 자리가 진다는
        뜻이라 조용한 부재가 아니다).
        """
        self._indexer = indexer
        self._open_context = open_context
        self._batch = batch
        self._maintenance = maintenance
        self._interval = interval
        self._thread: Optional[threading.Thread] = None
        self._done = threading.Event()
        self._keep_going = threading.Event()
        self._stopping = threading.Event()
        self._lock = threading.Lock()
        self._filled = 0
        self._failure: Optional[str] = None
        self._close_failure: Optional[Exception] = None

    # ------------------------------------------------------------------ 수명

    def start(self) -> None:
        """스레드를 띄운다 — 한 번만(이중 기동은 보강 둘이라 loud raise)."""
        if self._thread is not None:
            raise RuntimeError(
                "BackgroundIndexFill: already started — two overlapping "
                "fills overwrite each other's progress marker"
            )
        self._keep_going.set()
        self._stopping.clear()
        thread = threading.Thread(
            target=self._run, name=FILL_THREAD_NAME, daemon=True
        )
        self._thread = thread
        thread.start()
        logger.info(
            "background index fill started — the surface answers while it "
            "fills"
        )

    def stop(self, timeout: float = JOIN_SECONDS) -> None:
        """다음 묶음부터 그만두게 하고 거둔다 — **유령 스레드를 안 남긴다**.

        Timeout raises: callers must retain shared resources and retry stop.
        """
        self._keep_going.clear()
        self._stopping.set()
        thread = self._thread
        if thread is None:
            if self._close_failure is not None:
                raise RuntimeError("background read connection close failed") from self._close_failure
            return
        thread.join(timeout)
        if thread.is_alive():
            logger.error(
                "background index fill was not joined within %.0fs — the "
                "thread is still alive (a batch may be waiting on the "
                "embedder)",
                timeout,
            )
            raise TimeoutError(
                "background index fill is still alive; shared resources must stay open"
            )
        self._thread = None
        if self._close_failure is not None:
            raise RuntimeError("background read connection close failed") from self._close_failure

    # ------------------------------------------------------------------ 관측

    def is_running(self) -> bool:
        """아직 **화해 중**인가 — 강등 라벨의 «왜»를 묻는 자리(시험·probe).

        화해가 끝난 뒤 유지보수 방아쇠를 두드리며 사는 동안은 거짓이다: 표면이
        묻는 것은 «색인이 아직 덜 찼나»이지 «스레드가 사나»가 아니다.
        """
        return self._thread is not None and not self._done.is_set()

    def wait(self, timeout: Optional[float] = None) -> bool:
        """완주(또는 실패·거둠)까지 기다린다 — 기다려졌으면 참.

        시험과 probe가 «채움 완주 후»를 결정적으로 관측하는 문이다. 표면은 이
        문을 안 쓴다 — 쓰면 배경으로 옮긴 뜻이 없다.
        """
        return self._done.wait(timeout)

    def filled(self) -> int:
        """지금까지 이 보강이 앉힌 항목 수."""
        with self._lock:
            return self._filled

    def failure(self) -> Optional[str]:
        """죽었으면 그 사유(안 죽었으면 ``None``) — 로그 밖의 관측 창."""
        with self._lock:
            return self._failure

    # ------------------------------------------------------------------ 내부

    def _run(self) -> None:
        """화해 한 판 + 유지보수 — 자기 연결을 열고, 돌고, 자기 연결을 닫는다."""
        ctx: Optional[BodyContext] = None
        try:
            ctx = self._open_context()
            filled = fill_corpus_index(
                self._indexer,
                SearchableCorpus(ctx),
                batch=self._batch,
                keep_going=self._keep_going.is_set,
            )
            with self._lock:
                self._filled = filled
            logger.info(
                "background index fill finished — %d absorbed (through "
                "node %d)",
                filled,
                self._indexer.covered_through(),
            )
        except Exception as failure:
            # 조용한 «완주» 금지: 사유는 여기 로그와 색인의 중단 표식 둘로
            # 남고, 표면은 강등 라벨 + 고지로 그것을 싣는다(rule 13).
            reason = f"{type(failure).__name__}: {failure}"
            with self._lock:
                self._failure = reason
            if self._indexer.fill_halt() is None:
                # 채움 안(admit_many)의 실패는 이미 표식을 남겼다. 여기서 마저
                # 남기는 것은 **시작도 못 한** 실패(연결이 안 서는 등) — 그때도
                # «왜 색인이 비었나»가 표면 고지에 실려야 한다(halt_fill이 공개인
                # 이유가 바로 이 자리다).
                self._indexer.halt_fill(FILL_STOP_ERROR, reason)
            logger.exception(
                "background index fill died — the index stays partly "
                "filled (the surface reports it with a degraded label and "
                "a notice)"
            )
        finally:
            self._close(ctx)
            self._done.set()
        if self._close_failure is not None:
            return
        self._maintain_until_stopped()

    def _maintain_until_stopped(self) -> None:
        """거둘 때까지 유지보수 방아쇠를 두드린다 — 처음 한 번은 화해 직후다.

        방아쇠 자신이 실패를 삼키지 않고 문장으로 답하므로(그리고 크게 로그하므로)
        여기서 다시 감쌀 것이 없다 — 이 루프는 «언제 두드리나»만 안다.
        """
        maintenance = self._maintenance
        if maintenance is None:
            return
        if self._stopping.is_set():
            return
        maintenance.consider()
        while not self._stopping.wait(self._interval):
            maintenance.consider()

    def _close(self, ctx: Optional[BodyContext]) -> None:
        """연결 반납 — **연 스레드에서** 닫는다(sqlite thread-affine)."""
        if ctx is None:
            return
        try:
            ctx.close()
        except Exception as failure:
            self._close_failure = failure
            logger.exception(
                "background index fill — returning the read connection "
                "failed"
            )
