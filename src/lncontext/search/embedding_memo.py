"""EmbeddingMemo — 한 세대짜리 내용-주소 임베딩 저장소.

``sha256(임베드 텍스트) → 벡터``의 **순수 메모이제이션**이다. 값 자체는 파티션
의미도 정체성도 안 나르지만, **파일이 놓이는 자리는 프로젝트 층**이다(설계
결정): *그 프로젝트의 데이터는 그
프로젝트 경로에*라는 분리정책이 이 파일에도 그대로 걸린다. 한 벌을
나누는 범위는 **같은 저장소의 워크트리 형제**까지다 — 합류로 서로의
진술을 한 색인에 넣으니 같은 텍스트를 임베드하기 때문이다.

★**키가 내용이면 «무효화»라는 사건이 없다**(설계): 텍스트가 바뀌면 그건
*다른 키*라 자연 미스이고 재임베딩된다. 찾아 지우는 과정이 없으니 그 과정이
빠져서 나는 조용한 오답도 없다. 항목 단위 GC도 없다 — 죽는 경로는 전수 둘
(모델 교체·임베드텍스트 형식 변경)뿐이고 **둘 다 전량**이라 :meth:`known`이
서기 전에 **세대**를 맞춰 통째로 접는다.

★**형식 = sqlite(WAL) + float16**(실측): 접근 패턴이 배치
point-lookup이라 B-tree가 정확히 그 일이고(실측 0.8 ms/배치 64), 통삭제가 항상
안전하며(파일 하나), 저장소에 이미 sqlite 어휘가 산다. float16 왕복의 코사인
오차는 실측 1.1e-05로 랭킹 간격보다 세 자리 아래다. 동시 쓰기는 이제 *프로젝트
층 한 벌*이라 6프로세스 규모가 아니지만 **없지는 않다**(같은 저장소 두 세션·
형제 워크트리) — WAL이 그 경합을 이미 답한다.

★**연결을 안 들고 산다**: 오래 사는 상태가 없으면 스레드 안전이 *구조적으로*
성립하고(배수 워커 ⊥ 질의 스레드), 프로세스 여럿이 WAL로 같은 파일을 나눠
쓴다. 대신 «열렸나」는 첫 사용에서 한 번 판정한다 — 그래서 조립(build)이
디스크를 안 탄다(임베드가 lazy인 것과 같은 결).

이것은 :class:`~lncontext.search.embedding_cache.EmbeddingCache` 의 평문 꼴이다 — 봉인 포트가 없는 배치의
캐시이고, 봉인 배치에서는 같은 파일 규칙(:mod:`~lncontext.search.embedding_codec`)으로 봉인 레코드 캐시가 선다.


상태는 private, 개념적 행동(known/learn)으로만 접근.
"""

from __future__ import annotations

import logging
import sqlite3
import threading
from typing import Dict, List, Optional, Sequence, Tuple

from lncontext.search.embedding_codec import (
    CACHE_META_INSTALL,
    announce_generation,
    announce_mismatch,
    embed_text_digest,
    open_cache_connection,
    pack_vector,
    record_generation,
    stored_generation,
    unpack_vector,
    vector_fits,
)

logger = logging.getLogger(__name__)

# 한 SQL문에 묶을 최대 키 수 (sqlite 변수 상한보다 넉넉히 아래).
QUERY_CHUNK = 256

# 캐시는 저장소 옆 소유 파일이라 저장소를 소유한 프로세스만 쓴다 — 연결은 잠금을 기다리지 않는다
# (:func:`~lncontext.search.embedding_codec.open_cache_connection`).

_INSTALL = (
    "CREATE TABLE IF NOT EXISTS embedding ("
    "k BLOB PRIMARY KEY, v BLOB NOT NULL)",
    CACHE_META_INSTALL,
)


