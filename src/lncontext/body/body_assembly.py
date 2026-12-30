"""body_assembly — 0.3 본체 durable 자원의 **조립 한 자리**.

:class:`~lncontext.store.durable_writer.DurableWriter` 는 ctx 팩토리를 받아
**자기 스레드 안에서 한 번** 부른다(sqlite thread-affine). 그 팩토리가 여기 산다
— 조립이 두 자리로 갈리면 «어느 연결에 스키마가 섰나»가 흩어지고, 스키마가 안 선
연결에서 op이 돌면 그 실패는 팩토리 실패보다 훨씬 늦게(그리고 조용히) 나타난다.

**스키마 설치도 여기서 한다**(store 이식 보고의 주입점 1): 0.3 스키마는 계승이
아니라 신축이라(``durable_schema`` 는 v0.2 몸통에 결박돼 제외됐다) 설치의 자리가
비어 있었다. :func:`~lncontext.body.schema.install_schema` 는 멱등이고 프로세스
정의를 읽어 루트 노드를 심으므로, 연결을 여는 자리와 붙어 있는 것이 옳다 —
다른 프로세스 정의로 열린 저장소는 그 자리에서 loud raise 한다.

birth 발급기의 **바닥**은 이미 누운 최대 birth다(계승 규율: 바닥의 진실은 열
하나). 사본을 따로 영속하지 않으므로 여는 순간 판 열에서 읽는다.

문이 둘인 이유(:func:`build_body_context` ⊥ :func:`attach_body_context`)는
**설치가 쓰기이기 때문**이다 — 저장소를 여는 첫 연결만 스키마를 세우고, 뒤에
따라붙는 조회 전용 연결(배경 색인 보강 등)은 DDL을 치지 않는다. 안 갈라 두면
둘째 연결이 라이터와 쓰기 잠금을 다툰다 — 설치가 멱등이라(설계 «기동
설치·형태 상향은 멱등이라 겹쳐도 무해») 결과는 같지만, 기다릴 이유가 없는 대기를
조회 전용 연결에 얹을 까닭이 없다.

★**봉인된 저장소는 열지 않는다**: 다른 판이 판의 글을 암호화해 둔 저장소면 두 문 모두 크게 멈춘다
(:mod:`~lncontext.body.revision_text_port`) — 판 열의 세 칸은 자리값뿐이라 평문으로 읽으면 빈 본문을 지어낸다.
"""

from __future__ import annotations

import logging
import sqlite3
import time
from typing import Callable, Optional

from lncontext.body.body_context import BodyContext
from lncontext.body.live_process_definition import LiveProcessDefinition
from lncontext.body.product_stages import PRODUCT_DEFINITION
from lncontext.body.revision_text_port import (
    SealedStoreWithoutPort,
    is_sealed_store,
)
from lncontext.body.schema import (
    StageDefinitionAbsent,
    install_schema,
    refuse_store_without_definition,
)
from lncontext.body.stage_definition import StageDefinition
from lncontext.body.stage_definition_store import StageDefinitionStore
from lncontext.store.birth_issuer import BirthIssuer
from lncontext.store.sqlite_database import open_database

logger = logging.getLogger(__name__)


def build_body_context(
    database_path: str,
    initial_definition: Optional[StageDefinition] = None,
    wall_ns: Callable[[], int] = time.time_ns,
    monotonic_ns: Callable[[], int] = time.monotonic_ns,
) -> BodyContext:
    """연결을 열고 스키마를 세운 본체 컨텍스트 하나 — **라이터 스레드 안에서**.

    정의는 저장소의 것이다 — *initial_definition* 은 빈 저장소의 첫 판이 될 때만 쓰이고, 안 주면 제품의
    정의다.

    시계 둘은 주입이다(결정적 시험 · 계승 :class:`BirthIssuer` 의 규율) — 기본값이
    실 시계이고, 시험은 절전·되감김을 주입으로 재현한다.

    ★**설치가 실패하면 연결을 닫고 올린다**: 반쯤 선 연결을 그냥 버리면 그 객체는
    예외의 traceback에 실려 한참 살아 있고, 그 사이 쥔 잠금이 안 풀려 형제 프로세스
    전량이 시한을 다 쓰고 거절당한다(실측: 동시 기동에서 설치 하나가 실패하자
    나머지가 20초씩 굶었다). 프로세스를 안 죽이면서 저장소를 막는 자리라 조용하다 —
    닫는 것이 그 침묵을 없앤다.
    """
    connection = open_database(database_path)
    try:
        install_schema(connection, PRODUCT_DEFINITION if initial_definition is None else initial_definition)
        return _context(connection, database_path, wall_ns, monotonic_ns)
    except BaseException:
        _discard(connection, database_path)
        raise


