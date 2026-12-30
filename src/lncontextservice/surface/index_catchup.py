"""IndexCatchup — 색인 복구 뒤에 현행 판을 다시 앉히는 자리.

★**형제 프로세스의 판을 들이는 폴링은 은퇴했다**: 저장소는 한 프로세스가 소유하므로(``store.lock``)
다른 프로세스가 이 저장소에 판을 눕히는 일이 없고, 이 프로세스의 쓰기는 라이터 쪽 대면이 쓰는 그
자리에서 색인에 든다. 그래서 표면 진입마다 «커서 뒤의 판»을 읽던 일은 하지 않는다.

남는 일은 하나다 — **색인이 복구(재구축)된 뒤**다. 색인의 복구 세대가 바뀌었거나 재생이 아직 남았으면
(:meth:`~lncontext.body.corpus_indexer.ItemCorpusIndexer.recovery_state`), 판 열의 처음부터 건드려진 번호를 읽어 그
**현행**을 색인에 다시 앉히고 재생을 마쳤다고 적는다. 그 밖의 진입은 아무것도 읽지 않는다.

★**대조하고 다른 것만 앉힌다**(:meth:`~lncontext.body.corpus_indexer.ItemCorpusIndexer.absorb`): 장부의 조각 지문이
현행 본문과 같으면 임베더를 부르지 않는다.

★**물러남·삭제 배제는 이 자리가 지지 않는다**: 검색 가능 현행이 질의마다 계산되므로
(:class:`~lncontext.body.searchable_corpus.SearchableCorpus`) 색인에 남은 낡은 잔재는 모집단 필터가 거른다.

★**실패는 표면 고지로 뜬다**: 재생이 실패하면 잡아서 **문장으로** 돌려주고 복구 세대를 «본 것»으로 적지
않는다(다음 진입이 같은 재생을 다시 한다).
"""

from __future__ import annotations

import logging
import threading
from typing import Dict, Iterable, Tuple

from lncontext.body.body_context import BodyContext
from lncontext.body.corpus_indexer import ItemCorpusIndexer
from lncontext.body.notice import Notice
from lncontext.interface_text import (
    CATCHUP_STAGE_ABSORB,
    CATCHUP_STAGE_READ,
    NOTICE_INDEX_CATCHUP_FAILED,
)

logger = logging.getLogger(__name__)