class EmbeddingMemo:
    """내용-주소 임베딩 캐시 — 아는 것만 돌려주고, 새로 안 것만 적는다."""

    def __init__(
        self, path: str, generation: str, dimension: int
    ) -> None:
        """*path*의 캐시를 *generation* 세대로 쓴다(여는 것은 첫 사용에서).

        *generation* = (모델 id, 임베드텍스트 형식 버전)을 이어 붙인 문자열.
        조립하는 자리가 만든다 — 두 조각이 사는 층이 달라 그 둘을 다 아는
        것은 배선뿐이다([[composition_root]]).

        *dimension*은 **꺼낸 벡터의 모양을 검사**하는 데 쓴다: 파일이 공유
        자원이라 옛 코드가 도는 프로세스(훅 ⊥ 서버 코드 skew는 이 저장소의
        상수다)가 다른 모델의 벡터를 같은 파일에 쓸 수 있다. 모양이 다르면
        조용히 섞이는 대신 **무시하고 크게 말한다**.
        """
        self._path = path
        self._generation = generation
        self._dimension = dimension
        self._lock = threading.Lock()
        self._ready: Optional[bool] = None

    def known(self, texts: Sequence[str]) -> Dict[str, List[float]]:
        """*texts* 중 **캐시가 아는 것만** 텍스트→벡터로 (모르면 빠진다).

        캐시가 못 서 있으면 빈 map — 즉 전부 미스다. 캐시는 원본이 아니므로
        (설계) 미스는 결손이 아니라 *재계산*이고, 부르는 쪽이 그 길을 안다.
        """
        if not texts or not self._usable():
            return {}
        digests = {embed_text_digest(text): text for text in texts}
        try:
            return self._select(digests)
        except Exception:
            self._disable("embed cache lookup failed")
            return {}

    def learn(self, pairs: Sequence[Tuple[str, List[float]]]) -> None:
        """새로 계산된 (텍스트, 벡터)를 적어 둔다 — 멱등(같은 키는 무시).

        쓰기 실패는 임베딩을 막지 않는다(loud 후 계속): 이번 프로세스가
        느려질 뿐 답은 이미 손에 있다.
        """
        if not pairs or not self._usable():
            return
        try:
            self._insert(pairs)
        except Exception:
            self._disable("embed cache write failed")

    # ── 내부 ────────────────────────────────────────────────────────────
    def _usable(self) -> bool:
        with self._lock:
            if self._ready is None:
                self._ready = self._open()
            return self._ready

    def _open(self) -> bool:
        """첫 사용에서 **세대를 맞춘다** — 못 하면 loud 후 False.

        False여도 임베딩은 돈다(캐시 없이). 여기서 예외를 올리면 *캐시가
        리콜을 죽이는* 거꾸로 된 의존이 생긴다.
        """
        try:
            connection = self._connect()
        except Exception:
            self._announce_broken("cannot open the embed cache")
            return False
        try:
            self._align(connection)
            return True
        except Exception:
            self._announce_broken("embed cache generation alignment failed")
            return False
        finally:
            connection.close()

    def _connect(self) -> sqlite3.Connection:
        """호출마다 새 연결 — 오래 사는 상태 없음 = 스레드 안전(§모듈).

        스키마를 **매번** 보장한다(``IF NOT EXISTS``·no-op 두 줄): 캐시 파일은
        언제 지워져도 되는 물건이라(설계) 돌던 중에 사라질 수 있고, 그때
        다음 호출이 스스로 다시 세운다 — 지워졌다는 이유로 이 프로세스가
        영영 캐시를 잃지 않는다.
        """
        return open_cache_connection(self._path, _INSTALL)

    def _align(self, connection: sqlite3.Connection) -> None:
        stored = stored_generation(connection)
        if stored != self._generation:
            self._reset(connection, stored)

    def _reset(
        self, connection: sqlite3.Connection, stored: Optional[str]
    ) -> None:
        """세대가 다르면 **통째로 접는다** (항목 단위 무효화는 없다·설계).

        파일을 지우지 않고 ``DELETE``로 접는 이유: 같은 파일을 열어 둔 다른
        프로세스의 핸들을 안 깨뜨린다(라이브 sqlite 취급 규율과 같은 결).
        """
        announce_generation(self._path, stored, self._generation)
        connection.execute("DELETE FROM embedding")
        record_generation(connection, self._generation)
        connection.commit()

    def _select(
        self, digests: Dict[bytes, str]
    ) -> Dict[str, List[float]]:
        found: Dict[str, List[float]] = {}
        keys = list(digests)
        connection = self._connect()
        try:
            for start in range(0, len(keys), QUERY_CHUNK):
                chunk = keys[start:start + QUERY_CHUNK]
                found.update(
                    _fetch(connection, chunk, digests, self._dimension)
                )
        finally:
            connection.close()
        return found

    def _insert(self, pairs: Sequence[Tuple[str, List[float]]]) -> None:
        rows = [(embed_text_digest(text), pack_vector(vector)) for text, vector in pairs]
        connection = self._connect()
        try:
            connection.executemany(
                "INSERT OR IGNORE INTO embedding (k, v) VALUES (?, ?)", rows
            )
            connection.commit()
        finally:
            connection.close()

    def _disable(self, reason: str) -> None:
        """실패를 **크게** 남기고 이 프로세스에선 캐시를 접는다.

        조용한 폴백이 문제이지 폴백 자체가 문제는 아니다 — 임베딩은 계속
        돌아야 하므로 여기서 막지 않고, *무엇이 왜*를 error로 띄운다. 같은
        트레이스를 배치마다(실측 453회) 쏟지 않도록 **한 번 크게 말하고**
        상태를 내린다 — 그 내림 자체도 메시지에 적는다(가라앉히지 않는다).
        """
        self._announce_broken(reason)
        with self._lock:
            self._ready = False

    def _announce_broken(self, reason: str) -> None:
        logger.exception(
            "%s (path=%s) — this process now runs without the cache "
            "(embedding continues; a restart tries again)",
            reason, self._path,
        )


def _fetch(
    connection: sqlite3.Connection,
    chunk: List[bytes],
    digests: Dict[bytes, str],
    dimension: int,
) -> Dict[str, List[float]]:
    """한 묶음을 조회하되 **모양이 다른 행은 버리고 크게 말한다**.

    버린 행은 미스가 되어 재임베딩된다 — 조용히 섞여 코사인을 쓰레기로
    만드는 것보다 낫다(차원이 다르면 zip이 잘려 *예외 없이* 틀린다).
    """
    marks = ",".join("?" * len(chunk))
    rows = connection.execute(
        f"SELECT k, v FROM embedding WHERE k IN ({marks})", chunk
    ).fetchall()
    usable = [row for row in rows if vector_fits(row[1], dimension)]
    announce_mismatch(len(rows) - len(usable), dimension)
    return {digests[row[0]]: unpack_vector(row[1]) for row in usable}
