"""IndexLedger — 행 장부와 버킷 칸.

색인 디렉터리의 제 sqlite 파일에 사는 장부다. 행마다 항목 번호, 조각 서수와 구간
표식, 내용 지문, 생존 여부, 버킷 번호를 싣는다.

★**저장소 밖의 재계산 가능한 파일이다**: 저장소 안의 파생 표가 아니라 임베딩
캐시와 같은 자리에 사는 파일이고, **백업의 범위 밖**이라는 규칙도 그대로 받는다.
지워도 화해가 처음부터 다시 채운다.

★**즉시 쓰기 트랜잭션이 덧붙임을 직렬화한다**(:meth:`writing`): 행렬 파일의 현재
길이에서 첫 행 번호를 읽는 자리가 이 트랜잭션 안이라, 두 프로세스가 동시에
편입해도 행 번호가 겹치지 않는다. 저장소 트랜잭션과는 **한 트랜잭션이 아니므로**
폼이 되돌아가거나 그 사이에 죽으면 장부와 검색 가능 현행이 어긋날 수 있는데, 그
어긋남은 기동 화해가 거둔다.

★**연결은 스레드마다 하나**(sqlite thread-affine): 읽기 스레드·라이터 스레드·
배경 유지보수 스레드가 같은 파일을 동시에 문다. WAL이라 읽기는 쓰기를 기다리지
않고, 쓰기끼리는 즉시 쓰기 트랜잭션이 줄을 세운다.

★**끝난 스레드의 연결은 거둔다**: 스레드마다 요청을 받는 서버는 요청마다 새 스레드를
띄우고 그 스레드는 :meth:`IndexLedger.close` 없이 끝난다. 그래서 새 연결을 열 때마다
연결 목록에서 «주인 스레드가 이미 끝난» 연결을 닫는다 — 열린 연결 수는 살아 있는
스레드 수에 묶이고, 파일 기술자가 요청 수만큼 자라지 않는다. 산 스레드의 연결은
건드리지 않으므로 «스레드마다 하나»의 동시성(WAL 읽기 병행·쓰기 트랜잭션 안의 같은
스레드 읽기)은 그대로다.

손상은 SQLite 오류 코드로 식별한다. 세대·차원 불일치는 IndexLedgerBroken으로
거절하며 손상으로 취급하지 않는다.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import (
    Dict,
    Iterator,
    List,
    Optional,
    Sequence,
    Set,
    Tuple,
)

from lnportableio.sqlite_read_only import ReadOnlyOpening, open_read_only

logger = logging.getLogger(__name__)

# 쓰기 잠금을 기다리는 시한(초). 재학습·재구축이 즉시 쓰기 트랜잭션 하나를
# 길게 쥐고, 그 동안 편입은 **기다리는 것이 설계**다 — 튕기면 등록
# op이 색인 유지보수 때문에 실패하게 된다.
BUSY_WAIT_SECONDS = 60.0

# 판이 아직 없음 = 판 번호 0. 첫 판은 1이다(번호가 0이면 «없음»과 «첫 판»이 한
# 얼굴이 되어 CAS가 못 선다).
NO_EPOCH = 0

_META_GENERATION = "generation"
_META_DIMENSION = "dimension"
_META_EPOCH = "epoch"
_META_EPOCH_ROWS = "epoch_rows"
_META_DEAD_ROWS = "dead_rows"
_META_RECOVERY = "recovery"
_META_RECOVERY_PENDING = "recovery_pending"

_INSTALL = (
    "CREATE TABLE IF NOT EXISTS index_row ("
    "row_no INTEGER PRIMARY KEY, item_no INTEGER NOT NULL, "
    "ordinal INTEGER NOT NULL, region TEXT NOT NULL, "
    "content_hash TEXT NOT NULL, live INTEGER NOT NULL, "
    "bucket INTEGER)",
    "CREATE INDEX IF NOT EXISTS index_row_item ON index_row(item_no)",
    "CREATE INDEX IF NOT EXISTS index_row_bucket "
    "ON index_row(bucket, live)",
    "CREATE TABLE IF NOT EXISTS index_meta ("
    "name TEXT PRIMARY KEY, value TEXT NOT NULL)",
)

# 한 SQL문에 묶을 최대 버킷 수(sqlite 변수 상한보다 넉넉히 아래).
_BUCKET_CHUNK = 512


class IndexLedgerBroken(RuntimeError):
    """Ledger configuration mismatch — refuse without replacing any files."""


class LedgerRow:
    """장부 한 줄이 읽기에 내주는 사실 — 행 번호와 그 행이 가리키는 자리."""

    __slots__ = ("row_no", "item_no", "region", "content_hash")

    def __init__(
        self, row_no: int, item_no: int, region: str, content_hash: str
    ) -> None:
        self.row_no = row_no
        self.item_no = item_no
        self.region = region
        self.content_hash = content_hash


class IndexLedger:
    """한 쌍의 장부 — 행 표 하나와 메타 표 하나."""

    def __init__(self, path: Path, generation: str, *, read_only: bool = False) -> None:
        self._path = Path(path)
        self._generation = generation
        # Another project's ledger is opened read-only: mode=ro, no directory, schema or WAL pragma, and
        # no write transaction — :meth:`check_generation` stands in for :meth:`align`.
        self._read_only = read_only
        # How the read-only ledger was opened — the snapshot verdict reads it after the search.
        self._opening: Optional[ReadOnlyOpening] = None
        # Each read-only connection's opening, let go with that connection (Windows shared bytes).
        self._openings: Dict[sqlite3.Connection, ReadOnlyOpening] = {}
        self._local = threading.local()
        # 연결 → 그 연결을 연 스레드. 주인이 끝난 연결은 다음 개방이 거둔다.
        self._connections: Dict[sqlite3.Connection, threading.Thread] = {}
        self._connections_lock = threading.RLock()
        self._disposed = False

    # ------------------------------------------------------------------ 수명

    def align(self) -> None:
        """스키마를 세우고 세대를 맞춘다 — 어긋나면 크게 올린다.

        디렉터리가 이미 세대 지문으로 갈려 있으므로, 여기서 세대가 다르다는 것은
        «지문이 같은데 세대가 다른» 있을 수 없는 상태이거나 파일이 깨진 것이다.
        둘 다 조용히 쓸 자리가 아니다.
        """
        connection = self._connection()
        stored = self._meta(connection, _META_GENERATION)
        if stored is None:
            connection.execute("BEGIN IMMEDIATE")
            try:
                self._write_meta(
                    connection, _META_GENERATION, self._generation
                )
                connection.execute("COMMIT")
            except BaseException:
                connection.execute("ROLLBACK")
                raise
            logger.info(
                "index ledger created — %s (generation %r)",
                self._path,
                self._generation,
            )
            return
        if stored != self._generation:
            raise IndexLedgerBroken(
                f"index ledger generation differs — stored {stored!r} "
                f"!= current {self._generation!r} ({self._path}). Build "
                "this directory anew so reconciliation fills it from the "
                "start."
            )

    def changed_while_read(self) -> Optional[str]:
        """What moved under the read-only snapshot opening since it was made; None when it stands."""
        return None if self._opening is None else self._opening.changed()

    def check_generation(self) -> None:
        """The read-only counterpart of :meth:`align`: the ledger exists and holds this generation.

        Nothing is written. A ledger without a generation, or with another one, is :class:`IndexLedgerBroken`.
        """
        stored = self._meta(self._connection(), _META_GENERATION)
        if stored != self._generation:
            raise IndexLedgerBroken(
                f"index ledger generation differs — stored {stored!r} != asked {self._generation!r} ({self._path})")

    def close(self) -> None:
        """이 스레드의 연결을 반납한다(다른 스레드의 연결은 그 스레드의 몫)."""
        with self._connections_lock:
            connection = getattr(self._local, "connection", None)
            if connection is None:
                return
            connection.close()
            self._release_opening(connection)
            self._connections.pop(connection, None)
            self._local.connection = None
            logger.debug(
                "index ledger connection closed — %s (%d still open)",
                self._path.name,
                len(self._connections),
            )

    def close_all(self) -> None:
        """Final disposal under the owner's index access lock, after SQL users stop."""
        with self._connections_lock:
            self._disposed = True
            for connection in tuple(self._connections):
                connection.close()
                self._release_opening(connection)
                del self._connections[connection]
            self._local.connection = None

    def path(self) -> Path:
        """이 장부 파일의 자리."""
        return self._path

    # ------------------------------------------------------------ 쓰기 경계

    @contextmanager
    def writing(self) -> Iterator[sqlite3.Connection]:
        """즉시 쓰기 트랜잭션 하나 — 이 안에서만 장부가 바뀐다.

        ``BEGIN IMMEDIATE`` 는 첫 쓰기를 기다리지 않고 그 자리에서 쓰기 잠금을
        잡는다. 행렬 파일의 길이를 읽어 첫 행 번호를 정하는 일이 이 잠금 **뒤**에
        서야 두 프로세스가 같은 번호를 읽지 않는다(저장소의 번호 발급과 같은 결).
        """
        if self._read_only:
            raise PermissionError(f"index ledger {self._path} is opened read-only")
        connection = self._connection()
        connection.execute("BEGIN IMMEDIATE")
        try:
            yield connection
            connection.execute("COMMIT")
        except BaseException:
            if connection.in_transaction:
                connection.execute("ROLLBACK")
            raise

    def recovery(self) -> Tuple[int, bool]:
        """Reset identity and whether the canonical corpus still needs replay."""
        connection = self._connection()
        return (
            int(self._meta(connection, _META_RECOVERY) or 0),
            self._meta(connection, _META_RECOVERY_PENDING) == "1",
        )

    def mark_recovery(self, token: int, pending: bool) -> None:
        """Persist reset and progress together, copied during compaction."""
        with self.writing() as connection:
            self._write_meta(connection, _META_RECOVERY, str(token))
            self._write_meta(connection, _META_RECOVERY_PENDING, "1" if pending else "0")

    # ------------------------------------------------------------------ 메타

    def dimension(self) -> Optional[int]:
        """이 장부가 담은 벡터의 차원(아직 한 행도 없으면 ``None``)."""
        value = self._meta(self._connection(), _META_DIMENSION)
        return None if value is None else int(value)

    def adopt_dimension(
        self, connection: sqlite3.Connection, dimension: int
    ) -> None:
        """첫 행이 차원을 정한다 — 뒤에 다른 차원이 오면 크게 거절한다.

        임베더가 갈리면 세대 문자열이 갈려 디렉터리가 갈리지만, 세대 문자열을
        안 바꾸고 모델만 갈아 끼운 배선은 그 갈림을 못 만든다. 그때 조용히 섞이면
        코사인이 쓰레기가 되므로 여기서 멈춘다.
        """
        stored = self._meta(connection, _META_DIMENSION)
        if stored is None:
            self._write_meta(connection, _META_DIMENSION, str(dimension))
            logger.info(
                "index ledger dimension fixed — %d (%s)",
                dimension,
                self._path.name,
            )
            return
        if int(stored) != dimension:
            raise IndexLedgerBroken(
                f"index ledger dimension differs — stored {stored} != "
                f"embedder {dimension} ({self._path}). Check the wiring for "
                "a model swapped without changing the generation string."
            )

    def epoch(self) -> int:
        """지금 라우팅 판 번호(:data:`NO_EPOCH` 면 판이 없다)."""
        value = self._meta(self._connection(), _META_EPOCH)
        return NO_EPOCH if value is None else int(value)

    def epoch_rows(self) -> int:
        """그 판을 세울 때의 살아 있는 행 수 — 재학습 조건의 기준선."""
        value = self._meta(self._connection(), _META_EPOCH_ROWS)
        return 0 if value is None else int(value)

    def dead_rows(self) -> int:
        """마지막 재구축 이후 꺼진 행 수 — 재구축 조건의 재료."""
        value = self._meta(self._connection(), _META_DEAD_ROWS)
        return 0 if value is None else int(value)

    # ------------------------------------------------------------------ 편입

    def admit(
        self,
        connection: sqlite3.Connection,
        item_no: int,
        first_row: int,
        pieces: Sequence[Tuple[str, str]],
        buckets: Optional[Sequence[int]],
    ) -> None:
        """새 행들을 눕힌다 — *pieces* 는 (구간 표식, 내용 지문) 열.

        :meth:`writing` 안에서만 부른다. *buckets* 가 있으면 그 자리마다 현재
        판의 가장 가까운 중심 번호를 함께 적는다(판이 없으면 ``None``).
        """
        rows = [
            (
                first_row + ordinal,
                item_no,
                ordinal,
                region,
                content_hash,
                1,
                None if buckets is None else int(buckets[ordinal]),
            )
            for ordinal, (region, content_hash) in enumerate(pieces)
        ]
        connection.executemany(
            "INSERT INTO index_row "
            "(row_no, item_no, ordinal, region, content_hash, live, bucket) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            rows,
        )
        logger.debug(
            "ledger admission — node %d · %d rows (from number %d · "
            "buckets %s)",
            item_no,
            len(rows),
            first_row,
            "yes" if buckets is not None else "no",
        )

    def retire(
        self, connection: sqlite3.Connection, item_no: int
    ) -> int:
        """그 항목의 살아 있는 행을 전부 끄고 **끈 수**를 준다.

        :meth:`writing` 안에서만 부른다. 죽은 행 계수를 함께 올린다 — 재구축
        조건이 그 수를 읽는다.
        """
        cursor = connection.execute(
            "UPDATE index_row SET live = 0 WHERE item_no = ? AND live = 1",
            (item_no,),
        )
        killed = int(cursor.rowcount or 0)
        if killed:
            self._bump_dead(connection, killed)
            logger.debug(
                "ledger retirement — node %d · %d rows", item_no, killed
            )
        return killed

    # ------------------------------------------------------------------ 읽기

    def live_rows(
        self, buckets: Optional[Sequence[int]] = None
    ) -> List[LedgerRow]:
        """살아 있는 행들 — *buckets* 를 주면 그 버킷들만.

        ``None`` 은 «전수»다(판이 없거나 행 수가 문턱 아래인 경로). 그 경로가
        정확 계산의 기준이라 여기서 아무것도 안 거른다.
        """
        connection = self._connection()
        if buckets is None:
            return _rows_of(
                connection.execute(
                    "SELECT row_no, item_no, region, content_hash "
                    "FROM index_row WHERE live = 1 ORDER BY row_no"
                )
            )
        found: List[LedgerRow] = []
        picked = list(dict.fromkeys(int(one) for one in buckets))
        for start in range(0, len(picked), _BUCKET_CHUNK):
            chunk = picked[start:start + _BUCKET_CHUNK]
            marks = ",".join("?" * len(chunk))
            found.extend(
                _rows_of(
                    connection.execute(
                        "SELECT row_no, item_no, region, content_hash "
                        f"FROM index_row WHERE live = 1 AND bucket IN ({marks})"
                        " ORDER BY row_no",
                        chunk,
                    )
                )
            )
        return found

    def live_counts(self, buckets: Sequence[int]) -> Dict[int, int]:
        """그 버킷들의 **살아 있는 행 수** — 질의가 예산을 채워 가는 자리.

        후보 예산이 찰 때까지 버킷을 여는 경로는 «이 버킷에 몇 행이 있나»를 행을
        읽기 전에 알아야 한다. ``(bucket, live)`` 색인 위의 계수라 행 본문을 안
        읽고, 물어본 버킷만 센다 — 살아 있는 행 전량을 세면 그 계수 한 번이
        라우팅이 아끼려던 시간을 도로 먹는다.

        답에 없는 버킷은 «살아 있는 행이 0»이다(빈 칸을 0으로 지어내지 않고,
        부르는 쪽이 없음을 없음으로 읽는다).
        """
        connection = self._connection()
        found: Dict[int, int] = {}
        picked = list(dict.fromkeys(int(one) for one in buckets))
        for start in range(0, len(picked), _BUCKET_CHUNK):
            chunk = picked[start:start + _BUCKET_CHUNK]
            marks = ",".join("?" * len(chunk))
            for row in connection.execute(
                "SELECT bucket, COUNT(*) FROM index_row "
                f"WHERE live = 1 AND bucket IN ({marks}) GROUP BY bucket",
                chunk,
            ):
                found[int(row[0])] = int(row[1])
        return found

    def live_row_numbers(self) -> List[int]:
        """살아 있는 행 번호들(번호순) — 학습 표본·재구축이 읽는 자리."""
        return [
            int(row[0])
            for row in self._connection().execute(
                "SELECT row_no FROM index_row WHERE live = 1 ORDER BY row_no"
            )
        ]

    def live_items(self) -> Set[int]:
        """살아 있는 항목 번호들 — 화해의 대조 재료."""
        return {
            int(row[0])
            for row in self._connection().execute(
                "SELECT DISTINCT item_no FROM index_row WHERE live = 1"
            )
        }

    def live_item_count(self) -> int:
        """덮인 항목 수 — 경계의 눈금(«색인이 든 항목 수»)."""
        row = self._connection().execute(
            "SELECT COUNT(DISTINCT item_no) FROM index_row WHERE live = 1"
        ).fetchone()
        return int(row[0]) if row else 0

    def max_live_item(self) -> int:
        """살아 있는 최대 항목 번호(없으면 0) — 본 경계의 재료."""
        row = self._connection().execute(
            "SELECT MAX(item_no) FROM index_row WHERE live = 1"
        ).fetchone()
        return int(row[0]) if row and row[0] is not None else 0

    def covers(self, item_no: int) -> bool:
        """그 번호가 지금 색인에 있나."""
        row = self._connection().execute(
            "SELECT 1 FROM index_row WHERE item_no = ? AND live = 1 LIMIT 1",
            (item_no,),
        ).fetchone()
        return row is not None

    def fingerprints(
        self, items: Optional[Sequence[int]] = None
    ) -> Dict[int, Tuple[str, ...]]:
        """항목 번호 → 그 항목의 조각 지문들(서수 순) — 화해의 대조 재료.

        현행 본문을 같은 규칙으로 갈라 얻은 지문 열과 다르면 그 항목은 «없는
        것»으로 친다. *items* 를 주면 그 번호들만 본다 — 표면 진입마다
        도는 따라잡기가 전체 장부를 훑지 않게 하는 자리다(전량은 기동에 한 번).
        """
        found: Dict[int, List[str]] = {}
        for item_no, content_hash in self._fingerprint_rows(items):
            found.setdefault(int(item_no), []).append(str(content_hash))
        return {number: tuple(hashes) for number, hashes in found.items()}

    def _fingerprint_rows(
        self, items: Optional[Sequence[int]]
    ) -> List[Tuple[int, str]]:
        connection = self._connection()
        if items is None:
            return [
                (int(row[0]), str(row[1]))
                for row in connection.execute(
                    "SELECT item_no, content_hash FROM index_row "
                    "WHERE live = 1 ORDER BY item_no, ordinal"
                )
            ]
        picked = sorted({int(one) for one in items})
        rows: List[Tuple[int, str]] = []
        for start in range(0, len(picked), _BUCKET_CHUNK):
            chunk = picked[start:start + _BUCKET_CHUNK]
            marks = ",".join("?" * len(chunk))
            rows.extend(
                (int(row[0]), str(row[1]))
                for row in connection.execute(
                    "SELECT item_no, content_hash FROM index_row "
                    f"WHERE live = 1 AND item_no IN ({marks}) "
                    "ORDER BY item_no, ordinal",
                    chunk,
                )
            )
        return rows

    def max_row_no(self) -> int:
        """장부가 아는 최대 행 번호(없으면 -1) — 고아 계산의 재료."""
        row = self._connection().execute(
            "SELECT MAX(row_no) FROM index_row"
        ).fetchone()
        return int(row[0]) if row and row[0] is not None else -1

    def row_totals(self) -> Tuple[int, int]:
        """(전체 행 수, 살아 있는 행 수) — 재구축 조건의 재료."""
        row = self._connection().execute(
            "SELECT COUNT(*), SUM(live) FROM index_row"
        ).fetchone()
        total = int(row[0]) if row else 0
        live = int(row[1]) if row and row[1] is not None else 0
        return total, live

    # -------------------------------------------------------------- 라우팅 판

    def claim_epoch(
        self,
        connection: sqlite3.Connection,
        expected: int,
        epoch: int,
        live_rows: int,
    ) -> bool:
        """판 번호를 *expected* → *epoch* 로 올린다 — 이미 갈렸으면 거짓.

        :meth:`writing` 안에서만 부른다. 두 프로세스가 동시에 판을 세우려 하면
        먼저 커밋한 쪽이 번호를 올려 두므로, 뒤에 온 쪽은 여기서 거짓을 받고
        자기가 쓴 새 중심 파일을 지우고 물러난다.
        """
        stored = self._meta(connection, _META_EPOCH)
        current = NO_EPOCH if stored is None else int(stored)
        if current != expected:
            logger.info(
                "routing epoch contention — it was %d at the start and "
                "is %d now (another process built it first). This epoch "
                "stands down",
                expected,
                current,
            )
            return False
        self._write_meta(connection, _META_EPOCH, str(epoch))
        self._write_meta(connection, _META_EPOCH_ROWS, str(live_rows))
        return True

    def assign_buckets(
        self,
        connection: sqlite3.Connection,
        assignments: Sequence[Tuple[int, int]],
    ) -> None:
        """(행 번호, 버킷) 짝들을 갈아 끼운다 — :meth:`writing` 안에서만."""
        connection.executemany(
            "UPDATE index_row SET bucket = ? WHERE row_no = ?",
            [(int(bucket), int(row_no)) for row_no, bucket in assignments],
        )

    # ------------------------------------------------------------ 재구축 지원

    def absorb_meta_from(
        self, connection: sqlite3.Connection, source: "IndexLedger"
    ) -> None:
        """*source* 의 차원·판 번호·판 행 수를 이 장부로 옮긴다.

        재구축은 판을 다시 세우지 않고 버킷 칸을 그대로 옮기므로 판 번호도 함께
        간다. 죽은 행 계수는 **옮기지 않는다** — 재구축이 그 행들을 실제로
        걷어냈으므로 새 장부에서 0으로 시작하는 것이 참이다.
        """
        origin = source.reading()
        for name in (
            _META_DIMENSION, _META_EPOCH, _META_EPOCH_ROWS,
            _META_RECOVERY, _META_RECOVERY_PENDING,
        ):
            value = self._meta(origin, name)
            if value is not None:
                self._write_meta(connection, name, value)

    def reading(self) -> sqlite3.Connection:
        """이 스레드의 연결 — 형제 장부가 메타를 읽어 갈 때 여는 문."""
        return self._connection()

    def rows_in_order(self) -> List[Tuple[int, int, int, str, str, object]]:
        """살아 있는 행 전량을 행 번호 순으로 — 재구축이 옮겨 적는 재료."""
        return [
            (
                int(row[0]),
                int(row[1]),
                int(row[2]),
                str(row[3]),
                str(row[4]),
                row[5],
            )
            for row in self._connection().execute(
                "SELECT row_no, item_no, ordinal, region, content_hash, bucket"
                " FROM index_row WHERE live = 1 ORDER BY row_no"
            )
        ]

    def seat_rows(
        self,
        connection: sqlite3.Connection,
        rows: Sequence[Tuple[int, int, int, str, str, object]],
    ) -> None:
        """재구축이 새 행 번호로 눕히는 문 — :meth:`writing` 안에서만."""
        connection.executemany(
            "INSERT INTO index_row "
            "(row_no, item_no, ordinal, region, content_hash, live, bucket) "
            "VALUES (?, ?, ?, ?, ?, 1, ?)",
            [
                (fresh, item_no, ordinal, region, content_hash, bucket)
                for fresh, (
                    _,
                    item_no,
                    ordinal,
                    region,
                    content_hash,
                    bucket,
                ) in enumerate(rows)
            ],
        )

    # ------------------------------------------------------------------ 내부

    def _connection(self) -> sqlite3.Connection:
        """Thread-local use; the owner serializes SQL against final disposal."""
        with self._connections_lock:
            if self._disposed:
                raise RuntimeError("index ledger has been disposed")
            return self._open_connection()

    def _open_connection(self) -> sqlite3.Connection:
        opened: Optional[sqlite3.Connection] = getattr(
            self._local, "connection", None
        )
        if opened is not None:
            return opened
        self._reap_ended_threads()
        if self._read_only:
            return self._open_read_only()
        self._path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(
            str(self._path),
            timeout=BUSY_WAIT_SECONDS,
            isolation_level=None,
            check_same_thread=False,
        )
        try:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute(
                f"PRAGMA busy_timeout = {int(BUSY_WAIT_SECONDS * 1000)}"
            )
            connection.execute("PRAGMA synchronous = NORMAL")
            for statement in _INSTALL:
                connection.execute(statement)
        except BaseException:
            connection.close()
            raise
        self._local.connection = connection
        self._connections[connection] = threading.current_thread()
        logger.debug(
            "index ledger connected — %s (%d open)",
            self._path.name,
            len(self._connections),
        )
        return connection

    def _open_read_only(self) -> sqlite3.Connection:
        """A snapshot opening of an existing ledger — no file made beside it, no schema or pragma that writes.
        """
        connection, opening = open_read_only(self._path)
        connection.isolation_level = None
        try:
            connection.execute(f"PRAGMA busy_timeout = {int(BUSY_WAIT_SECONDS * 1000)}")
        except BaseException:
            connection.close()
            opening.release()
            raise
        self._opening = opening
        self._openings[connection] = opening
        self._local.connection = connection
        self._connections[connection] = threading.current_thread()
        logger.debug("index ledger connected read-only — %s", self._path)
        return connection

    def _reap_ended_threads(self) -> None:
        """주인 스레드가 끝난 연결을 닫는다 — 연결 목록의 락 안에서만.

        끝난 스레드는 그 연결을 다시 쓸 수 없고(``threading.local`` 칸도 함께
        사라졌다), ``check_same_thread=False`` 라 다른 스레드가 닫아도 된다. 끝나기
        전에 트랜잭션을 못 닫은 연결이면 닫기가 되돌림이 되어 쓰기 잠금을 푼다.
        """
        ended = [
            connection
            for connection, owner in self._connections.items()
            if not owner.is_alive()
        ]
        for connection in ended:
            owner = self._connections.pop(connection)
            connection.close()
            self._release_opening(connection)
            logger.debug(
                "index ledger connection reaped — %s · thread %s ended",
                self._path.name,
                owner.name,
            )

    def _release_opening(self, connection: sqlite3.Connection) -> None:
        """Let go of what a read-only connection's opening holds, after the connection is closed."""
        opening = self._openings.pop(connection, None)
        if opening is not None:
            opening.release()

    @staticmethod
    def _meta(
        connection: sqlite3.Connection, name: str
    ) -> Optional[str]:
        row = connection.execute(
            "SELECT value FROM index_meta WHERE name = ?", (name,)
        ).fetchone()
        return str(row[0]) if row else None

    @staticmethod
    def _write_meta(
        connection: sqlite3.Connection, name: str, value: str
    ) -> None:
        connection.execute(
            "INSERT OR REPLACE INTO index_meta (name, value) VALUES (?, ?)",
            (name, value),
        )

    def _bump_dead(
        self, connection: sqlite3.Connection, killed: int
    ) -> None:
        stored = self._meta(connection, _META_DEAD_ROWS)
        current = 0 if stored is None else int(stored)
        self._write_meta(
            connection, _META_DEAD_ROWS, str(current + killed)
        )


def _rows_of(cursor: sqlite3.Cursor) -> List[LedgerRow]:
    return [
        LedgerRow(int(row[0]), int(row[1]), str(row[2]), str(row[3]))
        for row in cursor
    ]
