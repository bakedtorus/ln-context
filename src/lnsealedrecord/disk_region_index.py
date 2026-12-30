"""DiskRegionIndex — 디스크에 사는 조각 벡터 색인.

한 세대의 색인 디렉터리 위에 다섯을 배선한다: 행렬 파일 한 벌
(:class:`~lnsealedrecord.vector_matrix.VectorMatrix`), 행 장부
(:class:`~lnsealedrecord.index_ledger.IndexLedger`), 라우팅 판
(:class:`~lnsealedrecord.routing_epoch.RoutingEpoch`), 질의 경로, 그리고 재구축
(:class:`~lnsealedrecord.index_compaction.IndexCompaction`).

★**벡터 사본은 프로세스마다가 아니라 파일 하나다**: 세션마다 서버가 떠도 모든
프로세스가 같은 행렬 파일을 메모리 매핑으로 읽어 페이지 캐시를 나눠 쓴다. 형제
프로세스가 덧붙인 행은 이 프로세스의 다음 질의에서 보인다 — 색인이 프로세스
국소이던 시절의 «형제의 쓰기가 영영 안 보인다»가 구조로 사라진다.

★**읽기는 언제나 포인터부터**: 질의·편입마다 현재 쌍을 다시 읽어, 다른 프로세스의
재구축이 갈아 끼운 쌍을 그 자리에서 연다. 옛 쌍을 매핑한 채인 질의는 그 질의를
마치고 다음 질의에서 새 쌍을 연다.

★**임베딩은 이 객체 밖이다**: 여기 오는 것은 조각과 벡터이고, 무엇을 어떻게
임베드했는지는 부르는 쪽(항목 층)의 앎이다. 그래서 이 객체는 HTTP도 캐시도 모른다.

★**차원은 첫 행이 정한다**: 장부의 메타가 그 수를 기억하고, 뒤에 다른 차원이 오면
크게 거절한다(:meth:`~lnsealedrecord.index_ledger.IndexLedger.adopt_dimension`).
세대 문자열이 갈리면 디렉터리가 갈리므로 정상 경로에서 이 거절은 안 난다 — 나면
배선이 세대를 안 바꾸고 모델만 갈아 끼운 것이다.

★**장부가 가리키는 행이 행렬 길이 밖이면 그 행을 버리고 재구축을 예약한다**:
조용히 0점으로 두면 «왜 이 항목만 안 나오나»가 어디에서도 안 나온다.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from functools import wraps
from pathlib import Path
from typing import (
    AbstractSet,
    Callable,
    Concatenate,
    Dict,
    List,
    Optional,
    ParamSpec,
    Sequence,
    Set,
    Tuple,
    TypeVar,
)

import numpy as np
import numpy.typing as npt

from lnsealedrecord.document_chunk import DocumentChunk
from lnsealedrecord.index_access import IndexAccess, is_index_corruption
from lnsealedrecord.index_compaction import IndexCompaction
from lnsealedrecord.index_layout import IndexLayout
from lnsealedrecord.index_ledger import (
    NO_EPOCH,
    IndexLedger,
    LedgerRow,
)
from lnsealedrecord.region_match import RegionMatch
from lnsealedrecord.result_breadth import ResultBreadth
from lnsealedrecord.routing_epoch import RoutingEpoch
from lnsealedrecord.routing_policy import RoutingPolicy
from lnsealedrecord.vector_matrix import (
    RESIDENT_ROW_BLOCK,
    VectorMatrix,
    unit_rows,
    unit_vector,
)

logger = logging.getLogger(__name__)

# 포착 시각의 자리 — 0.3에서 시각의 진실은 판 열이고 스코프의 기간 축은 모집단이
# 이미 건다(항목 층 도크의 «시각을 색인에 싣지 않는다»). 색인이 시각의 사본을 들면
# 그 사본이 낡으므로 상수임이 계약이다.
_NO_CAPTURE_TIME = 0.0


# 살아 있는 행 수를 한 번에 물어보는 버킷 수 — 예산이 부르는 버킷 수(제품 규모에서
# 수십)보다 넉넉해 대개 계수 질의 한 번으로 끝나고, 그보다 크게 잡으면 열지도 않을
# 버킷을 세는 값이 늘어난다.
_COUNT_BLOCK = 64

_P = ParamSpec("_P")
_T = TypeVar("_T")


def _guarded(
    operation: Callable[Concatenate["DiskRegionIndex", _P], _T],
) -> Callable[Concatenate["DiskRegionIndex", _P], _T]:
    """Keep selection, use, recovery and publication in one lock."""
    @wraps(operation)
    def call(self: "DiskRegionIndex", /, *args: _P.args, **kwargs: _P.kwargs) -> _T:
        with self._access.hold():
            if self._closed:
                raise RuntimeError("disk index has been closed")
            try:
                return operation(self, *args, **kwargs)
            except sqlite3.DatabaseError as failure:
                if not is_index_corruption(failure):
                    raise
                self._recover(failure)
                # Index mutations are idempotent. One retry only; a second
                # failure remains visible and cannot create an endless reset.
                return operation(self, *args, **kwargs)
    return call


class DiskRegionIndex:
    """디스크 색인 한 벌 — 편입·철거·질의·학습·재구축."""

    def __init__(
        self, layout: IndexLayout, policy: RoutingPolicy
    ) -> None:
        self._layout = layout
        self._policy = policy
        self._access = IndexAccess(layout.directory())
        # 열린 쌍(장부·행렬)과 판 캐시의 락 — 이 객체가 **소유**한다(밖으로 새지
        # 않음). 임계구역은 최소다: sqlite·행렬 I/O는 락 밖에서 돈다.
        self._lock = threading.Lock()
        self._pair: int = -1
        self._ledger: Optional[IndexLedger] = None
        self._matrix: Optional[VectorMatrix] = None
        self._epoch: Optional[RoutingEpoch] = None
        self._rebuild_wanted = False
        self._closed = False
        layout.prepare()

    # ------------------------------------------------------------------ 편입

    @_guarded
    def admit(
        self,
        item_no: int,
        chunks: Sequence[DocumentChunk],
        vectors: Sequence[Sequence[float]],
    ) -> int:
        """그 번호의 조각 벡터를 통째로 갈아 끼우고 **앉은 조각 수**를 준다.

        빈 조각 묶음은 그 항목의 행을 끄는 것으로 끝난다(0을 준다) — 내용이
        사라진 항목이 옛 조각으로 계속 검색되지 않게.

        덧붙임과 장부 눕히기는 **한 즉시 쓰기 트랜잭션**이다: 행렬 파일의 현재
        길이에서 첫 행 번호를 읽는 자리가 그 잠금 뒤에 있어야 두 프로세스가 같은
        번호를 읽지 않는다.
        """
        if len(chunks) != len(vectors):
            raise ValueError(
                f"{len(chunks)} chunks against {len(vectors)} vectors; "
                "they must line up position by position"
            )
        ledger = self._ledger_now()
        if not chunks:
            self._retire_in(ledger, item_no)
            return 0
        dimension = len(vectors[0])
        rows = unit_rows(vectors, dimension)
        pieces = [
            (chunk.region(), chunk.content_hash()) for chunk in chunks
        ]
        with ledger.writing() as connection:
            ledger.adopt_dimension(connection, dimension)
            matrix = self._matrix_for(dimension)
            first_row = matrix.append_units(rows)
            ledger.retire(connection, item_no)
            ledger.admit(
                connection,
                item_no,
                first_row,
                pieces,
                self._buckets_for(ledger, rows),
            )
        return len(chunks)

    @_guarded
    def retract(self, item_no: int) -> None:
        """그 번호의 행을 전부 끈다 — 모르는 번호에는 조용한 no-op이다."""
        self._retire_in(self._ledger_now(), item_no)

    # ------------------------------------------------------------------ 질의

    @_guarded
    def search(
        self,
        query_vector: Sequence[float],
        breadth: ResultBreadth,
        allowed: Optional[AbstractSet[int]] = None,
    ) -> List[RegionMatch]:
        """**항목**을 그 최고 조각으로 — 폭이 정한 만큼, 점수 내림차순.

        판이 있으면 질의 벡터를 중심 전량과 재어 가까운 순으로 버킷을 세우고,
        **후보 예산이 찰 때까지** 그 순서로 열어 살아 있는 행만 본다(고정된 P는 없다). 판이 없거나 아직 안 섰으면 살아 있는 행 **전량**을 재며,
        이 경로가 정확 계산의 기준이다.

        *allowed* 는 **prefilter**된 모집단이다 — 뽑은 행을 그 집합으로 거른 뒤
        코사인을 재므로 스코프 밖 히트가 문턱 통과 수를 부풀리지 않는다.

        문턱을 못 넘고 최소 보장으로 실린 줄은 빠지지 않고 라벨을 달고 나간다.
        """
        ledger, matrix = self._current()
        if matrix is None:
            return []
        query = unit_vector(query_vector)
        rows = self._candidates(ledger, matrix, query, allowed)
        if not rows:
            return []
        numbers = np.fromiter(
            (row.row_no for row in rows), dtype=np.int64, count=len(rows)
        )
        scores = matrix.gather(numbers) @ query
        return _folded(rows, scores, breadth)

    # ------------------------------------------------------------------ 경계

    @_guarded
    def covered(self) -> int:
        """색인에 든 항목 수 — 경계의 눈금은 장부에서 계산된다."""
        return self._ledger_now().live_item_count()

    @_guarded
    def max_covered_item(self) -> int:
        """살아 있는 최대 항목 번호(빈 색인이면 0)."""
        ledger = self._ledger_now()
        return 0 if ledger.recovery()[1] else ledger.max_live_item()

    @_guarded
    def covers(self, item_no: int) -> bool:
        """그 번호가 지금 색인에 있나."""
        return self._ledger_now().covers(item_no)

    @_guarded
    def live_items(self) -> Set[int]:
        """살아 있는 항목 번호들 — 화해가 대조하는 집합."""
        return self._ledger_now().live_items()

    @_guarded
    def fingerprints(
        self, items: Optional[Sequence[int]] = None
    ) -> Dict[int, Tuple[str, ...]]:
        """항목 번호 → 조각 지문들(서수 순) — 화해가 «달라졌나»를 보는 자리.

        *items* 를 주면 그 번호들만 본다(따라잡기가 전체 장부를 안 훑게).
        """
        return self._ledger_now().fingerprints(items)

    # -------------------------------------------------------------- 유지보수

    @_guarded
    def wants_training(self) -> bool:
        """판을 (다시) 세울 때인가 — 조건은 정책이 안다."""
        ledger = self._ledger_now()
        _, live = ledger.row_totals()
        return self._policy.wants_training(
            ledger.epoch(), ledger.epoch_rows(), live
        )

    @_guarded
    def wants_rebuild(self) -> bool:
        """재구축할 때인가 — 죽은 행과 고아의 합이 문턱을 넘었나.

        질의가 «장부가 가리키는데 행렬에 없는 행»을 만나 예약해 둔 경우도 참이다
        (그 어긋남은 재구축만이 푼다).
        """
        with self._lock:
            if self._rebuild_wanted:
                return True
        ledger, matrix = self._current()
        if matrix is None:
            return False
        total, _ = ledger.row_totals()
        return self._policy.wants_rebuild(
            ledger.dead_rows(), self._orphans(ledger, matrix), total
        )

    def train(self) -> bool:
        """새 판을 세운다 — 세웠으면 참, 경합에 밀렸으면 거짓.

        중심 학습과 중심 파일 쓰기는 트랜잭션 **밖**이고, 판 번호 CAS·전 행의
        버킷 갈아 끼우기·중심 파일에 이름 주기가 한 트랜잭션 안이다. 두 프로세스
        가 동시에 세우려 하면 먼저 커밋한 쪽이 이기고, 진 쪽은 **이름 없는 제
        임시 파일**을 지우고 물러난다 — 이름을 미리 주면 진 쪽이 이긴 쪽의 파일을
        지운다(둘이 같은 판 번호를 노렸으므로 이름이 같다).
        """
        snapshot = self._training_snapshot()
        if snapshot is None:
            return False
        pair, started, count, sample = snapshot
        fresh = RoutingEpoch.trained(
            started + 1,
            sample,
            self._policy.centroid_count(count),
            self._policy.iterations(),
            self._policy.seed(),
        )
        staged = self._layout.staged_centroids_path()
        try:
            fresh.save(staged)
            return self._install_training(pair, started, count, fresh, staged)
        finally:
            staged.unlink(missing_ok=True)

    @_guarded
    def _training_snapshot(
        self,
    ) -> Optional[Tuple[int, int, int, npt.NDArray[np.float32]]]:
        ledger, matrix = self._current()
        if matrix is None:
            return None
        live = ledger.live_row_numbers()
        if not live:
            return None
        return (
            self._pair, ledger.epoch(), len(live),
            matrix.gather(self._training_sample(live)).copy(),
        )

    @_guarded
    def _install_training(
        self, pair: int, started: int, count: int,
        fresh: RoutingEpoch, staged: Path,
    ) -> bool:
        ledger, matrix = self._current()
        if pair != self._pair or matrix is None:
            logger.info("index training discarded — pair %d changed to %d", pair, self._pair)
            return False
        if not self._seat_epoch(ledger, matrix, fresh, started, count, staged):
            return False
        if started != NO_EPOCH:
            self._layout.discard_epoch(started)
        with self._lock:
            self._epoch = fresh
        logger.info(
            "routing epoch committed — epoch %d · %d centroids · %d "
            "live rows",
            fresh.number(),
            fresh.size(),
            count,
        )
        return True

    @_guarded
    def rebuild(self) -> bool:
        """재구축 한 번 — 돌았으면 참(열 행렬이 아직 없으면 거짓)."""
        ledger, matrix = self._current()
        if matrix is None:
            return False
        pair = self._pair
        fresh_pair = IndexCompaction(self._layout).compact(
            pair, ledger, matrix
        )
        with self._lock:
            self._rebuild_wanted = False
        self._current()
        return fresh_pair != pair

    # ------------------------------------------------------------------ 관측

    @_guarded
    def row_totals(self) -> Tuple[int, int]:
        """(전체 행 수, 살아 있는 행 수) — probe·로그의 눈금."""
        return self._ledger_now().row_totals()

    @_guarded
    def epoch_number(self) -> int:
        """지금 라우팅 판 번호(0이면 판이 없다 = 전수 경로)."""
        return self._ledger_now().epoch()

    def directory_text(self) -> str:
        """이 색인이 사는 자리 — 기동 로그가 싣는 한 문장의 재료."""
        return str(self._layout.directory())

    def close(self) -> None:
        """Wait for index operations, then permanently dispose all connections."""
        with self._access.hold(), self._lock:
            self._closed = True
            if self._ledger is not None:
                self._ledger.close_all()
            if self._matrix is not None:
                self._matrix.close()

    @_guarded
    def recovery_state(self) -> Tuple[int, bool]:
        """Shared reset identity survives compaction and process restarts."""
        return self._ledger_now().recovery()

    @_guarded
    def finish_recovery(self, expected: int) -> bool:
        """Only a complete replay of this reset may clear its pending marker."""
        ledger = self._ledger_now()
        token, pending = ledger.recovery()
        if token != expected:
            return False
        if pending:
            ledger.mark_recovery(token, False)
            logger.info("index recovery replay completed — token %d", token)
        return True

    # ------------------------------------------------------------------ 내부

    def _ledger_now(self) -> IndexLedger:
        return self._current()[0]

    def _current(self) -> Tuple[IndexLedger, Optional[VectorMatrix]]:
        """현재 쌍 — 포인터가 갈렸으면 장부 연결과 행렬 매핑을 다시 연다."""
        pair = self._layout.current_pair()
        with self._lock:
            if self._ledger is None or self._pair != pair:
                self._adopt(pair)
            if self._matrix is None:
                self._attach_matrix(pair)
            assert self._ledger is not None
            return self._ledger, self._matrix

    def _adopt(self, pair: int) -> None:
        """Open the selected pair; the operation boundary handles corruption."""
        if self._matrix is not None:
            self._matrix.close()
        if self._ledger is not None:
            # The complete operation holds IndexAccess: no SQL user can still
            # be using this object's previous ledger. Preserve the files.
            self._ledger.close_all()
        self._matrix = None
        self._ledger = None
        self._epoch = None
        self._pair = pair
        ledger = IndexLedger(
            self._layout.ledger_path(pair), self._layout.generation()
        )
        try:
            ledger.align()
        except BaseException:
            ledger.close()
            raise
        self._ledger = ledger

    def _recover(self, broken: sqlite3.DatabaseError) -> None:
        """Publish an empty, marked pair; retain all old files."""
        old = self._layout.current_pair()
        fresh = self._layout.unused_pair()
        logger.error(
            "index corruption — %s · pair %d -> %d · %s. "
            "Old files retained; canonical replay required; boundary is 0",
            self._layout.directory(), old, fresh, broken,
        )
        ledger = IndexLedger(self._layout.ledger_path(fresh), self._layout.generation())
        try:
            ledger.align()
            ledger.mark_recovery(fresh, True)
        finally:
            ledger.close()
        self._layout.point_at(fresh)
        self._rebuild_wanted = False
        self._adopt(fresh)

    def _attach_matrix(self, pair: int) -> None:
        """차원을 아는 순간 행렬을 연다(아직 한 행도 없으면 안 연다·락 안)."""
        assert self._ledger is not None
        dimension = self._ledger.dimension()
        if dimension is None:
            return
        self._matrix = VectorMatrix(
            self._layout.matrix_path(pair), dimension
        )

    def _matrix_for(self, dimension: int) -> VectorMatrix:
        """첫 편입이 차원을 정한 뒤의 행렬(이미 있으면 그것)."""
        with self._lock:
            if self._matrix is None:
                self._matrix = VectorMatrix(
                    self._layout.matrix_path(self._pair), dimension
                )
            return self._matrix

    def _retire_in(self, ledger: IndexLedger, item_no: int) -> None:
        with ledger.writing() as connection:
            ledger.retire(connection, item_no)

    def _buckets_for(
        self, ledger: IndexLedger, rows: npt.NDArray[np.float32]
    ) -> Optional[List[int]]:
        """현재 판이 있으면 각 행의 가장 가까운 중심 번호(없으면 ``None``)."""
        epoch = self._epoch_for(ledger)
        if epoch is None:
            return None
        return [int(one) for one in epoch.assign(rows)]

    def _epoch_for(self, ledger: IndexLedger) -> Optional[RoutingEpoch]:
        """장부가 가리키는 판 — 번호가 갈렸으면 파일에서 다시 읽는다."""
        number = ledger.epoch()
        if number == NO_EPOCH:
            return None
        with self._lock:
            cached = self._epoch
            if cached is not None and cached.number() == number:
                return cached
        dimension = ledger.dimension()
        if dimension is None:
            return None
        loaded = RoutingEpoch.load(
            self._layout.centroids_path(number), number, dimension
        )
        if loaded is None:
            return None
        with self._lock:
            self._epoch = loaded
        return loaded

    def _candidates(
        self,
        ledger: IndexLedger,
        matrix: VectorMatrix,
        query: npt.NDArray[np.float32],
        allowed: Optional[AbstractSet[int]],
    ) -> List[LedgerRow]:
        """이 질의가 점수를 낼 행들 — 라우팅·스코프·행렬 길이가 여기서 진다."""
        epoch = self._epoch_for(ledger)
        buckets = (
            None
            if epoch is None
            else self._budgeted_buckets(ledger, epoch, query)
        )
        rows = ledger.live_rows(buckets)
        if allowed is not None:
            rows = [row for row in rows if row.item_no in allowed]
        limit = matrix.row_count()
        usable = [row for row in rows if row.row_no < limit]
        if len(usable) != len(rows):
            self._announce_missing_rows(len(rows) - len(usable), limit)
        logger.debug(
            "index query — buckets opened %s · %d rows scored (matrix "
            "%d rows)",
            "exhaustive" if buckets is None else len(buckets),
            len(usable),
            limit,
        )
        return usable

    def _budgeted_buckets(
        self,
        ledger: IndexLedger,
        epoch: RoutingEpoch,
        query: npt.NDArray[np.float32],
    ) -> List[int]:
        """가까운 순으로 **후보 예산이 찰 때까지** 연 버킷들.

        고정된 P가 없으므로 여는 수는 그때그때의 버킷 크기가 정한다. 열기 전에
        «몇 행인가»를 (버킷, 생존) 색인 위의 계수로 물어보고, 예산이 차면 멈춘다 —
        후보의 실제 수는 마지막 버킷이 통째로 들어와 예산을 조금 넘는다.

        ★**예산의 눈금은 판이 아는 살아 있는 행 수**다: 질의마다 장부 전량을 세면
        그 계수 한 번이 라우팅이 아끼려던 시간을 도로 먹는다(백만 행에서 계수는 연
        버킷을 세는 것의 스무 배가 넘는다). 그 수는 재학습 조건이 쥔 것과 같은
        메타 한 줄이라 프로세스 사이에서도 최신이고, 낡음의 상한은 재학습 비율이다.

        ★**빈 버킷은 안 연다**: 열어도 후보가 0이라 «연 버킷 수»만 부풀리고, 그
        수는 로그가 «얼마나 좁혔나»를 말하는 눈금이다.
        """
        budget = self._policy.candidate_budget(ledger.epoch_rows())
        ranked = [int(one) for one in epoch.ranked(query)]
        opened: List[int] = []
        gathered = 0
        for start in range(0, len(ranked), _COUNT_BLOCK):
            asked = ranked[start:start + _COUNT_BLOCK]
            counts = ledger.live_counts(asked)
            for bucket in asked:
                size = counts.get(bucket, 0)
                if size <= 0:
                    continue
                opened.append(bucket)
                gathered += size
                if gathered >= budget:
                    break
            if gathered >= budget:
                break
        logger.debug(
            "candidate budget — epoch %d · budget %d rows · %d buckets "
            "opened (%d centroids) · %d candidate rows",
            epoch.number(),
            budget,
            len(opened),
            epoch.size(),
            gathered,
        )
        return opened

    def _announce_missing_rows(self, dropped: int, limit: int) -> None:
        """장부가 가리키는데 행렬에 없다 — 크게 말하고 재구축을 예약한다."""
        with self._lock:
            self._rebuild_wanted = True
        logger.error(
            "%d rows the ledger points at are past the matrix length "
            "(%d rows) — dropped for this query and a rebuild is queued. "
            "Either the matrix was truncated or the ledger of another pair "
            "was opened",
            dropped,
            limit,
        )

    def _orphans(
        self, ledger: IndexLedger, matrix: VectorMatrix
    ) -> int:
        """고아 = 행렬 길이 − (장부 최대 행 번호 + 1)."""
        return max(0, matrix.row_count() - (ledger.max_row_no() + 1))

    def _training_sample(
        self, live: Sequence[int]
    ) -> npt.NDArray[np.int64]:
        """학습 표본의 행 번호들 — 상한을 넘으면 결정적으로 골라낸다."""
        numbers = np.fromiter(live, dtype=np.int64, count=len(live))
        cap = self._policy.sample_cap()
        if len(numbers) <= cap:
            return numbers
        rng = np.random.default_rng(self._policy.seed())
        return np.sort(rng.choice(numbers, cap, replace=False))

    def _seat_epoch(
        self,
        ledger: IndexLedger,
        matrix: VectorMatrix,
        fresh: RoutingEpoch,
        started: int,
        live_rows: int,
        staged: Path,
    ) -> bool:
        """판 번호 CAS + 전 행 버킷 + 중심 파일 이름 — 한 트랜잭션(진 쪽 거짓)."""
        numbers = np.fromiter(
            ledger.live_row_numbers(), dtype=np.int64
        )
        won = False
        with ledger.writing() as connection:
            won = ledger.claim_epoch(
                connection, started, fresh.number(), live_rows
            )
            if won:
                for start in range(0, len(numbers), RESIDENT_ROW_BLOCK):
                    block = numbers[start:start + RESIDENT_ROW_BLOCK]
                    labels = fresh.assign(matrix.gather(block))
                    ledger.assign_buckets(
                        connection,
                        [
                            (int(row_no), int(bucket))
                            for row_no, bucket in zip(block, labels)
                        ],
                    )
                self._layout.install_centroids(staged, fresh.number())
        return won


def _folded(
    rows: Sequence[LedgerRow],
    scores: npt.NDArray[np.float32],
    breadth: ResultBreadth,
) -> List[RegionMatch]:
    """한 항목의 조각들을 **한 줄로** 접는다 — 순위=최고 조각, 내용=그 조각.

    ★**문턱은 여기서 안 진다**: 미달을 먼저 버리면 폭의 최소 보장이 줄 것이 남지
    않는다(싸려다 도달을 잃는다). 접기는 전부 하고, 고르는 것은 폭이 한 번에 한다.

    ★**접기는 자르기 前**이다 — 뒤에 접으면 한 항목의 조각들이 자리를 먹은 뒤라
    남는 항목이 상한보다 적어진다(over-fetch 없이 정확).
    """
    best: Dict[int, float] = {}
    winner: Dict[int, LedgerRow] = {}
    for row, score in zip(rows, scores):
        value = float(score)
        if row.item_no in best and best[row.item_no] >= value:
            continue
        best[row.item_no] = value
        winner[row.item_no] = row
    ranked = sorted(best.items(), key=lambda one: one[1], reverse=True)
    return [
        RegionMatch(
            str(item_no),
            winner[item_no].region,
            winner[item_no].content_hash,
            _NO_CAPTURE_TIME,
            score,
            False,
            not breadth.clears(score),
        )
        for item_no, score in breadth.selected(
            [(one, one[1]) for one in ranked]
        )
    ]
