"""저장 핵의 통합 성질 셋 — 부트스트랩·이행 반례·번호 재사용 없음 (③층).

모듈별 계약이 아니라 **여러 열이 함께 만들어 내는 사실**을 과녁으로 둔다. 특히
§3.3의 이행 반례는 이 층의 존재 이유 중 하나다: 대체 이행이 현재-부모 축에서
«부모 번호 < 자식 번호»를 깨므로, 조상·후손을 번호로 추론하면 그 순간 틀린다.
"""

from __future__ import annotations

import sqlite3
from typing import Callable

from lncontext.body.product_stage_ids import (
    BEHAVIOUR_ID,
    CONCEPT_ID,
    IMPLEMENTATION_ID,
    INTEGRATION_ID,
    REFLECTION_ID,
)
from lncontext.body.edge_store import EdgeStore
from lncontext.body.item_store import ItemStore
from lncontext.body.number_issuer import NumberIssuer
from lncontext.body.product_stages import product_process_definition
from lncontext.body.reservation_ledger import ReservationLedger
from lncontext.body.schema import ROOT_ITEM_NO, install_schema


def test_bootstrap_gives_one_root_and_stays_idempotent(
    connection: sqlite3.Connection, item_store: ItemStore, edge_store: EdgeStore
) -> None:
    """성질 1 — 루트는 실재하고, 다시 설치해도 하나다."""
    install_schema(connection)
    root = item_store.current(ROOT_ITEM_NO)
    assert root is not None
    assert root.stage_tag == product_process_definition().root_tag()
    assert len(item_store.versions(ROOT_ITEM_NO)) == 1
    assert edge_store.derivation_of(ROOT_ITEM_NO) is None
    assert edge_store.ancestors_current(ROOT_ITEM_NO) == ()


def test_migration_counterexample_of_section_3_3(
    item_store: ItemStore,
    edge_store: EdgeStore,
    plant: Callable[..., int],
) -> None:
    """성질 2 — A(1)→B(2)→D(3)→K(4)에 후계 B′(7)이 서면 축이 재배선된다.

    A 위의 사다리(프로젝트→컨셉→…)는 이 시험의 관심이 아니라 생략했다 — 층
    전이 검증은 2b(WriteValidator)의 몫이고, 여기서 다투는 것은 **현재 축의
    모양**이다.
    """
    plant(1, BEHAVIOUR_ID, parent=0, gist="A")
    plant(2, IMPLEMENTATION_ID, parent=1, gist="B")
    plant(3, INTEGRATION_ID, parent=2, gist="D")
    plant(4, REFLECTION_ID, parent=3, gist="K", disposition="done")

    # 후계 B′는 B와 같은 태그·같은 현재 부모로 태어난다(병립 성립 조건).
    plant(7, IMPLEMENTATION_ID, parent=1, gist="B′")
    edge_store.add_parallel(
        from_no=7, to_no=2, attr="supersedes", ground_knot=4, at=50.0
    )
    moved = edge_store.migrate_children(
        old_parent=2, new_parent=7, ground_from=7, ground_to=2, at=50.0
    )
    assert moved == 1, "이행된 자식 수 = 행위자에게 보이는 유일한 표면(§4.3)"

    # 현재 축: K는 B′의 후손이 되고 B′는 K의 조상이 된다.
    assert 7 in edge_store.ancestors_current(4)
    assert edge_store.ancestors_current(4) == (3, 7, 1, 0)
    assert 4 in edge_store.descendants_current(7)
    assert edge_store.descendants_current(7) == (3, 4)

    # ★번호로 구조를 추론하면 여기서 틀린다 — 부모 7 > 자식 3.
    migrated = edge_store.derivation_of(3)
    assert migrated is not None
    assert migrated.current_parent > migrated.item_no
    assert migrated.born_parent == 2, "생성 부모는 불변(§2.2)"
    assert migrated.has_migrated()

    # 그리고 §3.3의 시간 조건이 필요한 이유가 재료로 남는다: 갓 태어난 후계의
    # 번호가 옛 매듭보다 크므로 no(K) > no(B′)가 거짓 = 덮음이 성립하지 않는다.
    assert 4 < 7

    # 구 노드는 사라지지 않는다 — 현행에 공존하고 후계로 도달된다.
    assert item_store.current(2) is not None
    superseded = edge_store.superseded_by(2)
    assert superseded is not None and superseded.from_no == 7
    assert superseded.ground_knot == 4

    # 자식을 가진 적이 있다는 사실은 이행 뒤에도 남는다(엄격 잎).
    assert edge_store.children_current(2) == ()
    assert edge_store.ever_had_child(2)

    # «어쩌다 여기 매달렸나»는 이행 사건이 답한다.
    events = edge_store.migrations_of(3)
    assert len(events) == 1
    assert (events[0].old_parent, events[0].new_parent) == (2, 7)


def test_cancelled_reservation_number_is_never_reissued(
    connection: sqlite3.Connection,
    issuer: NumberIssuer,
    ledger: ReservationLedger,
    plant: Callable[..., int],
) -> None:
    """성질 3 — 취소·만료는 사건으로 남고 그 번호는 회수되지 않는다."""
    plant(1, CONCEPT_ID, parent=0)

    reserved = issuer.next_number(connection)
    assert reserved == 2
    ledger.append(reserved, "opened", at=1.0, payload={"expires_at": 9.0})
    ledger.append(
        reserved, "cancelled", at=2.0, payload={"reason": "already_covered", "target": 1}
    )
    assert ledger.state(reserved) == "cancelled"

    following = issuer.next_number(connection)
    assert following == 3, "취소된 2는 다시 나오지 않는다"

    ledger.append(following, "opened", at=3.0, payload={"expires_at": 4.0})
    assert ledger.due_for_expiry(now=5.0) == (following,)
    ledger.append(following, "expired", at=5.0, payload={"window": 1.0})
    assert issuer.next_number(connection) == 4, "만료된 3도 회수되지 않는다"
