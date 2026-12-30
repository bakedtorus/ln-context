"""sqlite 데이터베이스 열기 — WAL·co-location 연결.

서버의 원본 저장이 사는 sqlite 파일을 WAL 모드로 연다. birth 카운터
(``meta`` 행)와 뒤에 올 원본(다룬 path·situated raw)이 *이 하나의 연결*을
공유해 한 ACID atomicity에 든다(co-locate). 잠정·교체 여지
 — 문제 시 어댑터 뒤에서 교체한다.

sqlite는 명시적 영속 seam이라 원시 Connection·SQL이 이 경계 안에만 산다(코딩표준
예외: 호스트/외부 in-out seam).

★**저장소는 한 프로세스가 소유한다**: 다른
프로세스는 저장소 옆 ``store.lock`` 에서 거절되고(:mod:`~lncontext.store.store_ownership`),
소유 프로세스 안의 쓰기는 라이터 한 채널을 지난다. 그래서 이 연결은 파일 잠금을
**기다리지 않는다** — ``timeout=0`` · ``busy_timeout=0`` 이고, 잠금 충돌은 대기로 삼킬
정상이 아니라 단일 소유 불변식이 깨진 사고라 그 자리에서 ``OperationalError`` 로
올라간다(라이터가 되돌리고 크게 적는다). 옛 설계의 대기 시한·WAL 전환 재시도는
은퇴했다.
"""

from __future__ import annotations

import logging
import sqlite3

from lncontext.store.external_store_marker import refuse_external_store

logger = logging.getLogger(__name__)

# 한 질의에 실을 번호의 수 — sqlite의 기본 인자 상한(999) 아래로 나눈다. 번호 목록을 IN 절로 묻는
# 자리들이 이 수 하나로 나눈다.
QUERY_ARGUMENT_CHUNK = 500

# 더 손댈 것이 없는 저널 모드 둘. ``memory`` 는 메모리 저장소가 스스로 서는 모드다 — 파일이 없으니 WAL로 바꿀 수도
# 없다(시험·검사기가 그 자리를 쓴다). 그 밖의 모드(``delete`` 등)는 전환 대상이다.
_SETTLED_MODES = ("wal", "memory")


def open_database(path: str) -> sqlite3.Connection:
    """*path*의 sqlite를 WAL로 연다(없으면 생성). 공유 연결 하나를 반환.

    ★**잠금을 기다리지 않는다**: ``timeout`` 과 ``PRAGMA busy_timeout`` 이 둘 다 0이다. 저장소는 한
    프로세스가 소유하므로(``store.lock``) 다른 연결이 쓰기 잠금을 쥔 것은 정상 경합이 아니라 단일 소유가 깨진
    사고다 — 기다려 감추지 않고 그 자리에서 ``OperationalError`` 로 올린다.

    ★**호스트 워커 사이의 인계는 허용한다**: hermes 게이트웨이는 저장소별
    조립을 캐시한 뒤 도구 호출을 서로 다른 워커 스레드에서 처리한다. 그래서
    읽기 연결은 태어난 스레드와 다른 스레드에서도 쓰일 수 있어야 한다. 다만
    ``check_same_thread=False`` 는 동시 접근을 안전하게 만들어 주는 락이 아니다
    — 같은 연결을 쓰는 표면 호출의 직렬화는
    :class:`~lncontextservice.surface.mcp_server.McpServer` 한 자리가 진다. 라이터 연결은
    기존대로 :class:`~lncontext.store.durable_writer.DurableWriter` 전용 스레드만
    만진다.
    """
    # 중앙 개방 경계 — 다른 서버가 소유한다고 적힌 저장소는 열지 않고 사유와 조치를 말하며 거절한다.
    refuse_external_store(path)
    connection = sqlite3.connect(
        path,
        timeout=0.0,
        check_same_thread=False,
    )
    try:
        connection.execute("PRAGMA busy_timeout = 0")
        _ensure_wal(connection, path)
    except BaseException:
        connection.close()
        raise
    return connection


def _ensure_wal(connection: sqlite3.Connection, path: str) -> None:
    """저널 모드를 WAL로 — 이미 WAL(또는 메모리)이면 건드리지 않고, 아니면 **한 번** 바꾼다.

    전환이 실패하면(다른 연결이 저장소를 쥐고 있다) 기다리거나 다시 해 보지 않고 그대로 올린다 — 단일 소유 아래에서는
    그 연결이 있을 자리가 없고, WAL이 아니면 읽기가 쓰기를 막아 이 저장소의 전제가 통째로 무너진다.
    """
    if _journal_mode(connection) in _SETTLED_MODES:
        return
    try:
        connection.execute("PRAGMA journal_mode = WAL")
    except sqlite3.OperationalError as refused:
        logger.error("the journal mode of store %r could not be set to WAL — another connection holds the store "
                     "(single ownership is broken): %s", path, refused)
        raise
    if _journal_mode(connection) not in _SETTLED_MODES:
        raise sqlite3.OperationalError(
            f"could not set the journal mode to WAL (store {path!r}). Without WAL a read blocks a write.")


def _journal_mode(connection: sqlite3.Connection) -> str:
    """지금 저널 모드 — 조회는 전환이 아니라 잠금을 요구하지 않는다."""
    row = connection.execute("PRAGMA journal_mode").fetchone()
    return "" if row is None else str(row[0]).lower()


__all__ = ["QUERY_ARGUMENT_CHUNK", "open_database"]
