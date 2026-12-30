"""WriteValidator 파사드의 계약 — 공개 문 여덟과 그 위임.

정책 자체의 시험은 각 op 시험이 이미 진다(등록·취소·재배치·대체). 여기서 다투는
것은 **파사드가 무엇을 노출하고 어디로 넘기는가** 하나다: 배역별 모듈로 갈라진
뒤에도 부르는 쪽(BodyContext)이 보는 표면이 그대로인가.

★삭제와 정정의 문이 내려오면서 공개 문이 일곱에서 다섯이 됐고, 반성
결론 인수의 사후 표시 문과 컨셉 이동이 서면서 일곱이 됐다.
초안이 밝힌 대체를 근거로 물리는 확정의 근거 판정이 서면서 여덟이 됐다.
"""

from __future__ import annotations

import inspect
import sqlite3
from typing import List, Tuple

import pytest

from lncontext.body.product_stage_ids import (
    CONCEPT_ID,
)
from lncontext.body.cancel_reason import CancelReason
from lncontext.body.citation_role_store import CitationRoleStore
from lncontext.body.edge_store import EdgeStore
from lncontext.body.item_store import ItemStore
from lncontext.body.product_stages import product_process_definition
from lncontext.body.projection import Projection
from lncontext.body.reflection_closure import ReflectionClosure
from lncontext.body.register_request import RegisterRequest
from lncontext.body.reservation_ledger import ReservationLedger
from lncontext.body.split_part import SplitPart
from lncontext.body.reserved_drafts import ReservedDrafts
from lncontext.body.refusal import Refusal
from lncontext.body.write_validator import WriteValidator
from lncontext.interface_text import (
    NODE_STATE_ABSENT,
    REFUSAL_FIX_ARGUMENT,
    ROOT_NODE_NO,
)

# 파사드가 지는 공개 문 전량 — 이 이름과 인자 이름이 부르는 쪽의 계약이다.
PUBLIC_DOORS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("validate_reservation", ("stage_tag", "parent_no", "replaces_no", "adopted_child_nos")),
    ("validate_registration", ("request",)),
    ("validate_cancellation", ("reservation_no", "reason")),
    (
        "validate_relocation",
        ("item_no", "current_body", "new_parent_ref", "new_stage_tag"),
    ),
    (
        "validate_concept_move",
        ("concept_no", "current_body", "new_parent_ref"),
    ),
    (
        "validate_existing_supersession",
        (
            "target_no",
            "successor_no",
            "target_current_body",
            "successor_current_body",
            "knot_no",
        ),
    ),
    (
        "validate_split",
        ("target_no", "target_current_body", "successor", "sibling"),
    ),
    (
        "validate_replacement_reason",
        ("target_no", "successor_no", "reason_no"),
    ),
    (
        "validate_followup_mark",
        (
            "reflection_no",
            "followup_no",
            "reflection_current_body",
            "followup_current_body",
        ),
    ),
)


@pytest.fixture
def validator(
    connection: sqlite3.Connection,
    item_store: ItemStore,
    edge_store: EdgeStore,
    ledger: ReservationLedger,
) -> WriteValidator:
    """실 sqlite 무대 위의 검증자 — 가짜 스토어를 쓰지 않는다(conftest의 규율)."""
    closure = ReflectionClosure(
        item_store,
        edge_store,
        CitationRoleStore(connection),
        product_process_definition(),
    )
    return WriteValidator(
        product_process_definition(),
        Projection(item_store, edge_store, closure),
        item_store,
        edge_store,
        ledger,
        ReservedDrafts(),
        closure,
    )


def test_public_doors_are_exactly_nine(validator: WriteValidator) -> None:
    """공개 표면 = 아홉 — 배역 모듈은 밖에서 안 보인다."""
    public = tuple(
        sorted(
            name
            for name in dir(validator)
            if not name.startswith("_") and callable(getattr(validator, name))
        )
    )
    assert public == tuple(sorted(name for name, _ in PUBLIC_DOORS))


@pytest.mark.parametrize("name,parameters", PUBLIC_DOORS)
def test_door_signature_is_unchanged(
    validator: WriteValidator, name: str, parameters: Tuple[str, ...]
) -> None:
    """인자 이름과 순서가 그대로다 — 키워드로 부르는 자리가 깨지지 않는다."""
    signature = inspect.signature(getattr(validator, name))
    assert tuple(signature.parameters) == parameters


def test_each_door_delegates_to_its_policy(
    validator: WriteValidator, monkeypatch: pytest.MonkeyPatch
) -> None:
    """여덟 문이 각자의 배역 객체로 넘어간다 — 파사드는 계산하지 않는다."""
    calls: List[str] = []
    part = SplitPart("요지", "추가", ("청크",))

    def stub(name: str) -> object:
        def recorded(*args: object, **kwargs: object) -> Tuple[Refusal, ...]:
            calls.append(name)
            return ()

        return recorded

    for policy, name in (
        ("_reservation", "validate_reservation"),
        ("_registration", "validate_registration"),
        ("_cancellation", "validate_cancellation"),
        ("_relocation", "validate_relocation"),
        ("_concept_move", "validate_concept_move"),
        ("_supersession", "validate_existing_supersession"),
        ("_split", "validate_split"),
        ("_supersession", "validate_reason"),
        ("_followup", "validate_mark"),
    ):
        monkeypatch.setattr(
            getattr(validator, policy), name, stub(name), raising=True
        )

    assert validator.validate_reservation(CONCEPT_ID, ROOT_NODE_NO) == ()
    assert validator.validate_registration(RegisterRequest(1, 0)) == ()
    assert validator.validate_cancellation(1, CancelReason("생각이 바뀜")) == ()
    assert validator.validate_relocation(1, "본문", 2, CONCEPT_ID) == ()
    assert validator.validate_concept_move(1, "본문", 2) == ()
    assert validator.validate_existing_supersession(1, 2, "가", "나", 3) == ()
    assert validator.validate_split(1, "가", part, part) == ()
    assert validator.validate_replacement_reason(1, 2, 3) == ()
    assert validator.validate_followup_mark(1, 2, "가", "나") == ()

    assert calls == [name for name, _ in PUBLIC_DOORS][:-2] + ["validate_reason", "validate_mark"]


def test_absent_target_still_answers_through_the_facade(
    validator: WriteValidator,
) -> None:
    """위임이 실물로 돈다 — 빈 저장소에서 대상 부재가 그대로 올라온다."""
    refusals = validator.validate_relocation(999, "본문", 0)
    assert [one.code for one in refusals] == [REFUSAL_FIX_ARGUMENT]
    assert refusals[0].values["node_state"] == NODE_STATE_ABSENT
