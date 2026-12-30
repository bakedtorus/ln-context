"""본체 저장 핵 시험의 무대 — 실 sqlite(메모리) + 실 스키마.

가짜 연결을 쓰지 않는다: 이 층의 계약 절반이 저장 형태(CHECK·UNIQUE·재귀 조회)에
살아 있어서, 흉내낸 연결로 시험하면 *시험만 통과하는 코드*가 된다.
"""

from __future__ import annotations

import sqlite3
from typing import Callable, Iterator, Optional

import pytest

from lncontext.body.edge_store import EdgeStore
from lncontext.body.item_store import ItemStore
from lncontext.body.number_issuer import NumberIssuer
from lncontext.body.reservation_ledger import ReservationLedger
from lncontext.body.schema import install_schema
from lncontext.store.birth import Birth
from lncontext.store.sqlite_database import open_database


@pytest.fixture
def connection() -> Iterator[sqlite3.Connection]:
    """스키마가 선 빈 저장소(프로젝트 루트만 서 있다)."""
    opened = open_database(":memory:")
    install_schema(opened)
    yield opened
    opened.close()


@pytest.fixture
def item_store(connection: sqlite3.Connection) -> ItemStore:
    return ItemStore(connection)


@pytest.fixture
def edge_store(connection: sqlite3.Connection) -> EdgeStore:
    return EdgeStore(connection)


@pytest.fixture
def ledger(connection: sqlite3.Connection) -> ReservationLedger:
    return ReservationLedger(connection)


@pytest.fixture
def issuer() -> NumberIssuer:
    return NumberIssuer()


@pytest.fixture
def births() -> Callable[[], Birth]:
    """단조증가 birth 발급 대역 — 발급기는 op 층 몫이라 여기선 주입한다."""
    counter = {"last": 1_000}

    def issue() -> Birth:
        counter["last"] += 1
        return Birth(counter["last"])

    return issue


@pytest.fixture
def plant(
    item_store: ItemStore,
    edge_store: EdgeStore,
    births: Callable[[], Birth],
) -> Callable[..., int]:
    """항목 하나를 세운다(add 판 + 파생 간선) — 구조 시험의 재료.

    2b의 등록 op가 할 일을 시험이 손으로 조립한 것이다(검증은 이 층 밖).
    """

    def build(
        item_no: int,
        stage_tag: str,
        parent: Optional[int] = 0,
        gist: str = "",
        body: str = "",
        disposition: Optional[str] = None,
        captured_at: float = 1.0,
    ) -> int:
        item_store.append_revision(
            birth=births(),
            item_no=item_no,
            verb="add",
            gist=gist or f"항목 {item_no}",
            body=body,
            body_digest=ItemStore.digest_of(body),
            captured_at=captured_at,
            actor="시험",
            stage_tag=stage_tag,
            disposition=disposition,
        )
        if parent is not None:
            edge_store.add_derivation(child=item_no, parent=parent)
        return item_no

    return build