def attach_body_context(
    database_path: str,
    wall_ns: Callable[[], int] = time.time_ns,
    monotonic_ns: Callable[[], int] = time.monotonic_ns,
) -> BodyContext:
    """이미 선 저장소에 **따라붙는** 연결 하나 — 스키마를 세우지 않는다.

    조회만 하는 둘째·셋째 연결의 문이다(배경 색인 보강이 그 첫 소비자다).
    :func:`build_body_context` 와 갈라 두는 이유는 **DDL이 쓰기이기 때문**이다:
    라이터가 쓰는 순간에 둘째 연결이 ``CREATE TABLE IF NOT EXISTS`` 를 치면 그
    연결이 쓰기 잠금을 기다린다 — 설치의 자리는 **첫 연결 하나**이고(:class:
    `~lncontextservice.surface.service_assembly.ServiceAssembly` 의 순서 ①), 여기는 그
    자리가 아니다.

    스키마가 아직 없는 저장소에 붙으면 조회가 그 자리에서 loud로 실패한다 —
    조용히 빈 답을 내지 않는다.
    """
    connection = open_database(database_path)
    try:
        refuse_store_without_definition(connection)
        return _context(connection, database_path, wall_ns, monotonic_ns)
    except BaseException:
        _discard(connection, database_path)
        raise


def _discard(connection: sqlite3.Connection, database_path: str) -> None:
    """못 세운 연결을 되돌리고 닫는다 — 잠금을 쥔 채 두지 않는다."""
    try:
        connection.rollback()
        connection.close()
    except Exception:
        logger.exception(
            "could not close a half-built connection — a lock on store "
            "%r may remain",
            database_path,
        )


def _context(
    connection: sqlite3.Connection,
    database_path: str,
    wall_ns: Callable[[], int],
    monotonic_ns: Callable[[], int],
) -> BodyContext:
    """연결 하나 → 본체 컨텍스트 — 두 문이 같은 조립을 쓰게."""
    if is_sealed_store(connection):
        logger.error("store %r keeps its revision text sealed — refusing to read placeholders as bodies why=sealed_store",
                     database_path)
        raise SealedStoreWithoutPort(
            f"store {database_path!r} keeps its revision text sealed, and this edition of ln-context opens plain-text "
            "stores only; nothing was changed. Open it with the edition that sealed it, or restore a plain-text backup "
            "into a new store"
        )
    latest = StageDefinitionStore(connection).latest()
    if latest is None:
        raise StageDefinitionAbsent(f"store {database_path!r} has no stage definition revision")
    definition = LiveProcessDefinition(latest.definition.process_definition(), latest.revision_no)
    floor = _birth_floor(connection)
    issuer = BirthIssuer(
        wall_ns=wall_ns, monotonic_ns=monotonic_ns, store_floor=floor
    )
    logger.debug(
        "body context assembled — store %r · birth floor %d · root stage "
        "tag %r",
        database_path,
        floor,
        definition.root_tag(),
    )
    return BodyContext(connection, issuer, definition)


def body_context_factory(
    database_path: str,
    initial_definition: Optional[StageDefinition] = None,
) -> Callable[[], BodyContext]:
    """``DurableWriter(context_factory=...)`` 에 그대로 넘길 팩토리."""

    def factory() -> BodyContext:
        return build_body_context(database_path, initial_definition)

    return factory


def _birth_floor(connection: sqlite3.Connection) -> int:
    """이미 누운 최대 birth — 시계 되감김 때 재사용을 막는 바닥(계승)."""
    row = connection.execute("SELECT MAX(birth) FROM item_revision").fetchone()
    return int(row[0]) if row is not None and row[0] is not None else 0
