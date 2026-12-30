"""durable_context — 라이터 스레드가 소유한 durable 자원 묶음 (사용자 07-25).

:class:`DurableWriter`가 자기 스레드 안에서 1회 생성해 소유하는 durable 자원
(연결·birth 발급기·스토어들)의 봉투. `op.apply(ctx)`로 ``DurableOp``에 넘겨져
op이 자기 formatter로 이 자원 위에 SQL을 실행한다(sqlite thread-affine라 자원은
라이터 스레드 안에 살아야 함). 스토어들은 **같은 연결**을 공유하고,
라이터가 op을 직렬 실행하므로 커밋 간섭이 없다.

라이터는 이 봉투를 **불투명하게** 다룬다(안의 스토어를 모름·store에서 풀림).
op만 자기가 쓸 자원을 고른다. 라이터가 쓰는 seam은 둘뿐이다 — 쓰기 의도의 선두
선언(:meth:`begin_immediate`)과 실패(:meth:`rollback`).
"""

from __future__ import annotations

import sqlite3

from lncontext.store.birth_issuer import BirthIssuer


class DurableContext:
    """라이터가 소유하는 durable 자원 — op이 골라 쓰고, 라이터는 불투명."""

    def __init__(
        self,
        connection: sqlite3.Connection,
        birth_issuer: BirthIssuer,
    ) -> None:
        self._connection = connection
        self._birth_issuer = birth_issuer

    def birth_issuer(self) -> BirthIssuer:
        """birth-at-write 발급기(라이터 스레드 소유·co-located)."""
        return self._birth_issuer

    def begin_immediate(self) -> None:
        """쓰기 의도를 **선두에 선언**하고 트랜잭션을 연다.

        ``BEGIN IMMEDIATE`` 는 첫 쓰기를 기다리지 않고 그 자리에서 쓰기 잠금을
        잡는다. 그래서 이 한 줄이 서는 순간부터 폼의 **읽기까지** 쓰기 잠금 뒤에
        놓인다 — 번호 발급의 «저장된 최대를 읽고 +1»이 정확히 그 자리를 필요로
        한다(암묵 트랜잭션이면 발급 SELECT가 잠금 **앞**에 서서 두 프로세스가 같은
        번호를 읽는 창이 열린다).

        경합은 여기 한 자리로 모이고, 시한(``PRAGMA busy_timeout``) 안이면
        sqlite의 내장 대기가 삼킨다. 시한을 넘긴 것만 ``OperationalError`` 로
        올라와 라이터의 폼 재실행이 받는다.

        이미 트랜잭션이 열려 있으면 sqlite가 그 자리에서 거절한다 — 라이터가 폼
        하나마다 정확히 한 번 부른다는 규율이 깨진 것이라 조용히 넘기지 않는다.
        """
        self._connection.execute("BEGIN IMMEDIATE")

    def begin_read(self) -> None:
        """Open a read transaction (``BEGIN``): every read until :meth:`rollback` sees one snapshot.

        No write lock is taken. An open transaction is refused by sqlite, as for :meth:`begin_immediate`.
        """
        self._connection.execute("BEGIN")

    def in_transaction(self) -> bool:
        """지금 트랜잭션이 열려 있나 — 라이터의 **잠금 누수 검사**.

        선두 선언 뒤에는 쓰기 잠금이 이 프로세스에 있다. 폼이 commit도 rollback도
        않고 성공으로 돌아오면 그 잠금이 **영영** 안 풀려 형제 프로세스 전량이
        시한을 다 쓰고 거절당한다 — 프로세스를 죽이지도 않으면서 저장소를 통째로
        막는 가장 조용한 실패다. 라이터가 폼마다 이 물음으로 그것을 잡는다.
        """
        return bool(self._connection.in_transaction)

    def rollback(self) -> None:
        """미커밋 트랜잭션 되돌림(라이터 실패 seam·공유 연결)."""
        self._connection.rollback()

    def close(self) -> None:
        """Release the owned connection after all users have finished."""
        self._connection.close()
