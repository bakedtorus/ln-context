"""NumberIssuer — 항목 번호 발급 («번호 실체 = 순차 정수»).

번호는 **무의미한 단조 정체성**이다(컨셉) — 구조를 추론하는 데 쓰지 않고,
대체 이행은 «부모 번호 < 자식 번호»를 현재-부모 축에서 실제로 깬다. 여기가 지는
것은 둘뿐이다: **단조증가**와 **재사용 없음**.

★**바닥의 진실은 열이다** — 마지막 발급 번호를 따로 영속하지 않는다(계승 규율 =
:class:`~lncontext.store.birth_issuer.BirthIssuer`의 «바닥의 진실은 열 하나»).
따로 두면 그 정수는 저장된 최대의 *덜 정확한 사본*이 되고, 사본이 낡으면 아무
표면도 말하지 않는다. 그래서 매번 두 열의 최대에서 읽는다:

- ``item_revision.item_no`` — 확정된 항목(등록까지 간 번호).
- ``reservation_event.res_no`` — 예약된 번호. **취소·만료도 이 열에 남으므로**
  회수되지 않는다(의 «보상 트랜잭션 없음»이 여기서 재사용 금지로 귀결된다).

번호 0은 프로젝트 루트 전용이라 발급은 1부터다.
"""

from __future__ import annotations

import logging
import sqlite3

from lncontext.body.schema import ROOT_ITEM_NO

logger = logging.getLogger(__name__)


class NumberIssuer:
    """다음 항목 번호를 저장된 최대에서 읽어 낸다 — 상태 없음(열이 상태다)."""

    def next_number(self, connection: sqlite3.Connection) -> int:
        """단조증가하는 미사용 번호 하나. 발급 사실은 호출자가 눕힌다.

        *발급*과 *예약 사건 append*는 한 라이터 op의 한 트랜잭션 안에 있어야
        한다 — 여기는 판정만 하므로 그 원자성은 op의 몫이다.

        ★**이 «읽고 +1»의 무경합은 두 겹에 걸려 있다**: 프로세스
        **안**에서는 라이터 큐가 하나라 두 op이 겹치지 않고, 프로세스 **사이**
        에서는 폼의 트랜잭션이 ``BEGIN IMMEDIATE`` 로 서서 이 SELECT가 **쓰기
        잠금 뒤**에 놓인다. 뒤엣것이 없으면 두 프로세스가 같은 최대를 읽어 같은
        번호를 발급하는 창이 열린다 — 그래서 선두 선언은 최적화가 아니라 이
        함수의 성립 조건이다(설계 «번호 발급의 경쟁은 선언이 지운다»).
        """
        confirmed = self._largest(connection, "item_revision", "item_no")
        reserved = self._largest(connection, "reservation_event", "res_no")
        issued = max(confirmed, reserved, ROOT_ITEM_NO) + 1
        logger.debug(
            "issued node number %d — largest committed %d · largest drafted "
            "%d (cancelled and expired drafts included)",
            issued,
            confirmed,
            reserved,
        )
        return issued

    def _largest(
        self, connection: sqlite3.Connection, table: str, column: str
    ) -> int:
        row = connection.execute(
            f"SELECT MAX({column}) FROM {table}"
        ).fetchone()
        return int(row[0]) if row is not None and row[0] is not None else 0