class IndexCatchup:
    """판 열 커서 하나 — 표면 진입마다 «내가 아직 안 본 판»을 색인에 들인다."""

    def __init__(self, ctx: BodyContext, corpus: ItemCorpusIndexer) -> None:
        """*ctx* 는 **읽기 연결**의 봉투다 — 이 커서는 아무것도 쓰지 않는다."""
        self._items = ctx.items()
        self._corpus = corpus
        # 커서는 표면 스레드가 만지지만, 배경 채움과 겹치는 창이 있어 장부를
        # 락으로 감싼다(색인 자신이 그러는 것과 같은 이유).
        self._lock = threading.Lock()
        self._cursor = 0
        self._recovery = 0

    def initialize(self) -> None:
        """지금의 복구 세대를 «본 것»으로 적는다 — 재생이 남았으면 적지 않아 첫 진입이 재생한다.

        커서는 지금 누운 최대 birth다(관측 창). 기동 채움이 그 앞을 이미 봤다.
        """
        recovery, pending = self._corpus.recovery_state()
        with self._lock:
            self._recovery = -1 if pending else recovery
            self._cursor = self._items.latest_birth()
        logger.debug("index catch-up initialised — recovery %d · pending %s · birth %d", recovery, pending,
                     self._cursor)

    def cursor(self) -> int:
        """마지막 재생(또는 기동)이 본 최대 birth — 시험·probe의 관측 창."""
        with self._lock:
            return self._cursor

    def catch_up(self) -> Tuple[Notice, ...]:
        """색인이 복구됐으면 현행을 다시 앉힌다 — 아니면 아무것도 읽지 않는다. 실패는 문장으로."""
        try:
            recovery, pending = self._corpus.recovery_state()
        except Exception as failure:
            return (self._admit_failed(self.cursor(), failure),)
        with self._lock:
            if recovery == self._recovery and not pending:
                return ()
            seen = self._recovery
        logger.warning("index recovered — recovery %d -> %d (pending %s); replaying the canonical nodes",
                       seen, recovery, pending)
        try:
            touched, advanced = self._items.items_touched_after(0)
        except Exception as failure:
            return (self._read_failed(0, failure),)
        current: Dict[int, Tuple[str, str]] = {}
        try:
            for item_no in touched:
                head = self._items.current(item_no)
                if head is None:
                    continue  # 삭제된 자리 — 앉힐 현행이 없다(모집단이 마저 거른다).
                current[item_no] = (head.gist, head.body)
        except Exception as failure:
            # 노드 하나의 현행 읽기도 읽기 걸음이다 — 고지로 답하고, 복구는 끝난 것으로 적지 않아 다음
            # 진입이 다시 재생한다.
            return (self._read_failed(0, failure),)
        try:
            absorbed = self._corpus.absorb(current)
            if not self._corpus.finish_recovery(recovery):
                raise RuntimeError("index reset during catch-up; canonical replay will retry")
        except Exception as failure:
            return (self._admit_failed(0, failure),)
        with self._lock:
            self._recovery = recovery
            self._cursor = max(self._cursor, advanced)
        logger.info("index replay done — %d nodes touched · %d current · %d newly absorbed (through birth %d)",
                    len(touched), len(current), absorbed, advanced)
        return ()

    def absorb_written(self, item_nos: Iterable[int]) -> Tuple[Notice, ...]:
        """이 프로세스가 쓴 번호를 그 현행으로 색인에 앉힌다 — 쓰기 쪽 대면이 앉히지 않는 대량 쓰기의 자리.

        복구 병합의 적용(:class:`~lncontext.recovery.merge_op.MergeOp`)은 노드를 한 폼으로 들이고 대면을 지나지 않는다.
        판 열을 폴링하던 따라잡기가 은퇴했으므로 그 쓰기를 한 자리가 들일 번호를 이름해 여기로 넘긴다.
        삭제된 번호는 앉힐 현행이 없어 빠진다. 실패는 문장으로 돌려준다.
        """
        numbers = sorted(set(item_nos))
        current: Dict[int, Tuple[str, str]] = {}
        try:
            for item_no in numbers:
                head = self._items.current(item_no)
                if head is not None:
                    current[item_no] = (head.gist, head.body)
        except Exception as failure:
            return (self._read_failed(self.cursor(), failure),)
        try:
            absorbed = self._corpus.absorb(current)
        except Exception as failure:
            return (self._admit_failed(self.cursor(), failure),)
        logger.info("index absorbed this process's written nodes — %d named · %d current · %d newly absorbed",
                    len(numbers), len(current), absorbed)
        return ()

    # ------------------------------------------------------------------ 내부

    @staticmethod
    def _read_failed(cursor: int, failure: Exception) -> Notice:
        return _catchup_failure(CATCHUP_STAGE_READ, cursor, failure)

    @staticmethod
    def _admit_failed(cursor: int, failure: Exception) -> Notice:
        return _catchup_failure(CATCHUP_STAGE_ABSORB, cursor, failure)


def _catchup_failure(
    stage: str, cursor: int, failure: Exception
) -> Notice:
    """따라잡기가 죽은 자리 하나 — **어느 걸음에서** 무엇이 터졌나.

    ★**한 고지에 한 객체**: 예외의 종류·문면·커서·걸음은 서로 다른
    사실이라 각자 칸으로 선다. 걸음(``read`` ⊥ ``absorb``)을 나누는 이유는
    고치는 자리가 다르기 때문이다 — 읽기가 죽으면 저장소 쪽이고 흡수가 죽으면
    색인 쪽이다.
    """
    logger.exception(
        "index catch-up failed at the %s step from cursor %d — %s: %s",
        stage,
        cursor,
        type(failure).__name__,
        failure,
    )
    return Notice(
        kind=NOTICE_INDEX_CATCHUP_FAILED,
        values={
            "index_catchup_error": {
                "stage": stage,
                "kind": type(failure).__name__,
                "message": str(failure),
                "cursor": cursor,
            }
        },
    )
