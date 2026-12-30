"""embedding_codec — 임베딩 캐시 파일의 한 자리: 내용 주소, 벡터의 float16 꼴, 세대 표, 연결.

캐시 파일(:class:`~lncontext.search.embedding_memo.EmbeddingMemo`)을 읽고 쓰는 규칙이 여기 한 자리에 산다.

- 내용 주소는 임베드한 텍스트의 sha256 원시 32바이트다(:func:`embed_text_digest`).
- 벡터는 성분마다 float16(:func:`pack_vector`·:func:`unpack_vector`)이고, 꺼낸 값의 길이가 차원과 다르면
  쓰지 않는다(:func:`vector_fits`).
- 세대는 ``cache_meta`` 표의 한 행이다. 세대가 다르면 캐시는 통째로 접히고, 그 사실을 크게 말한다
  (:func:`stored_generation`·:func:`record_generation`·:func:`announce_generation`).
- 연결은 호출마다 새로 연다(:func:`open_cache_connection`): WAL, 동시 쓰기 대기, 소유 파일 경계.

이 모듈은 표준 라이브러리와 저장소의 소유 경계(:mod:`lncontext.store.external_store_marker`)만 부른다.
"""

from __future__ import annotations

import hashlib
import logging
import sqlite3
import struct
from pathlib import Path
from typing import Iterable, List, Optional, Sequence

from lncontext.store.external_store_marker import refuse_external_store

logger = logging.getLogger(__name__)

# 성분 하나의 저장 형식 = float16 (파일 절반·코사인 오차 1.1e-05).
COMPONENT = "e"
COMPONENT_BYTES = 2


GENERATION_NAME = "generation"
CACHE_META_INSTALL = (
    "CREATE TABLE IF NOT EXISTS cache_meta (name TEXT PRIMARY KEY, value TEXT NOT NULL)"
)


def embed_text_digest(text: str) -> bytes:
    """내용 주소 = 임베드한 텍스트의 sha256 원시 32바이트."""
    return hashlib.sha256(text.encode("utf-8")).digest()


def pack_vector(vector: Sequence[float]) -> bytes:
    """벡터를 성분마다 float16으로 이어 붙인 바이트."""
    return struct.pack(f"<{len(vector)}{COMPONENT}", *vector)


def unpack_vector(blob: bytes) -> List[float]:
    """길이가 차원을 말한다 — 부르기 전에 :func:`vector_fits` 로 모양을 확인한다."""
    return list(struct.unpack(f"<{len(blob) // COMPONENT_BYTES}{COMPONENT}", blob))


def vector_fits(blob: bytes, dimension: int) -> bool:
    """*blob* 이 *dimension* 차원의 float16 벡터 길이인가."""
    return len(blob) == dimension * COMPONENT_BYTES


def open_cache_connection(path: str, statements: Iterable[str]) -> sqlite3.Connection:
    """캐시 파일의 새 연결 — WAL로 열고 *statements* (멱등 DDL)를 매번 친다.

    캐시 파일은 언제 지워져도 되는 물건이라 돌던 중에 사라질 수 있고, 그때 다음 호출이 스스로 다시 세운다.
    캐시도 저장소 옆의 소유 파일이므로 관리 대상 저장소의 경계를 같이 진다.
    """
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    refuse_external_store(path)
    # 캐시는 저장소 옆 소유 파일이라 저장소를 소유한 프로세스만 쓴다 — 잠금을 기다리지 않는다.
    connection = sqlite3.connect(path, timeout=0.0)
    try:
        connection.execute("PRAGMA busy_timeout = 0")
        connection.execute("PRAGMA journal_mode = WAL")
        for statement in statements:
            connection.execute(statement)
    except Exception:
        connection.close()
        raise
    return connection


def stored_generation(connection: sqlite3.Connection) -> Optional[str]:
    """파일에 적힌 세대 — 없으면 None(새 파일)."""
    row = connection.execute(
        "SELECT value FROM cache_meta WHERE name = ?", (GENERATION_NAME,)
    ).fetchone()
    return str(row[0]) if row else None


def record_generation(connection: sqlite3.Connection, generation: str) -> None:
    """세대 행을 *generation* 으로 적는다(커밋은 부르는 쪽)."""
    connection.execute(
        "INSERT OR REPLACE INTO cache_meta (name, value) VALUES (?, ?)",
        (GENERATION_NAME, generation),
    )


def announce_generation(path: str, stored: Optional[str], generation: str) -> None:
    """새 파일이면 info, 세대가 갈려 통째로 접으면 warning — 조용히 접지 않는다."""
    if stored is None:
        logger.info("embed cache created (generation=%s path=%s)", generation, path)
        return
    logger.warning(
        "embed cache generation mismatch — discarding all of it (old=%s new=%s path=%s)",
        stored, generation, path,
    )


def announce_mismatch(dropped: int, dimension: int) -> None:
    """모양이 다른 행을 버렸으면 크게 말한다 — 그 텍스트는 다시 임베드된다."""
    if not dropped:
        return
    logger.warning(
        "embed cache: ignoring %d rows of a different shape (expected %dd) — a process on another model writes "
        "the same file. That text is embedded again",
        dropped, dimension,
    )


__all__ = [
    "CACHE_META_INSTALL",
    "COMPONENT_BYTES",
    "announce_generation",
    "announce_mismatch",
    "embed_text_digest",
    "open_cache_connection",
    "pack_vector",
    "record_generation",
    "stored_generation",
    "unpack_vector",
    "vector_fits",
]
